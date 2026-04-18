"""Cross-platform path helpers for claude-jsonl-mcp.

This module provides platform-aware functions for locating configuration,
data, logs, and installation directories according to OS conventions.
"""

import os
import stat
import sys
from pathlib import Path
from typing import Optional

__all__ = [
    'APP_NAME',
    'SECURE_DIR_MODE',
    'DEFAULT_DIR_MODE',
    'get_install_dir',
    'get_config_dir',
    'get_logs_dir',
    'get_data_dir',
    'get_shared_dir',
    'get_shared_python_dir',
    'get_shared_uv_dir',
    'get_user_dir',
    'get_venv_dir',
    'get_config_file_path',
    'get_version_file_path',
    'get_user_config_file_path',
    'get_user_logs_dir',
    'get_claude_projects_dir',
    'ensure_config_dir',
    'ensure_logs_dir',
    'ensure_data_dir',
    'ensure_user_dir',
    'ensure_venv_dir',
    'ensure_all_user_dirs',
]

APP_NAME = 'claude-jsonl-mcp'

# Permission modes for ensure_*_dir() helpers.
# SECURE_DIR_MODE (0o700) — owner-only access for paths that may contain
# secrets (config, user dir).
# DEFAULT_DIR_MODE (0o755) — world-readable for paths that don't (logs,
# data, venv).
SECURE_DIR_MODE = stat.S_IRWXU
DEFAULT_DIR_MODE = (
    stat.S_IRWXU
    | stat.S_IRGRP | stat.S_IXGRP
    | stat.S_IROTH | stat.S_IXOTH
)


def _get_platform() -> str:
    """Detect the current platform.

    Returns:
        'windows', 'darwin', or 'linux'
    """
    if sys.platform == 'win32':
        return 'windows'
    elif sys.platform == 'darwin':
        return 'darwin'
    else:
        return 'linux'


def _get_xdg_path(xdg_var: str, default_subpath: str) -> Path:
    """Get XDG-compliant path with environment variable support.

    Args:
        xdg_var: XDG environment variable name (e.g., 'XDG_CONFIG_HOME')
        default_subpath: Default path relative to home (e.g., '.config')

    Returns:
        Path with APP_NAME appended
    """
    xdg_base = os.environ.get(xdg_var)
    if xdg_base:
        return Path(xdg_base) / APP_NAME
    return Path.home() / default_subpath / APP_NAME


def get_install_dir() -> Path:
    """Get platform-appropriate installation directory.

    Returns:
        Path to installation directory (not created automatically)
        - Windows: %LOCALAPPDATA%\\Programs\\claude-jsonl-mcp
        - macOS: /Applications or ~/Applications
        - Linux: /usr/local or ~/.local
    """
    platform = _get_platform()

    if platform == 'windows':
        localappdata = os.environ.get('LOCALAPPDATA')
        if localappdata:
            return Path(localappdata) / 'Programs' / APP_NAME
        return Path.home() / 'AppData' / 'Local' / 'Programs' / APP_NAME

    elif platform == 'darwin':
        # Prefer user Applications for user-installed apps
        return Path.home() / 'Applications' / APP_NAME

    else:  # linux
        # User-local installation
        return Path.home() / '.local' / 'bin' / APP_NAME


def get_config_dir() -> Path:
    """Get platform-appropriate configuration directory.

    Returns:
        Path to configuration directory (not created automatically)
        - Windows: %LOCALAPPDATA%\\claude-jsonl-mcp\\config
        - macOS: ~/Library/Preferences/claude-jsonl-mcp
        - Linux: XDG_CONFIG_HOME/claude-jsonl-mcp or ~/.config/claude-jsonl-mcp
    """
    platform = _get_platform()

    if platform == 'windows':
        localappdata = os.environ.get('LOCALAPPDATA')
        if localappdata:
            return Path(localappdata) / APP_NAME / 'config'
        return Path.home() / 'AppData' / 'Local' / APP_NAME / 'config'

    elif platform == 'darwin':
        return Path.home() / 'Library' / 'Preferences' / APP_NAME

    else:  # linux
        return _get_xdg_path('XDG_CONFIG_HOME', '.config')


def _is_windows_service_context() -> bool:
    """Detect if running as a Windows service (LocalSystem account).

    Returns:
        True if LOCALAPPDATA points to the system profile directory,
        indicating the process is running as LocalSystem.
    """
    localappdata = os.environ.get('LOCALAPPDATA', '')
    return 'systemprofile' in localappdata.lower()


