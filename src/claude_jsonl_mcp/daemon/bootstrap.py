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
from ..paths import get_config_file_path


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

        # Register signal handlers (platform-aware)
        signal.signal(signal.SIGINT, self._signal_handler)
        if sys.platform != 'win32':
            # SIGTERM only available on Unix platforms
            signal.signal(signal.SIGTERM, self._signal_handler)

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

    def _start_mcp_server(self) -> None:
        """Start the MCP server subprocess.

        Launches the server using the Python module entry point.
        """
        try:
            logger.info("Starting MCP server")
            self.mcp_process = subprocess.Popen(
                [sys.executable, '-m', 'claude_jsonl_mcp.server'],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE
            )
            logger.info(f"MCP server started with PID {self.mcp_process.pid}")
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
