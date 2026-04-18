"""Unified Structured Logging (USL) for claude-jsonl-mcp.

USL captures all log sources (domain + dependencies) in a single JSONL file at
DEBUG level. Filtering happens at read time, not write time. Request ID
correlation via contextvars enables causal chain tracing across async contexts.

Sinks:
    Console (stderr): Domain-only, configured level, human-readable format.
    File (JSONL):     All sources (domain + deps), DEBUG, serialize=True.

Usage:
    from claude_jsonl_mcp.logging_setup import setup_logging, get_logger, new_request_context

    # At startup
    setup_logging(package_name="claude_jsonl_mcp")

    # In modules
    logger = get_logger(__name__)
    logger.info("Processing request")

    # In MCP tool entry points
    new_request_context()  # Sets request_id for causal chain
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import sys
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from loguru import logger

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
    """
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
# Module-level state
# ---------------------------------------------------------------------------

_logging_configured: bool = False
_package_name: str = ""
_console_handler_id: Optional[int] = None
_file_handler_id: Optional[int] = None


# ---------------------------------------------------------------------------
# setup_logging (USL)
# ---------------------------------------------------------------------------

def setup_logging(
    package_name: str = "claude_jsonl_mcp",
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
    retention: "str | int" = "7 days",
    service_mode: bool = False,
) -> None:
    """Configure Unified Structured Logging (USL).

    USL: Unified JSONL file sink (all sources, DEBUG).
    USL: Request ID patcher for causal chain correlation.

    Console shows domain-only at configured level (human-friendly).
    File captures everything at DEBUG in structured JSON (AI-friendly).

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
        diagnose: Show variable values in tracebacks (False in production).
        verbose_console: Use verbose console format with function/line info.
        rotation: File rotation threshold (e.g., "10 MB").
        retention: How long to keep rotated files (e.g., "7 days" or 3).
        service_mode: Skip console if stdout/stderr unavailable (Windows Service).
    """
    global _logging_configured, _package_name
    global _console_handler_id, _file_handler_id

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

        _file_handler_id = logger.add(
            str(log_file),
            level=level,
            rotation=rotation,
            retention=retention,
            compression="gz",
            serialize=True,     # JSONL output (AI-friendly, queryable)
            enqueue=True,       # Async-safe
            backtrace=True,
            diagnose=diagnose,
        )

    _logging_configured = True


# ---------------------------------------------------------------------------
# Logger factory
# ---------------------------------------------------------------------------

def get_logger(name: Optional[str] = None, **context: Any):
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


def bind_context(**context: Any):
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
