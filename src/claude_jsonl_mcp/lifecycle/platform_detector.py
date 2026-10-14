# [TEMPLATE:FILE id=01KR6N6ENRAWBKMF4PGVTZ1KZS]
"""
Platform detection utilities for service installation.

Detects OS platform, systemd availability, and privilege levels.
"""

import os
import platform
import subprocess
from enum import Enum
from typing import Literal

from loguru import logger


class ServicePlatform(str, Enum):
    """Supported service platforms."""

    WINDOWS = "windows"
    LINUX = "linux"
    MACOS = "macos"


PlatformType = Literal["windows", "linux", "macos"]


def detect_platform() -> ServicePlatform:
    """
    Detect the current operating system platform.

    Returns:
        ServicePlatform enum value

    Raises:
        ValueError: If platform is not supported
    """
    system = platform.system().lower()

    if system == "windows" or os.name == "nt":
        return ServicePlatform.WINDOWS
    elif system == "darwin":
        return ServicePlatform.MACOS
    elif system == "linux":
        return ServicePlatform.LINUX
    else:
        raise ValueError(
            f"Unsupported platform: {system}. "
            f"Supported platforms are Windows, Linux, and macOS only."
        )


def has_systemd() -> bool:
    """
    Check if systemd is available on the current Linux system.

    Returns:
        True if systemd is available, False otherwise
    """
    try:
        result = subprocess.run(
            ["systemctl", "--version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired, Exception) as e:
        logger.debug(f"systemd not available: {e}")
        return False


def check_privileges() -> bool:
    """
    Check if running with administrator/sudo privileges.

    Returns:
        True if running with elevated privileges, False otherwise
    """
    platform_type = detect_platform()

    if platform_type == ServicePlatform.WINDOWS:
        # Check if running as administrator on Windows
        try:
            import ctypes

            return ctypes.windll.shell32.IsUserAnAdmin() != 0
        except Exception as e:
            logger.warning(f"Failed to check Windows admin privileges: {e}")
            return False
    else:
        # Check if running as root or with sudo on Unix
        try:
            return os.geteuid() == 0
        except AttributeError:
            # os.geteuid() not available (shouldn't happen on Unix)
            logger.warning("os.geteuid() not available on Unix platform")
            return False


def get_platform_name() -> str:
    """
    Get human-readable platform name.

    Returns:
        Platform name string (e.g., "Windows", "Linux", "macOS")
    """
    platform_type = detect_platform()
    return {
        ServicePlatform.WINDOWS: "Windows",
        ServicePlatform.LINUX: "Linux",
        ServicePlatform.MACOS: "macOS",
    }[platform_type]


def requires_sudo() -> bool:
    """
    Check if the current platform requires sudo for service installation.

    Returns:
        True if sudo is required, False otherwise
    """
    platform_type = detect_platform()
    return platform_type in (ServicePlatform.LINUX, ServicePlatform.MACOS)
