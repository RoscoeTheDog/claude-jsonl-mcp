"""Bootstrap daemon for managing MCP server lifecycle.

This daemon monitors user session state and configuration changes to
automatically start/stop the MCP server process as needed.
"""

import asyncio
import signal
import subprocess
import sys
from pathlib import Path
from typing import Optional

from loguru import logger

from .session_detector import is_user_session_active
from ..config import Settings
from ..paths import get_config_file_path, get_logs_dir


def configure_logging() -> Path:
    """Configure loguru to write to the platform-appropriate log file.

    Returns:
        Path to the log file

    Note:
        Creates the log directory if it doesn't exist.
        Configures rotation at 10MB and retention of 3 backup files.
    """
    log_dir = get_logs_dir()
    log_dir.mkdir(parents=True, exist_ok=True)

    log_file = log_dir / "daemon.log"

    # Remove default stderr handler and add file handler
    logger.remove()

    # Add file handler with rotation
    logger.add(
        log_file,
        rotation="10 MB",
        retention=3,
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level:<8} | {name}:{function}:{line} | {message}",
        level="DEBUG",
        enqueue=True,  # Thread-safe async writes; queue drained on shutdown via logger.complete()
    )

    # Also log to stderr if not running as a service (for debugging)
    if sys.stdout is not None and sys.stdout.isatty():
        logger.add(
            sys.stderr,
            format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level:<8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | <level>{message}</level>",
            level="DEBUG",
        )

    return log_file


