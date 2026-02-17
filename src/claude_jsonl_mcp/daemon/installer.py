"""Platform-agnostic daemon installer interface.

This module provides a unified interface for installing, uninstalling, and managing
the claude-jsonl-mcp daemon across different operating systems. It uses a factory
pattern to select the appropriate platform-specific installer.

Architecture:
    - InstallerBase: Abstract base class defining the installer interface
    - WindowsServiceInstaller: Windows implementation using Windows Services
    - LaunchdInstaller: macOS implementation skeleton (future)
    - SystemdInstaller: Linux implementation skeleton (future)
    - get_installer(): Factory function to get platform-specific installer

Platform Support:
    - Windows (win32): Full implementation using Windows Services
    - macOS (darwin): Skeleton implementation for future development
    - Linux/Unix: Skeleton implementation for future development

Example:
    >>> from claude_jsonl_mcp.daemon.installer import get_installer
    >>> installer = get_installer()
    >>> installer.install()
    >>> installer.start()
    >>> print(installer.get_state())
    'RUNNING'
"""

import subprocess
import sys
from abc import ABC, abstractmethod


class InstallerBase(ABC):
    """Abstract base class for platform-specific daemon installers.

    All platform-specific installers must inherit from this class and implement
    all abstract methods. This ensures a consistent interface across platforms.
    """

    @abstractmethod
    def is_admin(self) -> bool:
        """Check if the current process has administrator/root privileges.

        Returns:
            bool: True if running with admin/root privileges
        """
        pass

    @abstractmethod
    def install(self, force: bool = False) -> None:
        """Install the daemon service on the system.

        This registers the daemon with the system's service manager so it can be
        controlled and optionally configured to start at boot.

        Args:
            force: If True, reinstall even if already installed

        Raises:
            OSError: If installation fails
        """
        pass

    @abstractmethod
    def uninstall(self) -> None:
        """Uninstall the daemon service from the system.

        This removes the daemon from the system's service manager.

        Raises:
            OSError: If uninstallation fails
        """
        pass

    @abstractmethod
    def start(self) -> None:
        """Start the daemon service.

        Raises:
            OSError: If start fails
        """
        pass

    @abstractmethod
    def stop(self) -> None:
        """Stop the daemon service.

        Raises:
            OSError: If stop fails
        """
        pass

    @abstractmethod
    def get_state(self) -> str:
        """Get the current state of the daemon service.

        Returns:
            str: State string such as 'RUNNING', 'STOPPED', or 'UNKNOWN'
        """
        pass

    @abstractmethod
    def list_all_services(self) -> list[dict]:
        """List all installed claude-jsonl-mcp daemon instances.

        Returns:
            list[dict]: List of service status objects with keys:
                - service_name (str): The service identifier
                - state (str): Current state ('RUNNING', 'STOPPED', 'UNKNOWN')
                - pid (int | None): Process ID if available
        """
        pass