def get_logs_dir() -> Path:
    """Get platform-appropriate logs directory.

    Returns:
        Path to logs directory (not created automatically)
        - Windows: %LOCALAPPDATA%\\claude-jsonl-mcp\\logs or %PROGRAMDATA%\\claude-jsonl-mcp\\logs
        - macOS: ~/Library/Logs/claude-jsonl-mcp
        - Linux: XDG_STATE_HOME/claude-jsonl-mcp/logs or ~/.local/state/claude-jsonl-mcp/logs

    Note:
        On Windows, falls back to ProgramData when running as a Windows service
        under LocalSystem account (detected by LOCALAPPDATA pointing to the
        system profile directory).
    """
    platform = _get_platform()

    if platform == 'windows':
        # When running as LocalSystem (Windows service), LOCALAPPDATA is set
        # but points to the system profile which is inaccessible to regular
        # users. Use ProgramData instead for shared visibility.
        if not _is_windows_service_context():
            localappdata = os.environ.get('LOCALAPPDATA')
            if localappdata:
                return Path(localappdata) / APP_NAME / 'logs'
        # Fallback for Windows services running as LocalSystem
        programdata = os.environ.get('PROGRAMDATA', 'C:\\ProgramData')
        return Path(programdata) / APP_NAME / 'logs'

    elif platform == 'darwin':
        return Path.home() / 'Library' / 'Logs' / APP_NAME

    else:  # linux
        return _get_xdg_path('XDG_STATE_HOME', '.local/state') / 'logs'


def get_data_dir() -> Path:
    """Get platform-appropriate data directory.

    Returns:
        Path to data directory (not created automatically)
        - Windows: %LOCALAPPDATA%\\claude-jsonl-mcp\\data
        - macOS: ~/Library/Application Support/claude-jsonl-mcp
        - Linux: XDG_DATA_HOME/claude-jsonl-mcp or ~/.local/share/claude-jsonl-mcp
    """
    platform = _get_platform()

    if platform == 'windows':
        localappdata = os.environ.get('LOCALAPPDATA')
        if localappdata:
            return Path(localappdata) / APP_NAME / 'data'
        return Path.home() / 'AppData' / 'Local' / APP_NAME / 'data'

    elif platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / APP_NAME

    else:  # linux
        return _get_xdg_path('XDG_DATA_HOME', '.local/share')


def get_shared_dir() -> Path:
    """Get platform-appropriate system-wide shared directory.

    Returns:
        Path to shared directory (not created automatically)
        - Windows: C:\\ProgramData\\claude-jsonl-mcp\\
        - macOS: /Library/Application Support/claude-jsonl-mcp/
        - Linux: /opt/claude-jsonl-mcp/
    """
    platform = _get_platform()

    if platform == 'windows':
        programdata = os.environ.get('PROGRAMDATA')
        if programdata:
            return Path(programdata) / APP_NAME
        return Path('C:/ProgramData') / APP_NAME

    elif platform == 'darwin':
        return Path('/Library/Application Support') / APP_NAME

    else:  # linux
        return Path('/opt') / APP_NAME


def get_shared_python_dir() -> Path:
    """Get platform-appropriate system-wide Python directory.

    Returns:
        Path to shared Python directory (not created automatically)
        Location for embedded Python installation.
    """
    return get_shared_dir() / 'python'


def get_shared_uv_dir() -> Path:
    """Get platform-appropriate uv directory.

    Returns:
        Path to uv directory (not created automatically)
        - Windows system: shared_dir/uv
        - Windows user: user_dir/uv
        - macOS/Linux: ~/.local/share/claude-jsonl-mcp/uv/
    """
    platform = _get_platform()

    if platform == 'windows':
        # For Windows, try system-wide first, fall back to user
        programdata = os.environ.get('PROGRAMDATA')
        if programdata:
            return get_shared_dir() / 'uv'
        return get_user_dir() / 'uv'

    else:  # darwin or linux
        # For Unix-like systems, use user-local data directory
        if platform == 'darwin':
            return Path.home() / 'Library' / 'Application Support' / APP_NAME / 'uv'
        else:  # linux
            return _get_xdg_path('XDG_DATA_HOME', '.local/share') / 'uv'


