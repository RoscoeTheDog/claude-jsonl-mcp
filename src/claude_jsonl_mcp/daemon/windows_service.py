"""Windows service wrapper for the claude-jsonl-mcp bootstrap daemon.

This module provides Windows service infrastructure using pywin32 to wrap
the BootstrapDaemon from bootstrap.py. The service runs at system startup
and manages the bootstrap daemon lifecycle.

Platform Compatibility:
    This module is Windows-only and will raise ImportError on other platforms.

Dependencies:
    Requires pywin32 package (pip install pywin32)
"""

import asyncio
import os
import sys

# Platform check - must happen before pywin32 imports
if sys.platform != 'win32':
    raise ImportError(
        "windows_service module is only available on Windows. "
        f"Current platform: {sys.platform}"
    )

# pywin32 availability check
try:
    import win32serviceutil
    import win32service
    import win32event
    import servicemanager
except ImportError as e:
    raise ImportError(
        "pywin32 is required for Windows service functionality. "
        "Install with: pip install pywin32"
    ) from e

from loguru import logger

from .bootstrap import BootstrapDaemon


class ClaudeJsonlMcpService(win32serviceutil.ServiceFramework):
    """Windows service that runs the claude-jsonl-mcp bootstrap daemon.

    The service:
    - Runs at Windows boot (SERVICE_AUTO_START)
    - Uses per-user service name for isolation
    - Manages BootstrapDaemon lifecycle via asyncio
    - Handles stop signals from Windows Service Control Manager

    Service Management:
        install_service()   - Register with Windows SCM (requires admin)
        start_service()     - Start the service (requires admin)
        stop_service()      - Stop the service (requires admin)
        uninstall_service() - Remove from Windows SCM (requires admin)
    """

    # Service name uses current username for per-user isolation
    _svc_name_ = f'claude-jsonl-mcp-daemon-{os.getlogin()}'
    _svc_display_name_ = f'Claude JSONL MCP Daemon ({os.getlogin()})'
    _svc_description_ = (
        'Bootstrap daemon for claude-jsonl-mcp MCP server. '
        'Monitors user sessions and automatically manages the MCP server process.'
    )

    def __init__(self, args):
        """Initialize the Windows service.

        Args:
            args: Service framework arguments from Windows SCM
        """
        win32serviceutil.ServiceFramework.__init__(self, args)
        self.stop_event = win32event.CreateEvent(None, 0, 0, None)
        self.daemon: BootstrapDaemon | None = None

    def SvcStop(self):
        """Handle service stop request from Windows SCM.

        Sets the stop event and signals the daemon to shut down gracefully.
        """
        logger.info("Service stop requested")
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        win32event.SetEvent(self.stop_event)

        # Signal daemon to stop
        if self.daemon is not None:
            self.daemon.running = False

    def SvcDoRun(self):
        """Main service entry point - runs the bootstrap daemon.

        This method:
        1. Reports SERVICE_RUNNING to SCM (critical - must happen quickly)
        2. Logs service start to Windows event log
        3. Creates BootstrapDaemon instance
        4. Runs daemon async loop until stop signal received
        5. Logs service stop to Windows event log
        """
        # CRITICAL: Report running status to SCM immediately
        # The SCM expects this within ~30 seconds or it will timeout (error 1053)
        self.ReportServiceStatus(win32service.SERVICE_RUNNING)

        # Log start to Windows event log
        servicemanager.LogMsg(
            servicemanager.EVENTLOG_INFORMATION_TYPE,
            servicemanager.PYS_SERVICE_STARTED,
            (self._svc_name_, '')
        )
        logger.info(f"Service {self._svc_name_} starting")

        # Create and run daemon
        try:
            self.daemon = BootstrapDaemon()
        except Exception as e:
            logger.error(f"Failed to create daemon: {e}")
            servicemanager.LogErrorMsg(f"Failed to create daemon: {e}")
            return

        # Run async daemon loop
        try:
            asyncio.run(self.daemon.run())
        except Exception as e:
            logger.error(f"Service error: {e}")
            servicemanager.LogErrorMsg(f"Service error: {e}")

        # Log stop to Windows event log
        logger.info(f"Service {self._svc_name_} stopped")
        servicemanager.LogMsg(
            servicemanager.EVENTLOG_INFORMATION_TYPE,
            servicemanager.PYS_SERVICE_STOPPED,
            (self._svc_name_, '')
        )


