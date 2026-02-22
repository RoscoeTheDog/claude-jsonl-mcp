"""Windows service wrapper for the claude-jsonl-mcp multi-user dispatcher.

This module provides Windows service infrastructure using pywin32 to wrap
the MultiUserDispatcher. The service runs as LocalSystem at system startup
and manages per-user MCP server workers via session change events.

Architecture:
    The service is a single system-wide instance (no per-user service name).
    It accepts SERVICE_CONTROL_SESSIONCHANGE events to detect user logon/logoff
    and delegates to MultiUserDispatcher for worker lifecycle management.

Platform Compatibility:
    This module is Windows-only and will raise ImportError on other platforms.

Dependencies:
    Requires pywin32 package (pip install pywin32)
"""

import asyncio
import sys
from pathlib import Path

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

from .dispatcher import MultiUserDispatcher

# WTS session change event types
WTS_SESSION_LOGON = 5
WTS_SESSION_LOGOFF = 6


class ClaudeJsonlMcpService(win32serviceutil.ServiceFramework):
    """Windows service that runs the multi-user MCP dispatcher.

    The service:
    - Runs at Windows boot (SERVICE_AUTO_START) as LocalSystem
    - Single system-wide service name (no per-user suffix)
    - Accepts SESSION_CHANGE events for user logon/logoff detection
    - Manages MultiUserDispatcher lifecycle via asyncio

    Service Management:
        install_service()   - Register with Windows SCM (requires admin)
        start_service()     - Start the service (requires admin)
        stop_service()      - Stop the service (requires admin)
        uninstall_service() - Remove from Windows SCM (requires admin)
    """

    _svc_name_ = 'claude-jsonl-mcp-daemon'
    _svc_display_name_ = 'Claude JSONL MCP Daemon'
    _svc_description_ = (
        'Multi-user dispatcher for claude-jsonl-mcp MCP server. '
        'Monitors user sessions and manages per-user MCP server processes.'
    )

    def __init__(self, args):
        """Initialize the Windows service.

        Args:
            args: Service framework arguments from Windows SCM
        """
        win32serviceutil.ServiceFramework.__init__(self, args)
        self.stop_event = win32event.CreateEvent(None, 0, 0, None)
        self.dispatcher: MultiUserDispatcher | None = None

    def GetAcceptedControls(self):
        """Declare that we accept session change notifications.

        Returns:
            Bitmask of accepted service controls including SESSION_CHANGE
        """
        rc = win32serviceutil.ServiceFramework.GetAcceptedControls(self)
        rc |= win32service.SERVICE_ACCEPT_SESSIONCHANGE
        return rc

    def SvcOtherEx(self, control, event_type, data):
        """Handle extended service control events.

        Processes SESSION_CHANGE events to detect user logon and logoff,
        forwarding them to the dispatcher.

        Args:
            control: Service control code
            event_type: Event type within the control
            data: Tuple containing event-specific data (session_id for session events)
        """
        if control == win32service.SERVICE_CONTROL_SESSIONCHANGE:
            if data and len(data) > 0:
                session_id = data[0]
            else:
                logger.warning("SESSION_CHANGE event with no session data")
                return

            if event_type == WTS_SESSION_LOGON:
                logger.info(f"WTS_SESSION_LOGON: session {session_id}")
                if self.dispatcher:
                    self.dispatcher.on_session_logon(session_id)
            elif event_type == WTS_SESSION_LOGOFF:
                logger.info(f"WTS_SESSION_LOGOFF: session {session_id}")
                if self.dispatcher:
                    self.dispatcher.on_session_logoff(session_id)

    def SvcStop(self):
        """Handle service stop request from Windows SCM.

        Sets the stop event and signals the dispatcher to shut down gracefully.
        """
        logger.info("Service stop requested")
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        win32event.SetEvent(self.stop_event)

        if self.dispatcher is not None:
            self.dispatcher.running = False

    def SvcDoRun(self):
        """Main service entry point - runs the multi-user dispatcher.

        This method:
        1. Reports SERVICE_RUNNING to SCM (critical - must happen quickly)
        2. Logs service start to Windows event log
        3. Creates MultiUserDispatcher instance
        4. Runs dispatcher async loop until stop signal received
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

        # Create and run dispatcher
        try:
            self.dispatcher = MultiUserDispatcher()
        except Exception as e:
            logger.error(f"Failed to create dispatcher: {e}")
            servicemanager.LogErrorMsg(f"Failed to create dispatcher: {e}")
            return

        # Run async dispatcher loop
        # NOTE: We can't use asyncio.run() or the default ProactorEventLoop in a
        # Windows service because they try to install signal handlers, which fails
        # with "set_wakeup_fd only works in main thread".
        #
        # Solution: Use WindowsSelectorEventLoopPolicy which doesn't use signals,
        # and create the event loop manually.
        try:
            # Use selector event loop policy to avoid signal handler issues
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(self.dispatcher.run())
            finally:
                loop.close()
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
    """
    import winreg

    svc_name = ClaudeJsonlMcpService._svc_name_
    svc_display = ClaudeJsonlMcpService._svc_display_name_
    svc_desc = ClaudeJsonlMcpService._svc_description_

    # Get pythonservice.exe path - it should be in the venv alongside python.exe
    import sys
    python_exe = sys.executable
    venv_dir = Path(python_exe).parent.parent
    pythonservice_exe = venv_dir / "pythonservice.exe"

    if not pythonservice_exe.exists():
        # Fallback: check in Scripts directory (some pywin32 installs put it there)
        pythonservice_exe = venv_dir / "Scripts" / "pythonservice.exe"

    if not pythonservice_exe.exists():
        raise FileNotFoundError(
            f"pythonservice.exe not found. Expected at {venv_dir / 'pythonservice.exe'}"
        )

    binary_path = f'"{pythonservice_exe}"'

    # CRITICAL: serviceClassString must be the fully-qualified class name
    # This gets written to the registry as the PythonClass value, which
    # pythonservice.exe uses to know which class to instantiate.
    service_class_string = f'{__name__}.{ClaudeJsonlMcpService.__name__}'

    try:
        # Create the service using win32service directly
        hs = win32service.OpenSCManager(None, None, win32service.SC_MANAGER_ALL_ACCESS)
        try:
            # Try to open existing service first
            try:
                existing = win32service.OpenService(hs, svc_name, win32service.SERVICE_ALL_ACCESS)
                win32service.CloseServiceHandle(existing)
                # Service exists - delete it first
                logger.info(f"Service {svc_name} already exists, removing...")
                win32serviceutil.RemoveService(svc_name)
                import time
                time.sleep(1)
            except Exception:
                pass  # Service doesn't exist, that's fine

            # Create the service
            h = win32service.CreateService(
                hs,
                svc_name,
                svc_display,
                win32service.SERVICE_ALL_ACCESS,
                win32service.SERVICE_WIN32_OWN_PROCESS,
                win32service.SERVICE_AUTO_START,  # Auto-start on boot
                win32service.SERVICE_ERROR_NORMAL,
                binary_path,
                None,  # load order group
                False,  # bFetchTag - don't need a tag
                None,  # dependencies
                account,  # service account (None = LocalSystem)
                None,  # password
            )
            win32service.CloseServiceHandle(h)

            # Set description using ChangeServiceConfig2
            try:
                hs2 = win32service.OpenService(
                    win32service.OpenSCManager(None, None, win32service.SC_MANAGER_ALL_ACCESS),
                    svc_name,
                    win32service.SERVICE_CHANGE_CONFIG
                )
                try:
                    win32service.ChangeServiceConfig2(
                        hs2,
                        win32service.SERVICE_CONFIG_DESCRIPTION,
                        svc_desc
                    )
                finally:
                    win32service.CloseServiceHandle(hs2)
            except Exception as e:
                logger.warning(f"Could not set service description: {e}")

            # Configure failure recovery actions - mirrors ADR-013 backoff
            # at the SCM level so the daemon itself restarts on crash.
            # Delays: 5s -> 10s -> 30s (matching BACKOFF_BASE_SECONDS progression)
            # ResetPeriod: 86400s (24h) to reset failure counter
            try:
                hs3 = win32service.OpenService(
                    win32service.OpenSCManager(None, None, win32service.SC_MANAGER_ALL_ACCESS),
                    svc_name,
                    win32service.SERVICE_CHANGE_CONFIG,
                )
                try:
                    win32service.ChangeServiceConfig2(
                        hs3,
                        win32service.SERVICE_CONFIG_FAILURE_ACTIONS,
                        {
                            "ResetPeriod": 86400,
                            "RebootMsg": "",
                            "Command": "",
                            "Actions": [
                                (win32service.SC_ACTION_RESTART, 5000),
                                (win32service.SC_ACTION_RESTART, 10000),
                                (win32service.SC_ACTION_RESTART, 30000),
                            ],
                        },
                    )
                    logger.info("Configured service failure recovery actions")
                finally:
                    win32service.CloseServiceHandle(hs3)
            except Exception as e:
                logger.warning(f"Could not set failure recovery actions: {e}")

            # Write PythonClass to registry
            # This is CRITICAL - pythonservice.exe reads this to know which class to load
            reg_path = f"SYSTEM\\CurrentControlSet\\Services\\{svc_name}\\PythonClass"
            try:
                key = winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, reg_path, 0, winreg.KEY_WRITE)
                winreg.SetValueEx(key, None, 0, winreg.REG_SZ, service_class_string)
                winreg.CloseKey(key)
                logger.info(f"Set PythonClass registry value to: {service_class_string}")
            except Exception as e:
                logger.error(f"Failed to set PythonClass registry: {e}")
                raise

        finally:
            win32service.CloseServiceHandle(hs)

        logger.info(f"Service {svc_name} installed successfully")

        if account:
            logger.info(f"Service will run as account: {account}")
        else:
            logger.info("Service will run as LocalSystem (full privileges)")

    except win32service.error as e:
        error_code = e.winerror
        if error_code == 5:  # ACCESS_DENIED
            raise PermissionError(
                "Access denied. Run as Administrator to install the service."
            ) from e
        elif error_code == 1073:  # SERVICE_EXISTS
            raise RuntimeError(
                f"Service {svc_name} already exists. Uninstall first or use --force."
            ) from e
        else:
            raise OSError(f"Failed to install service: {e}") from e
    except Exception as e:
        logger.error(f"Failed to install service: {e}")
        raise


