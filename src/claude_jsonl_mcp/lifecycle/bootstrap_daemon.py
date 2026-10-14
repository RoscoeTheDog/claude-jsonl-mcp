# [TEMPLATE:FILE id=01KR6N6EMNC9EWSZMKJBHDNFZB]
"""Bootstrap daemon for managing MCP server lifecycle.

This daemon monitors user session state and configuration changes to
automatically start/stop the MCP server process as needed.

Incorporates fixes for Windows service context:
- Signal handler wrapped in try/except ValueError (non-main thread)
- Multi-candidate Python executable discovery (pythonservice.exe)
- Server stderr read through a pipe by a reader thread that never stops
  (a dead reader would block the child once the pipe fills), redacted line
  by line into mcp_server_stderr.log (owner ruling 2026-10-07)
- Loguru enqueue=True with logger.complete() drain on shutdown
- daemon.log redacted on write (observability/log_redaction.py), refusing to
  start when redaction cannot run, as setup_logging does
- Service-context-aware log directory (ProgramData fallback)
- A server that exits is restarted after the dispatcher's backoff (ADR-013:
  5 s doubling to 300 s, reset after a healthy run; daemon.backoff_base_seconds
  and daemon.backoff_max_seconds override the steps), never on the next poll;
  a config edit lifts the current wait (owner ruling 2026-10-09)

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.

Usage:
    from bootstrap_daemon import BootstrapDaemon
    daemon = BootstrapDaemon()
    asyncio.run(daemon.run())
"""

import asyncio
import json
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from loguru import logger

from ..infrastructure.paths import get_logs_dir, get_config_file_path
from ..template_values import PACKAGE_NAME


# Configuration - Single APP_NAME convention (ADR-009)

# Restart backoff: the perpetual circuit breaker (ADR-013) of BOTH supervisors. The policy lives
# here and dispatcher.py imports it (dispatcher.py raises ImportError off Windows, so it cannot
# live there). These are the defaults; daemon.backoff_base_seconds / daemon.backoff_max_seconds
# override them (ADR-013 G1/G2) -- read by restart_backoff().
BACKOFF_BASE_SECONDS = 5
BACKOFF_MAX_SECONDS = 300
# A run that stayed up this long was healthy and resets the failure count -- the dispatcher's
# STARTUP_GRACE_SECONDS, after which it starts judging a worker by its port.
HEALTHY_RUN_SECONDS = 60


def restart_backoff(settings: Optional[dict]) -> tuple[float, float]:
    """``(base, max)`` seconds of the ADR-013 restart backoff for a loaded config dict.

    ``daemon.backoff_base_seconds`` and ``daemon.backoff_max_seconds``, each defaulting to the
    constants above. FAIL SAFE, as log_redaction.reveal_settings reads its raw keys: a value
    that is not a positive number (a string, a bool, 0, a negative) is logged and the default
    applies. A base above the max needs no rule: every delay is then the max.
    """
    daemon = settings.get("daemon") if isinstance(settings, dict) else None
    if not isinstance(daemon, dict):
        daemon = {}
    bounds = []
    for key, default in (("backoff_base_seconds", BACKOFF_BASE_SECONDS),
                         ("backoff_max_seconds", BACKOFF_MAX_SECONDS)):
        value = daemon.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
            logger.warning("daemon.{} = {!r} is not a positive number of seconds; using {}",
                           key, value, default)
            value = default
        bounds.append(value)
    return bounds[0], bounds[1]


def restart_delay(consecutive_failures: int, base: float = BACKOFF_BASE_SECONDS,
                  cap: float = BACKOFF_MAX_SECONDS) -> float:
    """Seconds to wait before restarting after ``consecutive_failures`` exits (ADR-013).

    ``min(base * 2**consecutive_failures, cap)``, doubled step by step so a float base on a
    breaker that has sat at the plateau for days never overflows.
    """
    delay = base
    for _ in range(consecutive_failures):
        if delay >= cap:
            break
        delay *= 2
    return min(delay, cap)


