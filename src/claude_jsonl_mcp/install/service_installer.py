# [TEMPLATE:FILE id=01KR6N6EK2K0KPQZZTZ36960Y2]
"""Windows service installation helpers.

This module provides utility functions for Windows service management
that complement the main windows_service.py.

Usage:
    from service_installer import (
        is_admin,
        require_admin,
        elevate_and_run,
    )
"""

import sys
import ctypes
from typing import Optional, List


def is_admin() -> bool:
    """Check if running with admin privileges.

    Returns:
        True if current process has admin privileges

    Example:
        >>> if not is_admin():
        ...     print("Need admin rights")
    """
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False


def require_admin() -> None:
    """Re-launch with admin privileges if needed.

    If not running as admin, this function will:
    1. Re-launch the current script with UAC elevation
    2. Exit the current process

    The elevated process will have admin privileges.

    Example:
        >>> require_admin()  # Will prompt UAC if needed
    """
    if not is_admin():
        ctypes.windll.shell32.ShellExecuteW(
            None,
            "runas",
            sys.executable,
            " ".join(sys.argv),
            None,
            1  # SW_SHOWNORMAL
        )
        sys.exit(0)


def elevate_and_run(command: List[str], wait: bool = True) -> int:
    """Run a command with elevated privileges.

    Args:
        command: Command and arguments to run
        wait: Whether to wait for completion

    Returns:
        Return code (always 0 if wait=False)

    Example:
        >>> elevate_and_run(["sc", "create", "MyService", "..."])
    """
    import subprocess

    if is_admin():
        # Already admin, run directly
        result = subprocess.run(command, capture_output=True)
        return result.returncode
    else:
        # Need elevation
        ret = ctypes.windll.shell32.ShellExecuteW(
            None,
            "runas",
            command[0],
            " ".join(command[1:]),
            None,
            0 if not wait else 1
        )
        # ShellExecuteW returns >32 on success
        return 0 if ret > 32 else 1


def get_service_executable_path() -> str:
    """Get the path to the Python executable for service installation.

    Returns:
        Path to pythonw.exe (windowless Python) if available,
        otherwise python.exe

    Example:
        >>> path = get_service_executable_path()
        >>> print(path)
        'C:\\Users\\...\\python.exe'
    """
    import os

    python_dir = os.path.dirname(sys.executable)
    pythonw = os.path.join(python_dir, "pythonw.exe")

    if os.path.exists(pythonw):
        return pythonw
    return sys.executable


def create_service_command(
    service_name: str,
    display_name: str,
    script_path: str,
    start_type: str = "auto",
    description: Optional[str] = None,
) -> List[str]:
    """Build sc.exe command for service creation.

    This is an alternative to pywin32's InstallService for cases
    where you want to use sc.exe directly.

    Args:
        service_name: Internal service name
        display_name: Name shown in Services MMC
        script_path: Path to the service script
        start_type: "auto", "demand", or "disabled"
        description: Optional service description

    Returns:
        List of command arguments for subprocess

    Example:
        >>> cmd = create_service_command(
        ...     "my-daemon",
        ...     "My Daemon Service",
        ...     "C:/path/to/service.py"
        ... )
        >>> subprocess.run(cmd)
    """
    python_exe = get_service_executable_path()

    # sc.exe create requires specific format
    binpath = f'"{python_exe}" "{script_path}"'

    cmd = [
        "sc.exe",
        "create",
        service_name,
        f"binPath={binpath}",
        f"DisplayName={display_name}",
        f"start={start_type}",
    ]

    return cmd


def set_service_description(service_name: str, description: str) -> bool:
    """Set service description using sc.exe.

    Args:
        service_name: Service name
        description: Description text

    Returns:
        True if successful
    """
    import subprocess

    result = subprocess.run(
        ["sc.exe", "description", service_name, description],
        capture_output=True
    )
    return result.returncode == 0


def delete_service(service_name: str) -> bool:
    """Delete a service using sc.exe.

    Args:
        service_name: Service name to delete

    Returns:
        True if successful
    """
    import subprocess

    # Stop first (ignore errors if not running)
    subprocess.run(
        ["sc.exe", "stop", service_name],
        capture_output=True
    )

    # Delete
    result = subprocess.run(
        ["sc.exe", "delete", service_name],
        capture_output=True
    )
    return result.returncode == 0


# =============================================================================
# CLI for testing
# =============================================================================

if __name__ == "__main__":
    import json

    result = {
        "is_admin": is_admin(),
        "python_exe": sys.executable,
        "service_exe": get_service_executable_path(),
    }
    print(json.dumps(result, indent=2))
