# [TEMPLATE:FILE id=01KR6N6ES5MDF33R978223ANRN]
"""Unified Structured Logging (USL) — unified JSONL + request ID correlation.

USL captures all log sources (domain + dependencies) in a single JSONL file at
DEBUG level. Filtering happens at read time, not write time. Request ID
correlation via contextvars enables causal chain tracing across async contexts.

Sinks:
    Console (stderr): Domain-only, configured level, human-readable format.
    File (JSONL):     All sources (domain + deps), DEBUG, serialize=True.

Redaction (always on): every record is redacted before any sink writes it -- by the
global patcher, which also covers sinks added later (client_logger.py), and by the file
sink's own filter, so replacing the patcher does not switch it off. A secret becomes
``<<REDACTED:{rule}:len={n}>>`` and ``extra.redactions`` records rule, field and length.
setup_logging() raises RedactionUnavailable when the content scanner is missing or does
not detect, so the server refuses to start instead of logging secrets -- after appending one
REDACTION_UNAVAILABLE event to the file it would have written. See log_redaction.py.

A file sink that fails MID-RUN (ruled 2026-09-23): the disk fills, the folder's permissions
change, a handle is lost. The records are held in memory, the file is reopened and retried for
a bounded time, and only a sink that cannot recover asks the server to stop -- gracefully. See
ResilientSink and SinkRetryPolicy; the failure is reported outside the broken log.

AI-Agent Debugging Workflow:
    1. Read domain log via CLI: APP_NAME logs --level WARNING --tail 50
    2. Drill into specific request: APP_NAME logs --request-id abc123
    3. Filter by dependency: APP_NAME logs --module httpx --level DEBUG

Usage:
    from PACKAGE_NAME.observability.logging_setup import setup_logging, get_logger, new_request_context

    # At startup
    setup_logging(package_name="PACKAGE_NAME")

    # In modules
    logger = get_logger(__name__)
    logger.info("Processing request")

    # In MCP tool entry points
    new_request_context()  # Sets request_id for causal chain

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import os
import signal
import sys
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional
from uuid import uuid4

from loguru import logger
from ..template_values import PACKAGE_NAME
from .log_redaction import LogRedactor, RedactionUnavailable, get_redactor, record_unavailable

try:
    # The class loguru builds for a path sink (rotation, retention, compression). Wrapped here so
    # a failing write can be held and retried; without it the plain path sink is used.
    from loguru._file_sink import FileSink as _LoguruFileSink
except ImportError:  # pragma: no cover - a loguru that moved it
    _LoguruFileSink = None

# ---------------------------------------------------------------------------
# USL: Request ID correlation
# ---------------------------------------------------------------------------

_request_id: contextvars.ContextVar[str] = contextvars.ContextVar(
    "request_id", default=""
)


def new_request_context() -> str:
    """Set a new request ID for the current async context.

    Call this at MCP tool entry points so all log records within the
    request carry the same request_id for causal chain tracing.

    Returns:
        The generated request ID (12-char hex).
    """
    rid = uuid4().hex[:12]
    _request_id.set(rid)
    return rid


def get_request_id() -> str:
    """Get the current request ID (empty string if none set)."""
    return _request_id.get("")


def _patch_record(record: dict) -> None:
    """Loguru patcher: enrich every log record.

    1. Inject request_id from contextvars (USL request correlation).
    2. Fix module attribution for intercepted stdlib logs: the InterceptHandler
       binds the original logger name into extra["name"], but loguru's top-level
       record["name"] comes from the call frame. This patcher promotes
       extra["name"] to top-level so JSONL records and the console filter
       see the true origin module.
    3. Redact secrets from the message, extra fields and exception (log_redaction.py).
       Here, in the patcher, so every sink -- including ones added after setup --
       receives the redacted record.
    """
    if _redactor is not None:
        _redactor.redact_loguru_record(record)

    # Request ID injection (skip if manually bound)
    if "request_id" not in record["extra"] or not record["extra"]["request_id"]:
        record["extra"]["request_id"] = _request_id.get("")

    # Promote intercepted stdlib logger name to top-level
    extra_name = record["extra"].get("name", "")
    if extra_name and extra_name != record["name"]:
        record["name"] = extra_name


# ---------------------------------------------------------------------------
# InterceptHandler: stdlib logging -> loguru bridge
# ---------------------------------------------------------------------------

class InterceptHandler(logging.Handler):
    """Forward stdlib logging records to loguru.

    This handler intercepts Python stdlib logging (e.g. from FastMCP, uvicorn,
    httpx, third-party libraries) and routes those records into loguru's
    configured sinks, preserving level, caller location, and exception info.

    Installed automatically by setup_logging().
    """

    def emit(self, record: logging.LogRecord) -> None:
        # Map stdlib level name to loguru level
        try:
            level: str | int = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno

        # Walk up the call stack to find the actual caller frame,
        # skipping frames that belong to stdlib logging internals.
        frame, depth = logging.currentframe(), 0
        while frame is not None:
            if frame.f_code.co_filename == logging.__file__:
                frame = frame.f_back
                depth += 1
            else:
                break

        # Bind the original stdlib logger name so JSONL records show the
        # true origin (e.g., "uvicorn.access", "httpx._client") instead
        # of the InterceptHandler's frame module.
        logger.bind(name=record.name).opt(
            depth=depth, exception=record.exc_info,
        ).log(level, record.getMessage())


# ---------------------------------------------------------------------------
# Console format (human-readable, domain-only)
# ---------------------------------------------------------------------------

CONSOLE_FORMAT = (
    "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
    "<level>{level: <8}</level> | "
    "<cyan>{name}</cyan> - "
    "<level>{message}</level>"
)

CONSOLE_FORMAT_VERBOSE = (
    "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
    "<level>{level: <8}</level> | "
    "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
    "<level>{message}</level>"
)


# ---------------------------------------------------------------------------
# A file sink that fails mid-run: hold, retry for a bounded time, stop gracefully
# ---------------------------------------------------------------------------

# Fixed identifiers, so each transition can be grepped and alerted on.
SINK_FAILED_EVENT = "LOG_SINK_FAILED"
SINK_RECOVERED_EVENT = "LOG_SINK_RECOVERED"
SINK_GAP_EVENT = "LOG_SINK_GAP"
SINK_UNRECOVERABLE_EVENT = "LOG_SINK_UNRECOVERABLE"
SINK_LOST_EVENT = "LOG_SINK_LOST"


@dataclass(frozen=True)
class SinkRetryPolicy:
    """Tuning for a log file that stops taking writes while the server runs.

    max_records / max_bytes: what is held in memory while the file is down. Past either, the
        OLDEST held record is dropped and counted (the newest describe the state the service is
        in when the file returns); the count is written as one LOG_SINK_GAP line on recovery.
    retry_seconds: how long the file may stay down before the server is asked to stop. Long
        enough to free a disk or fix a permission, short enough that "not recording" is bounded.
    retry_interval: the pause between attempts to reopen the file and write.
    replay: on recovery, write the held records in order (True), or drop them and write only
        the LOG_SINK_GAP line (False). Each record carries its own timestamp either way.
    """

    max_records: int = 10_000
    max_bytes: int = 16 * 1024 * 1024
    retry_seconds: float = 300.0
    retry_interval: float = 5.0
    replay: bool = True


def _describe_error(exc: BaseException) -> str:
    """The error's type, and errno/strerror for an OSError -- never its other text, which may
    carry the record being written."""
    if isinstance(exc, OSError) and exc.errno is not None:
        return "{0} errno={1} {2}".format(type(exc).__name__, exc.errno, exc.strerror or "")
    return type(exc).__name__


def _report_sink_event(event: str, detail: str) -> None:
    """The fallback channel: stderr, and a marker file in the temp folder -- never the log.

    The failure cannot be reported through the thing that is broken. Only transitions reach
    here (failed, recovered, gave up, lost at shutdown), so a broken disk does not flood it.
    Never raises.
    """
    line = "{0} {1} {2} pid={3}: {4}".format(
        datetime.now(timezone.utc).isoformat(timespec="seconds"),
        _package_name or PACKAGE_NAME, event, os.getpid(), detail)
    if sys.stderr is not None:
        try:
            sys.stderr.write(line + "\n")
            sys.stderr.flush()
        except Exception:
            pass
    try:
        marker = Path(tempfile.gettempdir()) / "{0}-log-sink.txt".format(_package_name or PACKAGE_NAME)
        with open(marker, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except Exception:
        pass


def _request_graceful_stop() -> None:
    """Ask this process to stop the way Ctrl+C does, never an immediate exit.

    The server's own SIGINT handling (uvicorn and FastMCP install one) drains in-flight work,
    then exits; without a handler Python raises KeyboardInterrupt in the main thread, which
    unwinds through every ``finally``.
    """
    signal.raise_signal(signal.SIGINT)


def _gap_line(dropped: int, down_seconds: float) -> str:
    """One JSONL line recording records that never reached the file (``logs`` reads it)."""
    now = datetime.now(timezone.utc)
    return json.dumps({
        "time": {"repr": now.isoformat(), "timestamp": now.timestamp()},
        "level": {"name": "WARNING", "no": 30},
        "name": __name__,
        "message": "{0} dropped={1} down_seconds={2:.0f}".format(SINK_GAP_EVENT, dropped, down_seconds),
        "event": SINK_GAP_EVENT,
        "dropped": dropped,
    }) + "\n"


class ResilientSink:
    """A loguru sink (``write``/``stop``) around a file sink that may fail while serving.

    Startup is not this class's job: a file that cannot be opened fails setup_logging(), and
    the readiness gate refuses to start. This is the other moment, with clients connected:

    - the record whose write failed, and every one after it, is HELD in memory, bounded by the
      policy. What is held is the formatted line, which the sink's filter has already redacted;
      even so it leaves memory only to the log file itself, and dies with the process;
    - the file is reopened and retried every ``retry_interval`` -- by the next write and by a
      background thread, so a quiet server retries too;
    - on recovery the held records are written in order (``replay``), then one LOG_SINK_GAP
      line if any were dropped;
    - after ``retry_seconds`` without recovery it calls ``on_unrecoverable`` ONCE -- by default
      a graceful stop request -- and keeps holding and retrying while the server drains.

    Every transition is reported once through ``report`` (default: stderr plus a temp-folder
    marker), with counts and the error's type only. A record that cannot be ENCODED is that
    record's problem, not the sink's: it is raised to loguru, which reports and skips it, as
    before.

    ``open_sink(delay)`` returns a fresh inner sink with a ``write(str)``; it is called once at
    construction with ``delay=False`` (so a file that cannot be opened fails here) and again,
    with ``delay=True``, for every retry. ``clock`` and ``background`` exist for tests.
    """

    def __init__(
        self,
        open_sink: Callable[[bool], Any],
        *,
        policy: Optional[SinkRetryPolicy] = None,
        report: Optional[Callable[[str, str], None]] = None,
        on_unrecoverable: Optional[Callable[[], None]] = None,
        clock: Callable[[], float] = time.monotonic,
        background: bool = True,
    ) -> None:
        self._open_sink = open_sink
        self.policy = policy or SinkRetryPolicy()
        self._report = report or _report_sink_event
        self._on_unrecoverable = on_unrecoverable or _request_graceful_stop
        self._clock = clock
        self._background = background
        self._lock = threading.RLock()
        self._held: deque = deque()
        self._held_bytes = 0
        self._dropped = 0
        self._failing_since: Optional[float] = None
        self._last_attempt = 0.0
        self._last_error = ""
        self._gave_up = False
        self._stopped = False
        self._wake = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._sink = open_sink(False)

    @property
    def failing(self) -> bool:
        return self._failing_since is not None

    @property
    def held(self) -> int:
        return len(self._held)

    @property
    def dropped(self) -> int:
        return self._dropped

    def write(self, message: str) -> None:
        message = str(message)      # loguru's Message also carries the record: hold the text only
        with self._lock:
            if self._failing_since is None and self._sink is not None:
                try:
                    self._sink.write(message)
                    return
                except UnicodeError:
                    raise
                except Exception as exc:
                    self._fail(exc)
            self._hold(message)
            self._attempt()

    def poll(self) -> None:
        """One retry tick: what the background thread runs every ``retry_interval``."""
        with self._lock:
            if not self._stopped:
                self._attempt()

    def stop(self) -> None:
        """loguru calls this on ``logger.remove()``: one last attempt, then close."""
        with self._lock:
            self._stopped = True
            self._wake.set()
            if self._failing_since is not None:
                self._flush(self._clock())      # never _attempt: no second stop request
            if self._failing_since is not None and (self._held or self._dropped):
                self._report(SINK_LOST_EVENT, "shutting down with the log file still failing "
                             "({0}); {1} held record(s) and {2} dropped were never written".format(
                                 self._last_error, len(self._held), self._dropped))
                self._held.clear()
                self._held_bytes = 0
            sink, self._sink = self._sink, None
            if sink is not None and hasattr(sink, "stop"):
                try:
                    sink.stop()
                except Exception:
                    pass

    # ------------------------------------------------------------------ internals

    def _fail(self, exc: BaseException) -> None:
        now = self._clock()
        self._failing_since = now
        self._last_attempt = now
        self._last_error = _describe_error(exc)
        self._discard()
        self._report(SINK_FAILED_EVENT, "the log file stopped taking writes ({0}); holding up to "
                     "{1} records in memory and retrying every {2:g}s for {3:g}s".format(
                         self._last_error, self.policy.max_records,
                         self.policy.retry_interval, self.policy.retry_seconds))
        if self._background and not self._stopped and self._thread is None:
            self._thread = threading.Thread(target=self._retry_loop, name="log-sink-retry",
                                            daemon=True)
            self._thread.start()

    def _retry_loop(self) -> None:
        """Ends, under the lock, once the file recovers or the sink stops."""
        while True:
            self._wake.wait(self.policy.retry_interval)
            with self._lock:
                if self._stopped or self._failing_since is None:
                    self._thread = None
                    return
                self._attempt()

    def _hold(self, message: str) -> None:
        self._held.append(message)
        self._held_bytes += len(message)
        while self._held and (len(self._held) > self.policy.max_records
                              or self._held_bytes > self.policy.max_bytes):
            self._held_bytes -= len(self._held.popleft())
            self._dropped += 1

    def _attempt(self, force: bool = False) -> None:
        if self._failing_since is None:
            return
        now = self._clock()
        if force or now - self._last_attempt >= self.policy.retry_interval:
            self._last_attempt = now
            if self._flush(now):
                return
        if not self._gave_up and now - self._failing_since >= self.policy.retry_seconds:
            self._gave_up = True
            self._report(SINK_UNRECOVERABLE_EVENT, "the log file has not taken a write for "
                         "{0:.0f}s ({1}); {2} record(s) held in memory, {3} dropped -- asking the "
                         "server to stop gracefully".format(now - self._failing_since,
                                                            self._last_error, len(self._held),
                                                            self._dropped))
            try:
                self._on_unrecoverable()
            except Exception:
                pass

    def _flush(self, now: float) -> bool:
        """Reopen and write what is held; True once the file took everything."""
        written = 0
        try:
            if self._sink is None:
                self._sink = self._open_sink(True)
            if not self.policy.replay:
                self._dropped += len(self._held)
                self._held.clear()
                self._held_bytes = 0
            while self._held:
                message = self._held[0]
                try:
                    self._sink.write(message)
                    written += 1
                except UnicodeError:
                    self._dropped += 1      # that record's problem; never let it block the rest
                self._held.popleft()
                self._held_bytes -= len(message)
            if self._dropped:
                self._sink.write(_gap_line(self._dropped, now - self._failing_since))
        except Exception as exc:
            self._last_error = _describe_error(exc)
            self._discard()
            return False
        self._report(SINK_RECOVERED_EVENT, "the log file takes writes again after {0:.0f}s; "
                     "{1} held record(s) written, {2} dropped".format(
                         now - self._failing_since, written, self._dropped))
        self._failing_since = None
        self._dropped = 0
        self._gave_up = False
        return True

    def _discard(self) -> None:
        """Drop the failed inner sink; the next attempt opens a fresh one.

        Its open file is closed directly: loguru's ``FileSink.stop()`` would also run the
        retention and (with no rotation) compression of the live file.
        """
        sink, self._sink = self._sink, None
        if sink is None:
            return
        handle = getattr(sink, "_file", None)
        try:
            if handle is not None:
                handle.close()
            elif hasattr(sink, "close"):
                sink.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Module-level state
# ---------------------------------------------------------------------------

_logging_configured: bool = False
_package_name: str = ""
_console_handler_id: Optional[int] = None
_file_handler_id: Optional[int] = None
_redactor: Optional[LogRedactor] = None


# ---------------------------------------------------------------------------
# setup_logging (USL)
# ---------------------------------------------------------------------------

def setup_logging(
    package_name: str = PACKAGE_NAME,
    level: str = "DEBUG",
    console_level: str = "INFO",
    log_to_console: bool = True,
    log_to_file: bool = True,
    log_file: Optional[Path] = None,
    log_dir: Optional[Path] = None,
    console_domain_only: bool = True,
    colorize: bool = True,
    diagnose: bool = False,
    verbose_console: bool = False,
    rotation: str = "10 MB",
    retention: str | int = "7 days",
    service_mode: bool = False,
    sink_retry: Optional[SinkRetryPolicy] = None,
    on_sink_unrecoverable: Optional[Callable[[], None]] = None,
) -> None:
    """Configure Unified Structured Logging (USL).

    USL: Unified JSONL file sink (all sources, DEBUG).
    USL: Request ID patcher for causal chain correlation.

    Console shows domain-only at configured level (human-friendly).
    File captures everything at DEBUG in structured JSON (AI-friendly).

    Timestamps: File sink uses offset-aware format (includes timezone offset).
    All internal timestamps are UTC (P10 convention). Presentation-layer tools
    may convert to local time for display.

    This function is idempotent. Calling it again tears down existing
    sinks and rebuilds them (supports runtime log level changes).

    Args:
        package_name: Python package name prefix for domain filtering.
        level: Minimum level for file sink (default DEBUG = capture everything).
        console_level: Minimum level for console sink (default INFO).
        log_to_console: Enable console (stderr) output.
        log_to_file: Enable unified JSONL file output.
        log_file: Explicit log file path. If None, uses log_dir / "server.log".
        log_dir: Directory for log files. If None, uses current directory.
        console_domain_only: Only show domain logs on console (filter deps).
        colorize: Enable ANSI colors on console.
        diagnose: Show variable values in tracebacks (False in production). Those values
            are rendered from the live frames AFTER redaction runs, so they reach the file
            unredacted -- leave this False wherever the log is kept.
        verbose_console: Use verbose console format with function/line info.
        rotation: File rotation threshold (e.g., "10 MB").
        retention: How long to keep rotated files (e.g., "7 days" or 3).
        service_mode: Skip console if stdout/stderr unavailable (Windows Service).
        sink_retry: How the file sink holds and retries when it fails mid-run
            (SinkRetryPolicy; None = its defaults).
        on_sink_unrecoverable: Called once when the file has not recovered within
            ``sink_retry.retry_seconds``. Default: a graceful stop request (SIGINT).
    """
    global _logging_configured, _package_name
    global _console_handler_id, _file_handler_id, _redactor

    # FIRST, before any sink exists: build and self-test the redactor. A missing or
    # non-detecting content scanner raises RedactionUnavailable here, so the server
    # refuses to start rather than log secrets (a degraded log is a failed server). The
    # file this call would have written gets the REDACTION_UNAVAILABLE event first.
    try:
        _redactor = get_redactor()
    except RedactionUnavailable as exc:
        if log_to_file:
            record_unavailable(log_file or Path(log_dir or ".") / "server.log", exc)
        raise

    _package_name = package_name

    # Tear down existing handlers (idempotent)
    logger.remove()
    _console_handler_id = None
    _file_handler_id = None

    # Install record patcher globally (request_id + stdlib name promotion)
    logger.configure(patcher=_patch_record)

    # Install stdlib logging interception (InterceptHandler on root logger)
    # This captures FastMCP, uvicorn, httpx, and all third-party stdlib logs.
    logging.basicConfig(handlers=[InterceptHandler()], level=0, force=True)

    # --- Console sink (domain-only, human-readable) ---
    if log_to_console and sys.stderr is not None:
        # Skip in service mode when stdout is unavailable
        if service_mode and (sys.stdout is None or not sys.stdout.isatty()):
            pass  # Skip console
        else:
            console_format = CONSOLE_FORMAT_VERBOSE if verbose_console else CONSOLE_FORMAT

            def _domain_filter(record: dict) -> bool:
                """Only pass domain logs to console (filter out deps)."""
                if not console_domain_only:
                    return True
                name = record.get("name", "")
                return name.startswith(package_name) or name == "__main__"

            _console_handler_id = logger.add(
                sys.stderr,
                format=console_format,
                level=console_level,
                filter=_domain_filter,
                colorize=colorize,
                enqueue=True,
                diagnose=diagnose,
            )

    # --- Unified JSONL file sink (all sources, DEBUG) ---
    if log_to_file:
        if log_file is None:
            if log_dir is None:
                log_dir = Path(".")
            log_dir = Path(log_dir)
            log_dir.mkdir(parents=True, exist_ok=True)
            log_file = log_dir / "server.log"
        else:
            log_file = Path(log_file)
            log_file.parent.mkdir(parents=True, exist_ok=True)

        file_options: dict[str, Any] = dict(
            # Redacts again only if the patcher was replaced; a scanned record is marked.
            filter=_redactor.loguru_filter(),
            level=level,
            serialize=True,     # JSONL output (AI-friendly, queryable)
            enqueue=True,       # Async-safe
            backtrace=True,
            diagnose=diagnose,
        )
        if _LoguruFileSink is not None:
            path = str(log_file)

            def _open_file_sink(delay: bool) -> Any:
                return _LoguruFileSink(path, rotation=rotation, retention=retention,
                                       compression="gz", delay=delay)

            # Holds and retries a write that fails mid-run (ResilientSink).
            _file_handler_id = logger.add(
                ResilientSink(_open_file_sink, policy=sink_retry,
                              on_unrecoverable=on_sink_unrecoverable),
                colorize=False, **file_options)
        else:
            _report_sink_event(SINK_FAILED_EVENT, "this loguru has no loguru._file_sink.FileSink: "
                               "the log file is NOT held and retried if it fails mid-run")
            _file_handler_id = logger.add(str(log_file), rotation=rotation, retention=retention,
                                          compression="gz", **file_options)

    _logging_configured = True


# ---------------------------------------------------------------------------
# Logger factory
# ---------------------------------------------------------------------------

def get_logger(name: Optional[str] = None, **context: Any) -> "logger":
    """Get a logger instance, optionally with context binding.

    If logging has not been configured, performs lazy initialization.

    Args:
        name: Logger name, typically __name__ of the calling module.
        **context: Additional context fields to bind to all log messages.

    Returns:
        A loguru Logger instance, optionally bound with context.
    """
    global _logging_configured

    if not _logging_configured:
        setup_logging()

    bound = logger
    if name:
        bound = logger.bind(name=name)
    if context:
        bound = bound.bind(**context)
    return bound


def bind_context(**context: Any) -> "logger":
    """Create a logger with additional context fields.

    Useful for adding request-scoped context like request IDs.
    """
    return logger.bind(**context)


# ---------------------------------------------------------------------------
# Runtime reconfiguration
# ---------------------------------------------------------------------------

def reconfigure_logging(level: str) -> None:
    """Change the log level at runtime by rebuilding all sinks.

    This is the idempotent approach: setup_logging() is re-callable.
    Called by config_watcher when log_level changes.

    Args:
        level: New log level (DEBUG, INFO, WARNING, ERROR, CRITICAL).
    """
    if _logging_configured:
        setup_logging(package_name=_package_name, console_level=level.upper())


# ---------------------------------------------------------------------------
# Shutdown helpers
# ---------------------------------------------------------------------------

def drain_logs() -> None:
    """Drain the loguru enqueue buffer.

    Calls logger.complete() to flush all pending log records from the
    enqueue=True async queue. Must be called at shutdown to ensure no
    log messages are lost.

    Safe to call from sync or async context.
    """
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(logger.complete())
    except RuntimeError:
        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(logger.complete())
        finally:
            loop.close()


def disable_logging() -> None:
    """Disable all logging (primarily for tests)."""
    global _logging_configured, _file_handler_id, _console_handler_id
    logger.remove()
    _file_handler_id = None
    _console_handler_id = None
    _logging_configured = False


def enable_test_logging(level: str = "DEBUG") -> None:
    """Configure logging for tests (console only, no file)."""
    setup_logging(
        level=level,
        console_level=level,
        log_to_console=True,
        log_to_file=False,
        colorize=True,
        diagnose=True,
        console_domain_only=False,  # Show everything in tests
    )