def install_service(account: str | None = None) -> None:
    """Install the Windows service.

    Registers the service with Windows Service Control Manager (SCM) with
    SERVICE_AUTO_START to run at system boot.

    Args:
        account: Optional. Windows account to run service as.
                 If None (default), runs as LocalSystem account.
                 Examples: ".\\username" for local account,
                          "DOMAIN\\username" for domain account.

    Raises:
        OSError: If registration fails (typically ACCESS_DENIED if not admin)

    Security Notes:
        - Requires administrator elevation (UAC prompt)
        - LocalSystem has full system privileges (default)
        - Running as user account provides better isolation but requires
          storing credentials or using group managed service account
    """
    try:
        # Use HandleCommandLine with 'install' argument for proper service registration
        # This correctly sets up the PythonClass registry key that pythonservice.exe needs
        import sys

        # Build command line arguments for install
        argv = [sys.argv[0], 'install']
        if account:
            argv.extend(['--username', account])

        # HandleCommandLine will install the service with correct Python class path
        win32serviceutil.HandleCommandLine(
            ClaudeJsonlMcpService,
            argv=argv,
            customInstallOptions='startup=auto'
        )

        logger.info(f"Service {ClaudeJsonlMcpService._svc_name_} installed successfully")

        if account:
            logger.info(f"Service will run as account: {account}")
        else:
            logger.info("Service will run as LocalSystem (full privileges)")

    except Exception as e:
        logger.error(f"Failed to install service: {e}")
        raise


def uninstall_service() -> None:
    """Uninstall the Windows service.

    Removes the service from Windows Service Control Manager (SCM).

    Raises:
        OSError: If removal fails (typically ACCESS_DENIED if not admin)

    Note:
        Requires administrator elevation (UAC prompt)
    """
    try:
        import sys

        # Use HandleCommandLine with 'remove' argument for proper cleanup
        win32serviceutil.HandleCommandLine(
            ClaudeJsonlMcpService,
            argv=[sys.argv[0], 'remove']
        )
        logger.info(f"Service {ClaudeJsonlMcpService._svc_name_} uninstalled successfully")
    except Exception as e:
        logger.error(f"Failed to uninstall service: {e}")
        raise


def start_service() -> None:
    """Start the Windows service.

    Sends start command to Windows Service Control Manager (SCM).

    Raises:
        OSError: If start fails (typically ACCESS_DENIED if not admin)

    Note:
        Requires administrator elevation (UAC prompt)
    """
    try:
        win32serviceutil.StartService(ClaudeJsonlMcpService._svc_name_)
        logger.info(f"Service {ClaudeJsonlMcpService._svc_name_} started successfully")
    except Exception as e:
        logger.error(f"Failed to start service: {e}")
        raise


def stop_service() -> None:
    """Stop the Windows service.

    Sends stop command to Windows Service Control Manager (SCM).

    Raises:
        OSError: If stop fails (typically ACCESS_DENIED if not admin)

    Note:
        Requires administrator elevation (UAC prompt)
    """
    try:
        win32serviceutil.StopService(ClaudeJsonlMcpService._svc_name_)
        logger.info(f"Service {ClaudeJsonlMcpService._svc_name_} stopped successfully")
    except Exception as e:
        logger.error(f"Failed to stop service: {e}")
        raise


if __name__ == '__main__':
    # Support command-line service management
    # Usage: python -m claude_jsonl_mcp.daemon.windows_service install|start|stop|remove
    win32serviceutil.HandleCommandLine(ClaudeJsonlMcpService)