class WindowsServiceInstaller(InstallerBase):
    """Windows Service implementation of the daemon installer.

    This installer integrates with the existing windows_service.py module
    to provide a unified interface for Windows service management.

    Implementation Details:
        - Uses subprocess to call 'sc' commands for start/stop/status/list
        - Delegates install/uninstall to windows_service.py functions
        - Single system-wide service name: claude-jsonl-mcp-daemon

    Security:
        All operations require administrator elevation (UAC prompt)
    """

    def _service_name(self) -> str:
        """Get the system-wide Windows service name.

        Returns:
            str: Service name 'claude-jsonl-mcp-daemon'
        """
        return 'claude-jsonl-mcp-daemon'

    def is_admin(self) -> bool:
        """Check if the current process has administrator privileges on Windows.

        Returns:
            bool: True if running with administrator privileges
        """
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False

    def install(self, force: bool = False) -> None:
        """Install the Windows service.

        Delegates to windows_service.install_service() for implementation.

        Args:
            force: If True, reinstall even if already installed

        Raises:
            OSError: If installation fails (typically ACCESS_DENIED if not admin)
            ImportError: If pywin32 is not installed or not on Windows
        """
        from .windows_service import install_service
        install_service(force=force)

    def uninstall(self) -> None:
        """Uninstall the Windows service.

        Delegates to windows_service.uninstall_service() for implementation.

        Raises:
            OSError: If uninstallation fails (typically ACCESS_DENIED if not admin)
            ImportError: If pywin32 is not installed or not on Windows
        """
        from .windows_service import uninstall_service
        uninstall_service()

    def start(self) -> None:
        """Start the Windows service using 'sc start' command.

        Raises:
            OSError: If start fails
            subprocess.CalledProcessError: If sc command fails
        """
        service_name = self._service_name()
        subprocess.run(
            ['sc', 'start', service_name],
            capture_output=True,
            text=True,
            check=True
        )

    def stop(self) -> None:
        """Stop the Windows service using 'sc stop' command.

        Raises:
            OSError: If stop fails
            subprocess.CalledProcessError: If sc command fails
        """
        service_name = self._service_name()
        subprocess.run(
            ['sc', 'stop', service_name],
            capture_output=True,
            text=True,
            check=True
        )

    def get_state(self) -> str:
        """Get the current state of the Windows service.

        Queries the service using 'sc query' and parses the STATE line.

        Returns:
            str: 'RUNNING', 'STOPPED', or 'UNKNOWN'
        """
        service_name = self._service_name()
        try:
            result = subprocess.run(
                ['sc', 'query', service_name],
                capture_output=True,
                text=True,
                check=True
            )

            # Parse output for STATE line
            # Example: "        STATE              : 4  RUNNING"
            for line in result.stdout.splitlines():
                if 'STATE' in line:
                    if 'RUNNING' in line:
                        return 'RUNNING'
                    elif 'STOPPED' in line:
                        return 'STOPPED'

            return 'UNKNOWN'

        except subprocess.CalledProcessError:
            return 'UNKNOWN'

    def list_all_services(self) -> list[dict]:
        """List all claude-jsonl-mcp daemon services with state information.

        Queries all services using 'sc query type= service state= all' and
        filters for claude-jsonl-mcp entries. Parses state for each service.

        Returns:
            list[dict]: List of service status objects with service_name, state, pid
        """
        try:
            result = subprocess.run(
                ['sc', 'query', 'type=', 'service', 'state=', 'all'],
                capture_output=True,
                text=True,
                check=True
            )

            services = []
            current_name = None
            current_state = 'UNKNOWN'

            for line in result.stdout.splitlines():
                line = line.strip()
                if line.startswith('SERVICE_NAME') and 'claude-jsonl-mcp' in line:
                    parts = line.split(':', 1)
                    if len(parts) == 2:
                        current_name = parts[1].strip()
                        current_state = 'UNKNOWN'
                elif current_name and 'STATE' in line:
                    if 'RUNNING' in line:
                        current_state = 'RUNNING'
                    elif 'STOPPED' in line:
                        current_state = 'STOPPED'
                    services.append({
                        'service_name': current_name,
                        'state': current_state,
                        'pid': None
                    })
                    current_name = None

            return services

        except subprocess.CalledProcessError:
            return []


