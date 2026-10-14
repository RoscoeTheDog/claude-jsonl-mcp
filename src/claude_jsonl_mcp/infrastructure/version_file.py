# [TEMPLATE:FILE id=01KR6N6EJ61CPQW4BX1N2SVQG9]
"""
VERSION file operations.

This module provides functions to read/write the VERSION file in the programs
directory and to compare version strings for upgrade detection.

The VERSION file contains the installed package version as a single line with
a semantic version string (e.g., "1.0.0"). This allows the installer and CLI
to detect whether the running code is newer than what was installed.
"""

import re
from pathlib import Path
from typing import Optional

from .paths import get_version_file_path

# Semantic version pattern (major.minor.patch with optional pre-release/build)
# Examples: "1.0.0", "1.2.3-alpha", "2.0.0+build.123"
SEMVER_PATTERN = re.compile(
    r"^(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<prerelease>(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)"
    r"(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
    r"(?:\+(?P<buildmetadata>[0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$"
)


def _validate_version(version: str) -> bool:
    """
    Validate that a version string follows semantic versioning.

    Args:
        version: Version string to validate.

    Returns:
        True if the version string is valid semver, False otherwise.

    Example:
        >>> _validate_version("1.0.0")
        True
        >>> _validate_version("invalid")
        False
    """
    return bool(SEMVER_PATTERN.match(version.strip()))


def _parse_version_tuple(version: str) -> tuple[int, int, int]:
    """
    Parse a version string into a comparable tuple of integers.

    Only compares major.minor.patch components, ignoring pre-release and
    build metadata for simplicity.

    Args:
        version: Semantic version string (e.g., "1.2.3").

    Returns:
        Tuple of (major, minor, patch) as integers.

    Raises:
        ValueError: If version string is not valid semver.

    Example:
        >>> _parse_version_tuple("1.2.3")
        (1, 2, 3)
        >>> _parse_version_tuple("2.0.0-alpha")
        (2, 0, 0)
    """
    match = SEMVER_PATTERN.match(version.strip())
    if not match:
        raise ValueError(f"Invalid semantic version: {version}")

    return (
        int(match.group("major")),
        int(match.group("minor")),
        int(match.group("patch")),
    )


def write_version_file(version: str, version_file_path: Optional[Path] = None) -> None:
    """
    Write the version string to the VERSION file.

    Creates the parent directory if it doesn't exist. Validates the version
    string format before writing.

    Args:
        version: Semantic version string to write (e.g., "1.0.0").
        version_file_path: Optional custom path to VERSION file.
                          Defaults to get_version_file_path().

    Raises:
        ValueError: If version string is not valid semver.
        OSError: If file write fails due to permissions or filesystem errors.

    Example:
        >>> write_version_file("1.0.0")
        >>> # Creates VERSION file with content "1.0.0\n"
    """
    if not _validate_version(version):
        raise ValueError(f"Invalid semantic version format: {version}")

    if version_file_path is None:
        version_file_path = get_version_file_path()

    # Ensure parent directory exists
    version_file_path.parent.mkdir(parents=True, exist_ok=True)

    # Write version with trailing newline
    version_file_path.write_text(f"{version.strip()}\n", encoding="utf-8")


def read_version_file(version_file_path: Optional[Path] = None) -> Optional[str]:
    """
    Read the version string from the VERSION file.

    Returns None if the file doesn't exist or is empty. Validates the version
    string format after reading.

    Args:
        version_file_path: Optional custom path to VERSION file.
                          Defaults to get_version_file_path().

    Returns:
        Version string (e.g., "1.0.0") or None if file doesn't exist.

    Raises:
        ValueError: If file exists but contains invalid semver.
        OSError: If file read fails (permissions, etc.).

    Example:
        >>> version = read_version_file()
        >>> if version:
        ...     print(f"Installed version: {version}")
    """
    if version_file_path is None:
        version_file_path = get_version_file_path()

    if not version_file_path.exists():
        return None

    content = version_file_path.read_text(encoding="utf-8").strip()

    if not content:
        return None

    if not _validate_version(content):
        raise ValueError(f"VERSION file contains invalid semver: {content}")

    return content


def is_upgrade_available(installed_version: str, current_version: str) -> bool:
    """
    Check if an upgrade is available by comparing version strings.

    Compares major.minor.patch components as integer tuples. Returns True
    if current_version is greater than installed_version.

    Args:
        installed_version: The version from the VERSION file (e.g., "1.0.0").
        current_version: The running package version (e.g., "1.1.0").

    Returns:
        True if current_version > installed_version (upgrade available).
        False if current_version <= installed_version (no upgrade).

    Raises:
        ValueError: If either version string is not valid semver.

    Example:
        >>> is_upgrade_available("1.0.0", "1.1.0")
        True
        >>> is_upgrade_available("1.1.0", "1.0.0")
        False
        >>> is_upgrade_available("1.0.0", "1.0.0")
        False
    """
    installed = _parse_version_tuple(installed_version)
    current = _parse_version_tuple(current_version)

    return current > installed


def get_installed_version() -> Optional[str]:
    """
    Get the installed version from the VERSION file.

    Convenience wrapper that combines read_version_file() with
    get_version_file_path(). Returns None if VERSION file doesn't exist.

    Returns:
        Installed version string or None if not installed.

    Example:
        >>> installed = get_installed_version()
        >>> if installed:
        ...     print(f"Installed: {installed}")
        ... else:
        ...     print("Not installed")
    """
    return read_version_file()
