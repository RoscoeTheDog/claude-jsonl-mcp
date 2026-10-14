# [TEMPLATE:FILE id=01KR6N6EPAWMWSY11HD3BFRGPY]
"""
Windows Service utilities for [APP_NAME_UPPER] daemon.

Provides direct win32service API functions for service installation, management,
and querying. These functions avoid using win32serviceutil.HandleCommandLine()
which calls sys.exit() internally (BUG-11).

Cross-platform safety: Conditional imports allow module to be imported on
non-Windows systems for type checking without errors.
"""

import sys
from pathlib import Path
from typing import Optional

# Conditional imports for Windows-specific modules
if sys.platform == "win32":
    import ctypes
    import pywintypes
    import win32service


class ServiceError(Exception):
    """Base exception for service operations."""
    pass


class AdminRequiredError(ServiceError):
    """Raised when admin privileges are required but not available."""
    pass


def is_admin() -> bool:
    """
    Check if current process has administrator privileges.

    Returns:
        True if running as administrator, False otherwise.

    Note:
        Windows only. Returns False on non-Windows platforms.
    """
    if sys.platform != "win32":
        return False

    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def install_service(
    service_class: str,
    service_name: str,
    display_name: str,
    description: str,
    start_type: Optional[int] = None
) -> None:
    """
    Install a Windows service using direct win32service API.

    Args:
        service_class: Python class path (e.g., 'PACKAGE_NAME.lifecycle.windows_service.DaemonService')
        service_name: Internal service name (e.g., 'APP_NAMEDaemon')
        display_name: Display name shown in Services UI
        description: Service description
        start_type: Service start type (default: SERVICE_AUTO_START)

    Raises:
        AdminRequiredError: If not running with admin privileges
        ServiceError: If service installation fails

    Note:
        Requires administrator privileges. The service is configured to start
        automatically on system boot (SERVICE_AUTO_START).
    """
    if sys.platform != "win32":
        raise ServiceError("Service installation only supported on Windows")

    if not is_admin():
        raise AdminRequiredError(
            "Administrator privileges required to install the [APP_NAME_UPPER] service. "
            "Please run the command in an elevated terminal (Run as Administrator)."
        )

    if start_type is None:
        start_type = win32service.SERVICE_AUTO_START

    hSCM = None
    hService = None

    try:
        # Open Service Control Manager with create service access
        hSCM = win32service.OpenSCManager(
            None,  # Local machine
            None,  # ServicesActive database
            win32service.SC_MANAGER_CREATE_SERVICE
        )

        # Get the pythonservice.exe path.
        # Prefer the venv-root copy (where DLLs and ._pth file live) over
        # the original inside site-packages/win32/. The ._pth file that
        # configures sys.path for the service sits next to the venv-root
        # copy, NOT next to the site-packages/win32/ original.
        import os
        import win32api
        venv_root = Path(sys.prefix)
        venv_root_exe = venv_root / "pythonservice.exe"
        if venv_root_exe.exists():
            pythonservice_exe = str(venv_root_exe)
        else:
            # Fallback to site-packages/win32/ (original pywin32 location)
            pythonservice_exe = os.path.join(
                os.path.dirname(win32api.__file__),
                "pythonservice.exe"
            )

        # Build binary path with service class argument
        binary_path = f'"{pythonservice_exe}" "{service_class}"'

        # Try to create the service; if it already exists, open and reconfigure
        try:
            hService = win32service.CreateService(
                hSCM,
                service_name,
                display_name,
                win32service.SERVICE_ALL_ACCESS,
                win32service.SERVICE_WIN32_OWN_PROCESS,
                start_type,
                win32service.SERVICE_ERROR_NORMAL,
                binary_path,
                None,  # No load ordering group
                False, # No tag identifier
                None,  # No dependencies
                None,  # LocalSystem account
                None   # No password
            )
        except pywintypes.error as create_err:
            # ERROR_SERVICE_EXISTS = 1073
            if create_err.winerror == 1073:
                # Service already registered -- open it and update config
                hService = win32service.OpenService(
                    hSCM, service_name, win32service.SERVICE_ALL_ACCESS
                )
                win32service.ChangeServiceConfig(
                    hService,
                    win32service.SERVICE_WIN32_OWN_PROCESS,
                    start_type,
                    win32service.SERVICE_ERROR_NORMAL,
                    binary_path,
                    None,  # load order group
                    False, # tag id
                    None,  # dependencies
                    None,  # account
                    None,  # password
                    display_name,
                )
            else:
                raise

        # Set service description
        win32service.ChangeServiceConfig2(
            hService,
            win32service.SERVICE_CONFIG_DESCRIPTION,
            description
        )

    except pywintypes.error as e:
        raise ServiceError(f"Failed to install service: {e}") from e
    except Exception as e:
        raise ServiceError(f"Unexpected error during service installation: {e}") from e
    finally:
        # Clean up handles
        if hService:
            win32service.CloseServiceHandle(hService)
        if hSCM:
            win32service.CloseServiceHandle(hSCM)