def get_user_dir() -> Path:
    """Get platform-appropriate per-user base directory.

    Returns:
        Path to per-user directory (not created automatically)
        - Windows: %LOCALAPPDATA%\\claude-jsonl-mcp\\
        - macOS: ~/Library/Application Support/claude-jsonl-mcp/
        - Linux: ~/.local/share/claude-jsonl-mcp/
    """
    platform = _get_platform()

    if platform == 'windows':
        localappdata = os.environ.get('LOCALAPPDATA')
        if localappdata:
            return Path(localappdata) / APP_NAME
        return Path.home() / 'AppData' / 'Local' / APP_NAME

    elif platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / APP_NAME

    else:  # linux
        return _get_xdg_path('XDG_DATA_HOME', '.local/share')


def get_venv_dir() -> Path:
    """Get platform-appropriate per-user virtual environment directory.

    Returns:
        Path to virtual environment directory (not created automatically)
        Per-user virtual environment location.
    """
    return get_user_dir() / 'venv'


def get_config_file_path() -> Path:
    """Get platform-appropriate configuration file path.

    Returns:
        Path to config.json file (not created automatically)
    """
    return get_config_dir() / 'config.json'


def get_version_file_path() -> Path:
    """Get platform-appropriate VERSION file path.

    The VERSION file holds the installed package version as a single-line
    semver string. Read/written at install time to support upgrade detection.

    Returns:
        Path to VERSION file (not created automatically).
    """
    return get_install_dir() / 'VERSION'


def _get_user_profile_path(username: str) -> Path:
    """Get user profile path via Windows registry (works from LocalSystem).

    Looks up the ProfileImagePath for the given username's SID in the
    Windows registry ProfileList.

    Args:
        username: Windows username to look up

    Returns:
        Path to the user's profile directory (e.g., C:\\Users\\Alice)

    Raises:
        OSError: If the user cannot be found in the registry
        ImportError: If not running on Windows
    """
    if sys.platform != 'win32':
        raise ImportError("_get_user_profile_path is only available on Windows")

    import winreg
    try:
        import win32security
    except ImportError as e:
        raise ImportError(
            "pywin32 is required for user profile lookup. "
            "Install with: pip install pywin32"
        ) from e

    sid_obj, _, _ = win32security.LookupAccountName(None, username)
    sid_str = win32security.ConvertSidToStringSid(sid_obj)

    key = winreg.OpenKey(
        winreg.HKEY_LOCAL_MACHINE,
        rf"SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\{sid_str}"
    )
    try:
        value, _ = winreg.QueryValueEx(key, "ProfileImagePath")
        return Path(os.path.expandvars(value))
    finally:
        winreg.CloseKey(key)


def get_user_config_file_path(username: str) -> Path:
    """Get config file path for a specific user (used by dispatcher).

    On Windows, resolves the user's profile directory via registry
    and constructs the LOCALAPPDATA-equivalent path.

    Args:
        username: Windows username whose config path to resolve

    Returns:
        Path to the user's config.json file
        e.g., C:\\Users\\{username}\\AppData\\Local\\claude-jsonl-mcp\\config\\config.json
    """
    profile_path = _get_user_profile_path(username)
    return profile_path / 'AppData' / 'Local' / APP_NAME / 'config' / 'config.json'


def get_user_logs_dir(username: str) -> Path:
    """Get per-user logs directory under ProgramData (for service context).

    Used by the multi-user dispatcher to create per-user log directories
    under the shared ProgramData location.

    Args:
        username: Windows username for the log subdirectory

    Returns:
        Path to per-user logs directory
        e.g., C:\\ProgramData\\claude-jsonl-mcp\\logs\\{username}
    """
    programdata = os.environ.get('PROGRAMDATA', 'C:\\ProgramData')
    return Path(programdata) / APP_NAME / 'logs' / username


_SYSTEM_ACCOUNTS = frozenset({
    '', 'SYSTEM', 'LOCAL SERVICE', 'NETWORK SERVICE',
    'DWM-1', 'DWM-2', 'DWM-3',
    'UMFD-0', 'UMFD-1', 'UMFD-2', 'UMFD-3',
})


def _get_active_session_username() -> Optional[str]:
    """Find the active WTS console session user.

    Used when the current process is running as a system account (e.g.,
    LocalSystem inside a Windows service) and needs to resolve a real
    interactive user's profile.

    Returns:
        Username of the first active console session user, or None if
        no active interactive user is found or pywin32 is unavailable.
    """
    if sys.platform != 'win32':
        return None

    try:
        import win32ts
    except ImportError:
        return None

    try:
        sessions = win32ts.WTSEnumerateSessions(win32ts.WTS_CURRENT_SERVER_HANDLE)
    except Exception:
        return None

    for session in sessions:
        try:
            sid = int(session['SessionId'])
            state = session.get('State', None)
        except (KeyError, TypeError, ValueError):
            continue

        # Only consider active sessions (WTSActive = 0)
        if state != 0:
            continue

        try:
            username = win32ts.WTSQuerySessionInformation(
                win32ts.WTS_CURRENT_SERVER_HANDLE,
                sid,
                win32ts.WTSUserName,
            )
        except Exception:
            continue

        if username and username.upper() not in _SYSTEM_ACCOUNTS:
            return username

    return None