def configure_logging(log_subdir: Optional[str] = None) -> Path:
    """Configure loguru to write to the platform-appropriate log file.

    Sets up file logging with rotation and optional stderr output.
    Uses enqueue=True for thread-safe async writes; callers MUST call
    ``await logger.complete()`` before process exit to drain the queue.

    Args:
        log_subdir: Optional subdirectory under logs dir (e.g., username
            for per-user dispatcher logs).

    Returns:
        Path to the log file.
    """
    log_dir = get_logs_dir()
    if log_subdir:
        log_dir = log_dir / log_subdir
    log_dir.mkdir(parents=True, exist_ok=True)

    log_file = log_dir / "daemon.log"

    # FIRST, before any sink is touched: the redactor (raises when redaction cannot run).
    redaction_filter = _redaction_filter(log_file)

    # Remove default stderr handler and add file handler
    logger.remove()

    # File handler with rotation - always enabled
    logger.add(
        log_file,
        rotation="10 MB",
        retention=3,
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level:<8} | {name}:{function}:{line} | {message}",
        level="DEBUG",
        filter=redaction_filter,  # every record redacted before it is written
        diagnose=False,  # frame values are rendered AFTER redaction runs: never in the file
        enqueue=True,  # Thread-safe async writes; drain via logger.complete()
    )

    # Console handler - only when running interactively (not as service)
    if sys.stdout is not None and sys.stdout.isatty():
        logger.add(
            sys.stderr,
            format=(
                "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
                "<level>{level:<8}</level> | "
                "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | "
                "<level>{message}</level>"
            ),
            level="DEBUG",
        )

    return log_file


def _missing_redaction_line(exc: BaseException) -> str:
    """The REDACTION_UNAVAILABLE event's text line for a log_redaction.py that cannot import."""
    message = ("REDACTION_UNAVAILABLE missing=observability/log_redaction.py ({0}) "
               "expected={1}.observability.log_redaction".format(
                   type(exc).__name__, (__package__ or "").rpartition(".")[0] or "?"))
    return "{0} | CRITICAL | {1}\n".format(
        datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), message)


def _redaction_filter(log_file: Path):
    """The daemon.log sink's ``filter=``: every record redacted (observability/log_redaction.py).

    Follows setup_logging (observability/logging_setup.py): a degraded log is a failed
    process, so when redaction cannot run the REDACTION_UNAVAILABLE event (what is missing,
    where it was expected -- no payload) is appended to ``log_file`` and the error re-raised
    before any sink exists. Imported lazily, as _stderr_redactor does, so a missing
    log_redaction.py still leaves the event.
    """
    try:
        from ..observability import log_redaction
    except Exception as exc:
        try:
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(_missing_redaction_line(exc))
        except Exception:
            pass
        raise
    try:
        return log_redaction.get_redactor().loguru_filter()
    except log_redaction.RedactionUnavailable as exc:
        log_redaction.record_unavailable(log_file, exc, form="text")
        raise


def _pump_stderr(pipe, sink, redact, placeholder: str) -> None:
    """Copy the server's stderr ``pipe`` to ``sink`` line by line, each line redacted first.

    Runs on the reader thread and must NEVER stop before EOF: the child blocks once the pipe
    fills. So nothing a line does ends the loop -- a line that will not decode, or that the
    redactor raises on, is written as a ``placeholder`` (the redactor's own placeholder form,
    rule ``undecodable`` / ``redaction-error``) and never as raw bytes; a failed write is
    dropped. On EOF the pipe and the sink are closed.
    """
    try:
        for raw in iter(pipe.readline, b""):
            try:
                body = raw.rstrip(b"\r\n")
                ending = raw[len(body):].decode("ascii")
                try:
                    text = body.decode("utf-8")
                except UnicodeDecodeError:
                    line = placeholder.format(rule="undecodable", length=len(body))
                else:
                    try:
                        line = redact(text, "stderr")[0]
                    except Exception:
                        line = placeholder.format(rule="redaction-error", length=len(text))
                sink.write(line + ending)
                sink.flush()
            except Exception:
                pass
    finally:
        for stream in (pipe, sink):
            try:
                stream.close()
            except Exception:
                pass