def uninstall_service(service_name: str) -> None:
    """
    Uninstall a Windows service.

    Args:
        service_name: Name of the service to uninstall

    Raises:
        AdminRequiredError: If not running with admin privileges
        ServiceError: If service uninstallation fails
    """
    if sys.platform != "win32":
        raise ServiceError("Service uninstallation only supported on Windows")

    if not is_admin():
        raise AdminRequiredError(
            "Administrator privileges required to uninstall the [APP_NAME_UPPER] service. "
            "Please run the command in an elevated terminal (Run as Administrator)."
        )

    hSCM = None
    hService = None

    try:
        # Open Service Control Manager
        hSCM = win32service.OpenSCManager(
            None,
            None,
            win32service.SC_MANAGER_CONNECT
        )

        # Open the service with DELETE access
        # DELETE constant value is 0x00010000 (from winnt.h)
        DELETE = 0x00010000
        hService = win32service.OpenService(
            hSCM,
            service_name,
            DELETE
        )

        # Delete the service
        win32service.DeleteService(hService)

    except pywintypes.error as e:
        if e.winerror == 1060:  # ERROR_SERVICE_DOES_NOT_EXIST
            raise ServiceError(f"Service '{service_name}' does not exist") from e
        raise ServiceError(f"Failed to uninstall service: {e}") from e
    except Exception as e:
        raise ServiceError(f"Unexpected error during service uninstallation: {e}") from e
    finally:
        if hService:
            win32service.CloseServiceHandle(hService)
        if hSCM:
            win32service.CloseServiceHandle(hSCM)


def start_service(service_name: str) -> None:
    """
    Start a Windows service.

    Args:
        service_name: Name of the service to start

    Raises:
        ServiceError: If service cannot be started
    """
    if sys.platform != "win32":
        raise ServiceError("Service start only supported on Windows")

    hSCM = None
    hService = None

    try:
        hSCM = win32service.OpenSCManager(
            None,
            None,
            win32service.SC_MANAGER_CONNECT
        )

        hService = win32service.OpenService(
            hSCM,
            service_name,
            win32service.SERVICE_START
        )

        win32service.StartService(hService, None)

    except pywintypes.error as e:
        if e.winerror == 1060:  # ERROR_SERVICE_DOES_NOT_EXIST
            raise ServiceError(f"Service '{service_name}' does not exist") from e
        elif e.winerror == 1056:  # ERROR_SERVICE_ALREADY_RUNNING
            # Service already running is not an error
            pass
        else:
            raise ServiceError(f"Failed to start service: {e}") from e
    except Exception as e:
        raise ServiceError(f"Unexpected error starting service: {e}") from e
    finally:
        if hService:
            win32service.CloseServiceHandle(hService)
        if hSCM:
            win32service.CloseServiceHandle(hSCM)


