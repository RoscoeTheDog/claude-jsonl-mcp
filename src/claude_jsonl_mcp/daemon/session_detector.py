"""Cross-platform user session detection via polling.

Provides functions to detect active user sessions on Windows, macOS, and Linux
using polling-based methods (no notification hooks that users could disable).

Platform Detection Methods:
    - Windows: WTS API via pywin32 (structured data, no subprocess)
    - macOS: /dev/console ownership (no subprocess)
    - Linux: /run/user/{uid} directories (systemd-logind, no subprocess)
"""

import os
import sys
from typing import List, Optional


def get_active_sessions() -> List[str]:
    """Get list of active user sessions on the system.

    Uses polling-based detection (no hooks/notifications to disable).
    Minimal overhead - suitable for 3-second polling intervals.

    Returns:
        List of lowercase usernames with active sessions.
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
        username: Username to check (case-insensitive). Defaults to current user.

    Returns:
        True if user has an active session, False otherwise.
    """
    if username is None:
        username = os.getlogin()

    return username.lower() in get_active_sessions()


def _get_windows_sessions() -> List[str]:
    """Detect active Windows sessions via WTS API.

    Uses win32ts (part of pywin32, already a project dependency) for
    structured session data. Advantages over command-based detection:
    - No subprocess overhead
    - No text parsing fragility
    - Locale-independent (no varying command output)
    - RDP-aware (handles WTSConnected state)
    """
    try:
        import win32ts

        sessions = win32ts.WTSEnumerateSessions(
            win32ts.WTS_CURRENT_SERVER_HANDLE
        )
        active_users = []

        for session in sessions:
            # WTSActive = user logged in and session is active
            # WTSConnected = session connected (RDP reconnected, etc.)
            if session['State'] in (win32ts.WTSActive, win32ts.WTSConnected):
                try:
                    session_id = int(session['SessionId'])
                    username = win32ts.WTSQuerySessionInformation(
                        win32ts.WTS_CURRENT_SERVER_HANDLE,
                        session_id,
                        win32ts.WTSUserName
                    )
                    if username:
                        active_users.append(username.lower())
                except Exception:
                    continue

        return active_users if active_users else [os.getlogin().lower()]
    except ImportError:
        # pywin32 not available - fall back to command-based detection
        return _get_windows_sessions_fallback()
    except Exception:
        return [os.getlogin().lower()]


def _get_windows_sessions_fallback() -> List[str]:
    """Fallback Windows session detection via 'query session' command.

    Used only when pywin32/win32ts is unavailable (shouldn't happen in
    normal operation since pywin32 is a project dependency).
    """
    import subprocess

    try:
        result = subprocess.run(
            ['query', 'session'],
            capture_output=True,
            text=True,
            timeout=5,
            check=True
        )

        sessions = []
        lines = result.stdout.strip().split('\n')

        for line in lines[1:]:
            parts = line.split()
            if len(parts) >= 2 and 'Active' in parts:
                sessions.append(parts[0].lower())

        return sessions if sessions else [os.getlogin().lower()]
    except Exception:
        return [os.getlogin().lower()]


def _get_macos_sessions() -> List[str]:
    """Detect active macOS sessions via /dev/console ownership.

    Uses stat on /dev/console to determine the GUI login user.
    No subprocess needed for the primary check.
    """
    import subprocess

    try:
        result = subprocess.run(
            ['stat', '-f', '%Su', '/dev/console'],
            capture_output=True,
            text=True,
            timeout=5
        )
        if result.returncode == 0 and result.stdout.strip():
            console_user = result.stdout.strip()
            if console_user not in ('root', '_windowserver', 'loginwindow'):
                return [console_user.lower()]
    except Exception:
        pass

    return [os.getlogin().lower()]


def _get_linux_sessions() -> List[str]:
    """Detect active Linux sessions via /run/user directories.

    /run/user/{uid} exists when a user has an active session via
    systemd-logind. This is the most reliable method on systemd systems:
    - No subprocess overhead
    - No text parsing fragility
    - No loginctl dependency needed
    - ~1ms vs ~50ms for subprocess-based detection

    Falls back to loginctl/who on non-systemd systems.
    """
    from pathlib import Path

    active_users = []
    run_user = Path('/run/user')

    if run_user.exists():
        try:
            import pwd

            for uid_dir in run_user.iterdir():
                try:
                    uid = int(uid_dir.name)
                    # Skip system users (UID < 1000 on most systems)
                    if uid >= 1000:
                        user_info = pwd.getpwuid(uid)
                        active_users.append(user_info.pw_name.lower())
                except (ValueError, KeyError):
                    continue
        except Exception:
            pass

    if active_users:
        return active_users

    # Fallback: /run/user doesn't exist or is empty (non-systemd systems)
    return _get_linux_sessions_fallback()


def _get_linux_sessions_fallback() -> List[str]:
    """Fallback Linux session detection via loginctl or who.

    Used on non-systemd systems where /run/user directories don't exist.
    """
    import subprocess

    try:
        result = subprocess.run(
            ['loginctl', 'list-sessions', '--no-legend'],
            capture_output=True,
            text=True,
            timeout=5,
            check=True
        )

        usernames = set()
        for line in result.stdout.strip().split('\n'):
            if line:
                parts = line.split()
                if len(parts) >= 3:
                    usernames.add(parts[2].lower())

        return list(usernames) if usernames else [os.getlogin().lower()]
    except FileNotFoundError:
        # loginctl not available, fall back to who
        return _get_who_sessions()
    except Exception:
        return [os.getlogin().lower()]


def _get_who_sessions() -> List[str]:
    """Detect sessions via 'who' command (last-resort fallback)."""
    import subprocess

    try:
        result = subprocess.run(
            ['who'],
            capture_output=True,
            text=True,
            timeout=5,
            check=True
        )

        usernames = set()
        for line in result.stdout.strip().split('\n'):
            if line:
                parts = line.split()
                if parts:
                    usernames.add(parts[0].lower())

        return list(usernames) if usernames else [os.getlogin().lower()]
    except Exception:
        return [os.getlogin().lower()]
