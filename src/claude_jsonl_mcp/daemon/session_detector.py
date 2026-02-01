"""Cross-platform session detection module.

Provides functions to detect active user sessions on Windows, macOS, and Linux.
"""

import os
import subprocess
import sys
from typing import List, Optional


def get_active_sessions() -> List[str]:
    """Get list of active user sessions on the system.

    Returns:
        List of usernames with active sessions. Returns list with current
        user if detection fails.
    """
    if sys.platform == 'win32':
        return _get_windows_sessions()
    elif sys.platform == 'darwin':
        return _get_macos_sessions()
    else:
        return _get_linux_sessions()


def is_user_session_active(username: Optional[str] = None) -> bool:
    """Check if a user session is active.

    Args:
        username: Username to check. Defaults to current user if None.

    Returns:
        True if user has an active session, False otherwise.
    """
    if username is None:
        username = os.getlogin()

    active_sessions = get_active_sessions()
    return username in active_sessions


def _get_windows_sessions() -> List[str]:
    """Get active sessions on Windows via 'query session' command.

    Returns:
        List of session names marked as Active.
    """
    try:
        result = subprocess.run(
            ['query', 'session'],
            capture_output=True,
            text=True,
            check=True
        )

        sessions = []
        lines = result.stdout.strip().split('\n')

        # Skip header line
        for line in lines[1:]:
            parts = line.split()
            if len(parts) >= 2:
                # Check if 'Active' appears in the line
                if 'Active' in parts:
                    # Session name is the first field
                    sessions.append(parts[0])

        return sessions if sessions else [os.getlogin()]
    except Exception:
        return [os.getlogin()]


def _get_macos_sessions() -> List[str]:
    """Get active sessions on macOS via 'who' command.

    Returns:
        List of unique usernames from who output.
    """
    try:
        result = subprocess.run(
            ['who'],
            capture_output=True,
            text=True,
            check=True
        )

        usernames = set()
        for line in result.stdout.strip().split('\n'):
            if line:
                # First field is username
                parts = line.split()
                if parts:
                    usernames.add(parts[0])

        return list(usernames) if usernames else [os.getlogin()]
    except Exception:
        return [os.getlogin()]


def _get_linux_sessions() -> List[str]:
    """Get active sessions on Linux via 'loginctl' or 'who' command.

    Returns:
        List of unique usernames from loginctl or who output.
    """
    try:
        result = subprocess.run(
            ['loginctl', 'list-sessions', '--no-legend'],
            capture_output=True,
            text=True,
            check=True
        )

        usernames = set()
        for line in result.stdout.strip().split('\n'):
            if line:
                # Third column is username
                parts = line.split()
                if len(parts) >= 3:
                    usernames.add(parts[2])

        return list(usernames) if usernames else [os.getlogin()]
    except FileNotFoundError:
        # loginctl not available, fall back to who
        return _get_macos_sessions()
    except Exception:
        return [os.getlogin()]