def _resolve_current_user_profile() -> Optional[Path]:
    """Resolve the current user's profile directory via Windows registry.

    Handles both cases:
    - Process running as an interactive user: resolve that user's profile
    - Process running as LocalSystem: find the active console session user
      and resolve their profile

    Returns:
        Path to the resolved user profile, or None if lookup failed.
    """
    if sys.platform != 'win32':
        return None

    import getpass

    try:
        username = getpass.getuser()
    except Exception:
        username = os.environ.get('USERNAME', '')

    if not username or username.upper() in _SYSTEM_ACCOUNTS:
        username = _get_active_session_username()

    if not username:
        return None

    try:
        return _get_user_profile_path(username)
    except (OSError, ImportError):
        return None


def get_claude_projects_dir() -> Optional[Path]:
    """Get the Claude Code projects directory (~/.claude/projects).

    On Windows, resolves the user's profile via the registry using
    _get_user_profile_path(). This avoids os.path.expanduser("~") returning
    C:\\Users\\Default when the process is running as LocalSystem (e.g.,
    inside a Windows service). When running under LocalSystem, the active
    WTS console session user is used.

    On other platforms (or if registry resolution fails), falls back to
    os.path.expanduser("~/.claude/projects").

    Returns:
        Path to the projects directory. The path is not guaranteed to exist;
        callers should check before iterating.
    """
    if sys.platform == 'win32':
        profile = _resolve_current_user_profile()
        if profile is not None:
            return profile / '.claude' / 'projects'

    return Path(os.path.expanduser('~/.claude/projects'))


# ---------------------------------------------------------------------------
# Directory creators (ensure_*_dir): create with platform-appropriate mode.
# ---------------------------------------------------------------------------


def _ensure_directory(
    path: Path,
    mode: Optional[int] = None,
    secure: bool = False,
) -> Path:
    """Create directory if missing and apply permissions on POSIX.

    Idempotent. ``chmod`` is applied only when the directory is freshly
    created; existing directories are left untouched. ``chmod`` errors are
    swallowed for filesystem-compatibility.

    Args:
        path: Target directory.
        mode: Explicit permission bits. If None, derived from ``secure``.
        secure: When True, use SECURE_DIR_MODE (0o700); otherwise DEFAULT_DIR_MODE.

    Returns:
        The same ``path`` for chaining.
    """
    if mode is None:
        mode = SECURE_DIR_MODE if secure else DEFAULT_DIR_MODE

    existed = path.exists()
    path.mkdir(parents=True, exist_ok=True)

    if not existed and sys.platform != 'win32':
        try:
            path.chmod(mode)
        except OSError:
            pass

    return path


def ensure_config_dir() -> Path:
    """Ensure config dir exists with secure (0o700) permissions on POSIX."""
    return _ensure_directory(get_config_dir(), secure=True)


def ensure_logs_dir() -> Path:
    """Ensure logs dir exists with default (0o755) permissions on POSIX."""
    return _ensure_directory(get_logs_dir(), secure=False)


def ensure_data_dir() -> Path:
    """Ensure data dir exists with default (0o755) permissions on POSIX."""
    return _ensure_directory(get_data_dir(), secure=False)


def ensure_user_dir() -> Path:
    """Ensure user dir exists with secure (0o700) permissions on POSIX."""
    return _ensure_directory(get_user_dir(), secure=True)


def ensure_venv_dir() -> Path:
    """Ensure venv dir exists with default (0o755) permissions on POSIX."""
    return _ensure_directory(get_venv_dir(), secure=False)


def ensure_all_user_dirs() -> dict[str, Path]:
    """Create all user-scoped directories in one call.

    Returns:
        Mapping of dir name -> created path.
    """
    return {
        'config': ensure_config_dir(),
        'logs': ensure_logs_dir(),
        'data': ensure_data_dir(),
        'user': ensure_user_dir(),
        'venv': ensure_venv_dir(),
    }