def stop_service(service_name: str) -> None:
    """
    Stop a Windows service.

    Args:
        service_name: Name of the service to stop

    Raises:
        ServiceError: If service cannot be stopped
    """
    if sys.platform != "win32":
        raise ServiceError("Service stop only supported on Windows")

    hSCM = None
    hService = None

    try:
        hSCM = win32service.OpenSCManager(
            None,
            None,
            win32service.SC_MANAGER_CONNECT
        )

        hService = win32service.OpenService(
            hSCM,
            service_name,
            win32service.SERVICE_STOP
        )

        win32service.ControlService(
            hService,
            win32service.SERVICE_CONTROL_STOP
        )

    except pywintypes.error as e:
        if e.winerror == 1060:  # ERROR_SERVICE_DOES_NOT_EXIST
            raise ServiceError(f"Service '{service_name}' does not exist") from e
        elif e.winerror == 1062:  # ERROR_SERVICE_NOT_ACTIVE
            # Service already stopped is not an error
            pass
        else:
            raise ServiceError(f"Failed to stop service: {e}") from e
    except Exception as e:
        raise ServiceError(f"Unexpected error stopping service: {e}") from e
    finally:
        if hService:
            win32service.CloseServiceHandle(hService)
        if hSCM:
            win32service.CloseServiceHandle(hSCM)


def query_service(service_name: str) -> dict:
    """
    Query Windows service status.

    Args:
        service_name: Name of the service to query

    Returns:
        Dictionary containing:
            - state: Current service state (int)
            - state_name: Human-readable state name (str)
            - pid: Process ID (0 if not running)
            - controls_accepted: Controls the service accepts (int)

    Raises:
        ServiceError: If service cannot be queried
    """
    if sys.platform != "win32":
        raise ServiceError("Service query only supported on Windows")

    hSCM = None
    hService = None

    try:
        hSCM = win32service.OpenSCManager(
            None,
            None,
            win32service.SC_MANAGER_CONNECT
        )

        hService = win32service.OpenService(
            hSCM,
            service_name,
            win32service.SERVICE_QUERY_STATUS
        )

        status = win32service.QueryServiceStatusEx(hService)

        # Map state constants to names
        state_names = {
            win32service.SERVICE_STOPPED: "STOPPED",
            win32service.SERVICE_START_PENDING: "START_PENDING",
            win32service.SERVICE_STOP_PENDING: "STOP_PENDING",
            win32service.SERVICE_RUNNING: "RUNNING",
            win32service.SERVICE_CONTINUE_PENDING: "CONTINUE_PENDING",
            win32service.SERVICE_PAUSE_PENDING: "PAUSE_PENDING",
            win32service.SERVICE_PAUSED: "PAUSED",
        }

        # QueryServiceStatusEx returns a tuple with the following structure:
        # (ServiceType, CurrentState, ControlsAccepted, Win32ExitCode, ServiceSpecificExitCode,
        #  CheckPoint, WaitHint, ProcessId, ServiceFlags)
        # We extract what we need from the tuple
        current_state = status[1] if isinstance(status, tuple) else 0  # type: ignore
        controls_accepted = status[2] if isinstance(status, tuple) else 0  # type: ignore
        process_id = status[7] if isinstance(status, tuple) and len(status) > 7 else 0  # type: ignore

        return {
            "state": current_state,
            "state_name": state_names.get(current_state, "UNKNOWN"),
            "pid": process_id,
            "controls_accepted": controls_accepted,
        }

    except pywintypes.error as e:
        if e.winerror == 1060:  # ERROR_SERVICE_DOES_NOT_EXIST
            raise ServiceError(f"Service '{service_name}' does not exist") from e
        raise ServiceError(f"Failed to query service: {e}") from e
    except Exception as e:
        raise ServiceError(f"Unexpected error querying service: {e}") from e
    finally:
        if hService:
            win32service.CloseServiceHandle(hService)
        if hSCM:
            win32service.CloseServiceHandle(hSCM)


def is_installed(service_name: str) -> bool:
    """
    Check if a Windows service is installed.

    Args:
        service_name: Name of the service to check

    Returns:
        True if service is installed, False otherwise
    """
    if sys.platform != "win32":
        return False

    hSCM = None
    hService = None

    try:
        hSCM = win32service.OpenSCManager(
            None,
            None,
            win32service.SC_MANAGER_CONNECT
        )

        hService = win32service.OpenService(
            hSCM,
            service_name,
            win32service.SERVICE_QUERY_STATUS
        )

        return True

    except pywintypes.error as e:
        if e.winerror == 1060:  # ERROR_SERVICE_DOES_NOT_EXIST
            return False
        # Other errors still indicate service existence issues
        return False
    except Exception:
        return False
    finally:
        if hService:
            win32service.CloseServiceHandle(hService)
        if hSCM:
            win32service.CloseServiceHandle(hSCM)