def uninstall_service() -> None:
    """Uninstall the Windows service.

    Removes the service from Windows Service Control Manager (SCM).

    Raises:
        OSError: If removal fails (typically ACCESS_DENIED if not admin)
    """
    try:
        import sys

        win32serviceutil.HandleCommandLine(
            ClaudeJsonlMcpService,
            argv=[sys.argv[0], 'remove']
        )
        logger.info(f"Service {ClaudeJsonlMcpService._svc_name_} uninstalled successfully")
    except Exception as e:
        logger.error(f"Failed to uninstall service: {e}")
        raise


def start_service(timeout: int = 30) -> None:
    """Start the Windows service and wait for it to be running.

    Sends start command to Windows Service Control Manager (SCM) and waits
    for the service to reach RUNNING state.

    Args:
        timeout: Maximum seconds to wait for service to start (default: 30)

    Raises:
        OSError: If start fails (typically ACCESS_DENIED if not admin)
        TimeoutError: If service doesn't reach RUNNING state within timeout
    """
    import time

    try:
        svc_name = ClaudeJsonlMcpService._svc_name_

        # Send start command
        win32serviceutil.StartService(svc_name)
        logger.info(f"Start command sent to {svc_name}")

        # Wait for service to actually start
        start_time = time.time()
        while time.time() - start_time < timeout:
            try:
                status = win32serviceutil.QueryServiceStatus(svc_name)
                # status[1] is the dwCurrentState
                # SERVICE_RUNNING = 4, SERVICE_STOPPED = 1, SERVICE_START_PENDING = 2
                if status[1] == win32service.SERVICE_RUNNING:
                    logger.info(f"Service {svc_name} started successfully")
                    return
                elif status[1] == win32service.SERVICE_STOPPED:
                    # Service stopped - it crashed during startup
                    raise RuntimeError(
                        f"Service {svc_name} stopped unexpectedly during startup. "
                        "Check Windows Event Log for details: "
                        "Get-EventLog -LogName Application -Source 'Python Service' -Newest 5"
                    )
                # Still starting, wait a bit
                time.sleep(0.5)
            except Exception as query_err:
                if "SERVICE_RUNNING" not in str(query_err):
                    raise
                time.sleep(0.5)

        # Timeout reached
        raise TimeoutError(
            f"Service {svc_name} did not start within {timeout} seconds. "
            "Check Windows Event Log for details."
        )

    except Exception as e:
        logger.error(f"Failed to start service: {e}")
        raise


def stop_service() -> None:
    """Stop the Windows service.

    Sends stop command to Windows Service Control Manager (SCM).

    Raises:
        OSError: If stop fails (typically ACCESS_DENIED if not admin)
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