class LaunchdInstaller(InstallerBase):
    """macOS launchd implementation skeleton for future development.

    This installer will manage the daemon using macOS launchd by creating
    plist files in ~/Library/LaunchAgents and using launchctl commands.

    Platform:
        macOS (darwin)

    Status:
        Skeleton implementation - all methods raise NotImplementedError

    Future Implementation:
        - Create plist file in ~/Library/LaunchAgents/
        - Use launchctl load/unload for install/uninstall
        - Use launchctl start/stop for lifecycle management
        - Use launchctl list for status queries
    """

    def is_admin(self) -> bool:
        """Check if running as root on macOS.

        Returns:
            bool: True if running as root (euid == 0)
        """
        import os
        return os.geteuid() == 0

    def install(self, force: bool = False) -> None:
        """Install the daemon using launchd (not yet implemented).

        Raises:
            NotImplementedError: macOS support is not yet implemented
        """
        raise NotImplementedError("macOS launchd support is not yet implemented")

    def uninstall(self) -> None:
        """Uninstall the daemon from launchd (not yet implemented).

        Raises:
            NotImplementedError: macOS support is not yet implemented
        """
        raise NotImplementedError("macOS launchd support is not yet implemented")

    def start(self) -> None:
        """Start the daemon via launchctl (not yet implemented).

        Raises:
            NotImplementedError: macOS support is not yet implemented
        """
        raise NotImplementedError("macOS launchd support is not yet implemented")

    def stop(self) -> None:
        """Stop the daemon via launchctl (not yet implemented).

        Raises:
            NotImplementedError: macOS support is not yet implemented
        """
        raise NotImplementedError("macOS launchd support is not yet implemented")

    def get_state(self) -> str:
        """Get daemon state from launchctl (not yet implemented).

        Returns:
            str: Placeholder state indicating skeleton implementation
        """
        return "SKELETON_IMPLEMENTATION"

    def list_all_services(self) -> list[dict]:
        """List daemon instances from launchctl (not yet implemented).

        Returns:
            list[dict]: Empty list (skeleton implementation)
        """
        return []


class SystemdInstaller(InstallerBase):
    """Linux systemd implementation skeleton for future development.

    This installer will manage the daemon using systemd user services by creating
    unit files in ~/.config/systemd/user/ and using systemctl --user commands.

    Platform:
        Linux/Unix systems with systemd

    Status:
        Skeleton implementation - all methods raise NotImplementedError

    Future Implementation:
        - Create unit file in ~/.config/systemd/user/
        - Use systemctl --user enable/disable for install/uninstall
        - Use systemctl --user start/stop for lifecycle management
        - Use systemctl --user status for status queries
        - Use systemctl --user list-units for service discovery
    """

    def is_admin(self) -> bool:
        """Check if running as root on Linux.

        Returns:
            bool: True if running as root (euid == 0)
        """
        import os
        return os.geteuid() == 0

    def install(self, force: bool = False) -> None:
        """Install the daemon using systemd (not yet implemented).

        Raises:
            NotImplementedError: Linux systemd support is not yet implemented
        """
        raise NotImplementedError("Linux systemd support is not yet implemented")

    def uninstall(self) -> None:
        """Uninstall the daemon from systemd (not yet implemented).

        Raises:
            NotImplementedError: Linux systemd support is not yet implemented
        """
        raise NotImplementedError("Linux systemd support is not yet implemented")

    def start(self) -> None:
        """Start the daemon via systemctl (not yet implemented).

        Raises:
            NotImplementedError: Linux systemd support is not yet implemented
        """
        raise NotImplementedError("Linux systemd support is not yet implemented")

    def stop(self) -> None:
        """Stop the daemon via systemctl (not yet implemented).

        Raises:
            NotImplementedError: Linux systemd support is not yet implemented
        """
        raise NotImplementedError("Linux systemd support is not yet implemented")

    def get_state(self) -> str:
        """Get daemon state from systemctl (not yet implemented).

        Returns:
            str: Placeholder state indicating skeleton implementation
        """
        return "SKELETON_IMPLEMENTATION"

    def list_all_services(self) -> list[dict]:
        """List daemon instances from systemctl (not yet implemented).

        Returns:
            list[dict]: Empty list (skeleton implementation)
        """
        return []


def get_installer() -> InstallerBase:
    """Factory function to get the appropriate platform-specific installer.

    Platform Detection:
        - sys.platform == 'win32' -> WindowsServiceInstaller
        - sys.platform == 'darwin' -> LaunchdInstaller
        - All other platforms -> SystemdInstaller (assumes Linux/Unix)

    Returns:
        InstallerBase: Platform-specific installer instance

    Example:
        >>> installer = get_installer()
        >>> print(type(installer).__name__)
        'WindowsServiceInstaller'  # On Windows
    """
    if sys.platform == 'win32':
        return WindowsServiceInstaller()
    elif sys.platform == 'darwin':
        return LaunchdInstaller()
    else:
        # Assume Linux/Unix with systemd
        return SystemdInstaller()