class BootstrapDaemon:
    """Session-aware daemon that manages MCP server lifecycle.

    The daemon monitors:
    - User session state (active/inactive)
    - Configuration file changes (hot-reload)

    It starts the MCP server when both:
    - User session is active
    - daemon.enabled is True in config

    It stops the server when either condition becomes False.
    """

    def __init__(self) -> None:
        """Initialize the bootstrap daemon and register signal handlers."""
        self.running = True
        self.mcp_process: Optional[subprocess.Popen] = None
        self.config_mtime: Optional[float] = None

        # Configure file logging
        self.log_file = configure_logging()
        logger.info(f"Logging configured, writing to: {self.log_file}")

        # Register signal handlers (platform-aware)
        # Note: Signal handlers only work in the main thread of the main interpreter.
        # When running as a Windows service, we're not in the main thread, so we
        # skip signal registration and rely on the service framework for shutdown.
        try:
            signal.signal(signal.SIGINT, self._signal_handler)
            if sys.platform != 'win32':
                # SIGTERM only available on Unix platforms
                signal.signal(signal.SIGTERM, self._signal_handler)
        except ValueError:
            # "signal only works in main thread" - expected when running as Windows service
            logger.debug("Signal handlers not registered (not in main thread)")

    def _signal_handler(self, signum: int, frame) -> None:
        """Handle shutdown signals gracefully.

        Args:
            signum: Signal number received
            frame: Current stack frame
        """
        logger.info(f"Received signal {signum}, initiating graceful shutdown")
        self.running = False

    async def run(self) -> None:
        """Main daemon loop that monitors session and config state.

        This async method:
        1. Polls user session state
        2. Detects config file changes and reloads settings
        3. Starts/stops MCP server based on conditions
        4. Handles errors gracefully with backoff
        """
        logger.info("Bootstrap daemon starting")

        try:
            while self.running:
                try:
                    # Load current settings (with hot-reload detection)
                    settings = self._load_settings()

                    # Check session state
                    session_active = is_user_session_active()

                    # Determine if MCP server should be running
                    should_run = session_active and settings.daemon.enabled

                    # Manage MCP server lifecycle
                    if should_run and self.mcp_process is None:
                        self._start_mcp_server()
                    elif not should_run and self.mcp_process is not None:
                        self._stop_mcp_server()

                    # Sleep until next poll
                    await asyncio.sleep(settings.daemon.session_poll_seconds)

                except Exception as e:
                    logger.error(f"Error in daemon main loop: {e}")
                    await asyncio.sleep(5)  # Back off on error

        finally:
            # Clean up on shutdown
            logger.info("Bootstrap daemon shutting down")
            if self.mcp_process is not None:
                self._stop_mcp_server()
            # Drain loguru's enqueue thread so final messages are written to disk
            await logger.complete()

    def _load_settings(self) -> Settings:
        """Load settings and detect config file changes.

        Returns:
            Current Settings instance

        Note:
            Updates self.config_mtime when file changes detected.
        """
        config_path = get_config_file_path()

        # Check if config file has changed
        if config_path.exists():
            current_mtime = config_path.stat().st_mtime
            if self.config_mtime is None or current_mtime != self.config_mtime:
                self.config_mtime = current_mtime
                logger.info("Configuration file changed, reloading settings")

        return Settings()

    def _get_python_executable(self) -> str:
        """Get the correct Python executable path.

        When running as a Windows service via pythonservice.exe, sys.executable
        returns the pythonservice.exe path, not a Python interpreter. We need
        to find the actual Python executable in the venv.

        Search order:
        1. sys.executable if it's already python.exe
        2. Scripts/python.exe relative to sys.prefix
        3. venv/Scripts/python.exe relative to sys.prefix (for cases where
           sys.prefix is the parent of the venv, not the venv itself)
        4. Scripts/python.exe relative to sys.executable's directory

        Returns:
            Path to the Python executable
        """
        # If sys.executable is a proper python.exe, use it
        exe_name = Path(sys.executable).name.lower()
        if exe_name in ('python.exe', 'python', 'python3.exe', 'python3'):
            return sys.executable

        # Otherwise, we're likely running via pythonservice.exe
        # Build a list of candidate paths to check
        candidates = []

        if sys.platform == 'win32':
            scripts_dir = 'Scripts'
            python_name = 'python.exe'
        else:
            scripts_dir = 'bin'
            python_name = 'python'

        # Check sys.prefix/Scripts/python.exe (standard venv layout)
        candidates.append(Path(sys.prefix) / scripts_dir / python_name)

        # Check sys.prefix/venv/Scripts/python.exe (when sys.prefix is
        # the parent app directory, not the venv itself)
        candidates.append(Path(sys.prefix) / 'venv' / scripts_dir / python_name)

        # Check next to sys.executable (e.g., same dir as pythonservice.exe)
        exe_dir = Path(sys.executable).parent
        candidates.append(exe_dir / python_name)

        for candidate in candidates:
            if candidate.exists():
                logger.info(f"Found Python executable: {candidate}")
                return str(candidate)

        # Last resort fallback
        logger.warning(f"Could not find venv Python in any of: {[str(c) for c in candidates]}")
        logger.warning(f"Falling back to sys.executable: {sys.executable}")
        return sys.executable

    def _start_mcp_server(self) -> None:
        """Start the MCP server subprocess.

        Launches the server using the Python module entry point.
        Captures stderr to a log file for debugging startup failures.
        """
        try:
            python_exe = self._get_python_executable()
            logger.info(f"Starting MCP server with Python: {python_exe}")

            # Redirect stderr to a log file instead of PIPE to:
            # 1. Prevent pipe buffer blocking if the server writes a lot
            # 2. Capture startup errors for debugging
            stderr_log = self.log_file.parent / "mcp_server_stderr.log"
            self._stderr_file = open(stderr_log, 'w', encoding='utf-8')

            self.mcp_process = subprocess.Popen(
                [python_exe, '-m', 'claude_jsonl_mcp.server'],
                stdout=subprocess.DEVNULL,
                stderr=self._stderr_file,
            )
            logger.info(f"MCP server started with PID {self.mcp_process.pid}")
            logger.info(f"MCP server stderr -> {stderr_log}")
        except Exception as e:
            logger.error(f"Failed to start MCP server: {e}")
            self.mcp_process = None

    def _stop_mcp_server(self) -> None:
        """Stop the MCP server subprocess gracefully.

        Sends SIGTERM (Unix) or terminate (Windows) and waits up to 5 seconds.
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
            logger.error(f"Error stopping MCP server: {e}")
        finally:
            self.mcp_process = None
            # Close stderr log file handle
            if hasattr(self, '_stderr_file') and self._stderr_file:
                try:
                    self._stderr_file.close()
                except Exception:
                    pass
                self._stderr_file = None