class BootstrapDaemon:
    """Session-aware daemon that manages MCP server lifecycle.

    The daemon monitors:
    - User session state (active/inactive)
    - Configuration file changes (hot-reload)

    It starts the MCP server when both:
    - User session is active
    - daemon.enabled is True in config

    It stops the server when either condition becomes False.

    A server that exits is restarted only after the ADR-013 backoff (see
    _server_exited); a config edit lifts the wait (see _load_settings).
    """

    # Restart backoff state (ADR-013). Class defaults, so an instance built without
    # __init__ starts clean.
    consecutive_failures: int = 0
    next_restart_at: float = 0.0
    started_at: Optional[float] = None
    _clock = staticmethod(time.monotonic)

    def __init__(self) -> None:
        """Initialize the bootstrap daemon and register signal handlers.

        Configures file logging and registers signal handlers. Signal
        registration is wrapped in try/except ValueError because
        signal.signal() raises ValueError when called from a non-main
        thread (expected in Windows service context).
        """
        self.running = True
        self.mcp_process: Optional[subprocess.Popen] = None
        self.config_mtime: Optional[float] = None
        self._stderr_thread: Optional[threading.Thread] = None

        # Configure file logging
        self.log_file = configure_logging()
        logger.info("Logging configured, writing to: {}", self.log_file)

        # Register signal handlers (platform-aware)
        # Signal handlers only work in the main thread of the main interpreter.
        # When running as a Windows service, we're not in the main thread, so
        # we skip signal registration and rely on the service framework for
        # shutdown (SvcStop sets self.running = False).
        try:
            signal.signal(signal.SIGINT, self._signal_handler)
            if sys.platform != "win32":
                signal.signal(signal.SIGTERM, self._signal_handler)
            logger.debug("Signal handlers registered")
        except ValueError:
            # "signal only works in main thread" - expected in Windows service
            logger.debug("Signal handlers not registered (not in main thread)")

    def _signal_handler(self, signum: int, frame) -> None:
        """Handle shutdown signals gracefully.

        Args:
            signum: Signal number received.
            frame: Current stack frame.
        """
        logger.info("Received signal {}, initiating graceful shutdown", signum)
        self.running = False

    async def run(self) -> None:
        """Main daemon loop that monitors session and config state.

        This async method:
        1. Polls user session state
        2. Detects config file changes and reloads settings
        3. Starts/stops MCP server based on conditions
        4. Handles errors gracefully with backoff

        Callers should invoke via ``asyncio.run(daemon.run())``.
        """
        logger.info("Bootstrap daemon starting")

        try:
            while self.running:
                try:
                    # Load current settings (with hot-reload detection)
                    settings = self._load_settings()

                    # Check session state
                    from session_detector import is_user_session_active
                    session_active = is_user_session_active()

                    # Determine if MCP server should be running
                    should_run = session_active and settings.get("daemon", {}).get("enabled", True)

                    # Manage MCP server lifecycle
                    if should_run and self.mcp_process is None:
                        if self._clock() >= self.next_restart_at:
                            self._start_mcp_server()
                    elif should_run and self.mcp_process is not None:
                        # Check if process crashed
                        if self.mcp_process.poll() is not None:
                            self._server_exited(self.mcp_process.returncode, settings)
                            self._cleanup_process()
                            # Restarted once the backoff has passed
                        elif (self.consecutive_failures
                              and self.started_at is not None
                              and self._clock() - self.started_at >= HEALTHY_RUN_SECONDS):
                            logger.info("MCP server recovered after {} consecutive failures",
                                        self.consecutive_failures)
                            self.consecutive_failures = 0
                    elif not should_run and self.mcp_process is not None:
                        self._stop_mcp_server()

                    # Sleep until next poll
                    poll_seconds = settings.get("daemon", {}).get("config_poll_seconds", 3)
                    await asyncio.sleep(poll_seconds)

                except Exception as e:
                    logger.error("Error in daemon main loop: {}", e)
                    await asyncio.sleep(5)  # Back off on error

        finally:
            # Clean up on shutdown
            logger.info("Bootstrap daemon shutting down")
            if self.mcp_process is not None:
                self._stop_mcp_server()
            # Drain loguru's enqueue thread so final messages are written to disk
            await logger.complete()

    def _server_exited(self, returncode: Optional[int], settings: Optional[dict] = None) -> None:
        """Count an exit and set when the next start may happen (ADR-013 perpetual breaker).

        Every exit while the server should run counts -- a refused start (the readiness
        gate's exit 1) and a crash alike. A run that lasted HEALTHY_RUN_SECONDS starts the
        count over, so one crash after a long healthy run waits the shortest step. The
        steps come from ``settings`` (see restart_backoff).
        """
        now = self._clock()
        if self.started_at is not None and now - self.started_at >= HEALTHY_RUN_SECONDS:
            self.consecutive_failures = 0
        self.consecutive_failures += 1
        delay = restart_delay(self.consecutive_failures, *restart_backoff(settings))
        self.next_restart_at = now + delay
        logger.warning(
            "MCP server process exited with code {}, failure #{}, restart in {:.0f}s",
            returncode, self.consecutive_failures, delay,
        )

    def _load_settings(self) -> dict:
        """Load settings and detect config file changes.

        Returns:
            Current settings dictionary.
        """
        config_path = get_config_file_path()

        # Check if config file has changed
        if config_path.exists():
            current_mtime = config_path.stat().st_mtime
            if self.config_mtime is None or current_mtime != self.config_mtime:
                self.config_mtime = current_mtime
                logger.info("Configuration file changed, reloading settings")
                if self.next_restart_at:
                    # A config edit may be the fix: retry now, keeping the failure count.
                    logger.info("Restart backoff lifted by the configuration change")
                    self.next_restart_at = 0.0

            return json.loads(config_path.read_text())

        return {}

    def _get_python_executable(self) -> str:
        """Get the correct Python executable path.

        When running as a Windows service via pythonservice.exe,
        sys.executable returns the pythonservice.exe path, not a Python
        interpreter. We search multiple candidate locations to find the
        actual Python executable in the venv.

        Search order:
        1. sys.executable if it's already python.exe
        2. Scripts/python.exe relative to sys.prefix
        3. venv/Scripts/python.exe relative to sys.prefix
        4. python.exe next to sys.executable's directory

        Returns:
            Path to the Python executable.
        """
        # If sys.executable is a proper python.exe, use it
        exe_name = Path(sys.executable).name.lower()
        if exe_name in ("python.exe", "python", "python3.exe", "python3"):
            return sys.executable

        # Otherwise, we're likely running via pythonservice.exe
        # Build a list of candidate paths to check
        candidates = []

        if sys.platform == "win32":
            scripts_dir = "Scripts"
            python_name = "python.exe"
        else:
            scripts_dir = "bin"
            python_name = "python"

        # Check sys.prefix/Scripts/python.exe (standard venv layout)
        candidates.append(Path(sys.prefix) / scripts_dir / python_name)

        # Check sys.prefix/venv/Scripts/python.exe (when sys.prefix is
        # the parent app directory, not the venv itself)
        candidates.append(Path(sys.prefix) / "venv" / scripts_dir / python_name)

        # Check next to sys.executable (e.g., same dir as pythonservice.exe)
        exe_dir = Path(sys.executable).parent
        candidates.append(exe_dir / python_name)

        for candidate in candidates:
            if candidate.exists():
                logger.info("Found Python executable: {}", candidate)
                return str(candidate)

        # Last resort fallback
        logger.warning(
            "Could not find venv Python in any of: {}",
            [str(c) for c in candidates],
        )
        logger.warning("Falling back to sys.executable: {}", sys.executable)
        return sys.executable

    def _start_mcp_server(self) -> None:
        """Start the MCP server subprocess.

        Launches the server using the Python module entry point. Its
        stderr (startup errors, and anything a library or native code
        prints) goes through a pipe to a reader thread that writes it to
        mcp_server_stderr.log redacted -- never straight to disk. When
        redaction cannot run, the server is not started (see
        _stderr_redactor).
        """
        try:
            python_exe = self._get_python_executable()
            logger.info("Starting MCP server with Python: {}", python_exe)

            stderr_log = self.log_file.parent / "mcp_server_stderr.log"
            redactor = self._stderr_redactor(stderr_log)
            if redactor is None:
                logger.error("MCP server not started: log redaction unavailable, see {}", stderr_log)
                return
            redact, placeholder = redactor
            sink = open(stderr_log, "w", encoding="utf-8", newline="")
            try:
                self.mcp_process = subprocess.Popen(
                    [python_exe, "-c", f"from {PACKAGE_NAME}.infrastructure.server_entry import main; main()"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
            except BaseException:
                sink.close()
                raise
            self.started_at = self._clock()
            # One daemon reader per server; it owns the sink and closes it at EOF.
            self._stderr_thread = threading.Thread(
                target=_pump_stderr,
                args=(self.mcp_process.stderr, sink, redact, placeholder),
                name="mcp-server-stderr",
                daemon=True,
            )
            self._stderr_thread.start()
            logger.info("MCP server started with PID {}", self.mcp_process.pid)
            logger.info("MCP server stderr -> {}", stderr_log)
        except Exception as e:
            logger.error("Failed to start MCP server: {}", e)
            self._cleanup_process()

    def _stderr_redactor(self, stderr_log: Path):
        """``(redact, placeholder)`` for the server's stderr, or None when redaction cannot run.

        Follows the log sinks (observability/log_redaction.py): a degraded log is a failed
        server, so when the redactor cannot be built the REDACTION_UNAVAILABLE event (what is
        missing, where it was expected -- no payload) is written to the file the stream would
        have filled, replacing its contents so a retry every poll leaves one event, and the
        server is not started. Imported lazily, as server_entry.py does, so a missing
        log_redaction.py still produces the event.
        """
        try:
            from ..observability import log_redaction
        except Exception as exc:
            # The event's own text form, written here because THIS is the file that is missing.
            try:
                with open(stderr_log, "w", encoding="utf-8") as f:
                    f.write(_missing_redaction_line(exc))
            except Exception:
                pass
            return None
        try:
            return log_redaction.get_redactor().redact_text, log_redaction.PLACEHOLDER
        except Exception as exc:
            try:
                open(stderr_log, "w").close()
            except Exception:
                pass
            log_redaction.record_unavailable(stderr_log, exc, form="text")
            return None

    def _stop_mcp_server(self) -> None:
        """Stop the MCP server subprocess gracefully.

        Sends terminate (SIGTERM on Unix, TerminateProcess on Windows)
        and waits up to 5 seconds. Falls back to kill if timeout exceeded.
        Always cleans up the stderr reader in the finally block.
        """
        if self.mcp_process is None:
            return

        try:
            logger.info("Stopping MCP server")
            self.mcp_process.terminate()
            self.mcp_process.wait(timeout=5)
            logger.info("MCP server stopped")
        except subprocess.TimeoutExpired:
            logger.warning("MCP server did not stop gracefully, killing")
            self.mcp_process.kill()
            self.mcp_process.wait()
        except Exception as e:
            logger.error("Error stopping MCP server: {}", e)
        finally:
            self._cleanup_process()

    def _cleanup_process(self) -> None:
        """Clean up the process and let its stderr reader finish.

        The reader owns the log file and closes it at EOF, so it is only waited on here,
        briefly, so the server's last lines reach disk -- never closed under it (a reader
        that stops early would block a child still holding the pipe).
        """
        self.mcp_process = None
        if self._stderr_thread is not None:
            self._stderr_thread.join(timeout=2)
            self._stderr_thread = None


# =============================================================================
# CLI for direct execution
# =============================================================================

if __name__ == "__main__":
    daemon = BootstrapDaemon()
    try:
        asyncio.run(daemon.run())
    except KeyboardInterrupt:
        pass
