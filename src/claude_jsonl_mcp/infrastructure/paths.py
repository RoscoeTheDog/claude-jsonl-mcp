# [TEMPLATE:FILE id=01KR6N6EHM7HS1S8TMRCYJRQQX]
"""Cross-platform path helpers.

This module provides platform-aware functions for locating configuration,
data, logs, and installation directories according to OS conventions.

Contract (strict): the ``get_*`` functions in this module are PURE path
constructors. They do NOT create directories, do NOT touch the filesystem,
and do NOT mutate anything. Calling a getter in a test, dry-run, or
introspection context is always side-effect free.

Directory creation lives in the separate ``ensure_*_dir`` section below.
Adopters who want directories materialized on disk call ``ensure_*_dir``
explicitly (typically once at daemon startup in server_entry or the
bootstrap path). Config and per-user directories are created with
restrictive 0o700 permissions by default via SECURE_DIR_MODE; data and
shared directories use permissive 0o755 via DEFAULT_DIR_MODE. Windows
permissions are handled via ACLs by the OS; ``mode`` is ignored there.

    # Pure path (side-effect-free):
    cfg = get_config_dir()

    # Materialize on disk with secure 0o700 perms:
    ensure_config_dir()

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""

import os
import stat
import sys
from pathlib import Path
from ..template_values import APP_NAME

__all__ = [
    'APP_NAME',
    'DEFAULT_DIR_MODE',
    'SECURE_DIR_MODE',
    # -- Pure getters --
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
    # -- Directory creators (filesystem-mutating) --
    'ensure_config_dir',
    'ensure_logs_dir',
    'ensure_data_dir',
    'ensure_user_dir',
    'ensure_venv_dir',
    'ensure_all_user_dirs',
]


# Default permissions for created directories (Unix only).
# Owner: rwx, Group: r-x, Others: r-x (0o755). Used for data and shared
# directories where cross-user read access is expected (e.g., /opt/<app>,
# %ProgramData%\<app>).
DEFAULT_DIR_MODE = stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH

# Restrictive permissions for sensitive directories (Unix only).
# Owner: rwx, Group: ---, Others: --- (0o700). Used for config and per-user
# directories that may contain secrets (API keys, session tokens, cached
# credentials). Defends against other local users on multi-user systems
# reading sensitive state out of world-readable config dirs.
SECURE_DIR_MODE = stat.S_IRWXU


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

    A relative value is ignored, as the XDG Base Directory spec requires: it is invalid, and
    using it would put the directory under the process's working directory.

    Args:
        xdg_var: XDG environment variable name (e.g., 'XDG_CONFIG_HOME')
        default_subpath: Default path relative to home (e.g., '.config')

    Returns:
        Path with APP_NAME appended
    """
    xdg_base = os.environ.get(xdg_var)
    if xdg_base and Path(xdg_base).is_absolute():
        return Path(xdg_base) / APP_NAME
    return Path.home() / default_subpath / APP_NAME


def _is_windows_service_context() -> bool:
    """Detect if running as a Windows service (LocalSystem account).

    When a Windows service runs as LocalSystem, LOCALAPPDATA points to
    the system profile directory. This function detects that case so
    callers can fall back to ProgramData.

    Returns:
        True if LOCALAPPDATA points to the system profile directory,
        indicating the process is running as LocalSystem.
    """
    localappdata = os.environ.get('LOCALAPPDATA', '')
    return 'systemprofile' in localappdata.lower()


def get_install_dir() -> Path:
    """Get platform-appropriate installation directory.

    Returns:
        Path to installation directory (not created automatically)
        - Windows: C:\\Program Files\\APP_NAME or user-local equivalent
        - macOS: ~/Applications/APP_NAME
        - Linux: ~/.local/bin/APP_NAME
    """
    platform = _get_platform()

    if platform == 'windows':
        program_files = os.environ.get('PROGRAMFILES')
        if program_files:
            return Path(program_files) / APP_NAME
        localappdata = os.environ.get('LOCALAPPDATA')
        if localappdata:
            return Path(localappdata) / 'Programs' / APP_NAME
        return Path.home() / 'AppData' / 'Local' / 'Programs' / APP_NAME

    elif platform == 'darwin':
        return Path.home() / 'Applications' / APP_NAME

    else:  # linux
        return Path.home() / '.local' / 'bin' / APP_NAME


def get_config_dir() -> Path:
    """Get platform-appropriate configuration directory.

    On Windows, falls back to ProgramData when running as a Windows service
    under the LocalSystem account, the same way get_logs_dir() does. Without
    that fallback a service resolves its config under the LocalSystem profile,
    which no installer ever writes to.

    Returns:
        Path to configuration directory (not created automatically)
        - Windows: %LOCALAPPDATA%\\APP_NAME\\config
                   or %PROGRAMDATA%\\APP_NAME\\config under LocalSystem
        - macOS: ~/Library/Preferences/APP_NAME
        - Linux: XDG_CONFIG_HOME/APP_NAME or ~/.config/APP_NAME
    """
    platform = _get_platform()

    if platform == 'windows':
        if not _is_windows_service_context():
            localappdata = os.environ.get('LOCALAPPDATA')
            if localappdata:
                return Path(localappdata) / APP_NAME / 'config'
            return Path.home() / 'AppData' / 'Local' / APP_NAME / 'config'
        # Fallback for Windows services running as LocalSystem
        programdata = os.environ.get('PROGRAMDATA', 'C:\\ProgramData')
        return Path(programdata) / APP_NAME / 'config'

    elif platform == 'darwin':
        return Path.home() / 'Library' / 'Preferences' / APP_NAME

    else:  # linux
        return _get_xdg_path('XDG_CONFIG_HOME', '.config')


def get_logs_dir() -> Path:
    """Get platform-appropriate logs directory.

    On Windows, falls back to ProgramData when running as a Windows service
    under LocalSystem account (detected by LOCALAPPDATA pointing to the
    system profile directory).

    Returns:
        Path to logs directory (not created automatically)
        - Windows: %LOCALAPPDATA%\\APP_NAME\\logs or %PROGRAMDATA%\\APP_NAME\\logs
        - macOS: ~/Library/Logs/APP_NAME
        - Linux: XDG_STATE_HOME/APP_NAME/logs or ~/.local/state/APP_NAME/logs
    """
    platform = _get_platform()

    if platform == 'windows':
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

    Holds the database and anything else that must survive a restart, so it
    has to resolve somewhere the running process can actually write. On
    Windows that means the same LocalSystem fallback get_logs_dir() uses.

    Returns:
        Path to data directory (not created automatically)
        - Windows: %LOCALAPPDATA%\\APP_NAME\\data
                   or %PROGRAMDATA%\\APP_NAME\\data under LocalSystem
        - macOS: ~/Library/Application Support/APP_NAME
        - Linux: XDG_DATA_HOME/APP_NAME or ~/.local/share/APP_NAME
    """
    platform = _get_platform()

    if platform == 'windows':
        if not _is_windows_service_context():
            localappdata = os.environ.get('LOCALAPPDATA')
            if localappdata:
                return Path(localappdata) / APP_NAME / 'data'
            return Path.home() / 'AppData' / 'Local' / APP_NAME / 'data'
        # Fallback for Windows services running as LocalSystem
        programdata = os.environ.get('PROGRAMDATA', 'C:\\ProgramData')
        return Path(programdata) / APP_NAME / 'data'

    elif platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / APP_NAME

    else:  # linux
        return _get_xdg_path('XDG_DATA_HOME', '.local/share')


def get_shared_dir() -> Path:
    """Get platform-appropriate system-wide shared directory.

    Returns:
        Path to shared directory (not created automatically)
        - Windows: C:\\ProgramData\\APP_NAME
        - macOS: /Library/Application Support/APP_NAME
        - Linux: /opt/APP_NAME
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
        Path to shared Python directory (for embedded Python installation).
    """
    return get_shared_dir() / 'python'


def get_shared_uv_dir() -> Path:
    """Get platform-appropriate uv directory.

    Returns:
        Path to uv directory (not created automatically)
        - Windows: shared_dir/uv (system-wide)
        - macOS/Linux: user data dir / uv
    """
    platform = _get_platform()

    if platform == 'windows':
        programdata = os.environ.get('PROGRAMDATA')
        if programdata:
            return get_shared_dir() / 'uv'
        return get_user_dir() / 'uv'

    elif platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / APP_NAME / 'uv'

    else:  # linux
        return _get_xdg_path('XDG_DATA_HOME', '.local/share') / 'uv'


def get_user_dir() -> Path:
    """Get platform-appropriate per-user base directory.

    Returns:
        Path to per-user directory (not created automatically)
        - Windows: %LOCALAPPDATA%\\APP_NAME
        - macOS: ~/Library/Application Support/APP_NAME
        - Linux: ~/.local/share/APP_NAME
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
        Path to virtual environment directory (not created automatically).
    """
    return get_user_dir() / 'venv'


def get_config_file_path() -> Path:
    """Get platform-appropriate configuration file path.

    Returns:
        Path to config.json file (not created automatically).
    """
    return get_config_dir() / 'config.json'


def get_version_file_path() -> Path:
    """Get platform-appropriate VERSION file path.

    The VERSION file holds the installed package version as a single-line
    semver string. Read/written by server/infrastructure/version_file.py
    to support upgrade detection.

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
        ImportError: If not running on Windows or pywin32 unavailable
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
        e.g., C:\\ProgramData\\APP_NAME\\logs\\{username}
    """
    programdata = os.environ.get('PROGRAMDATA', 'C:\\ProgramData')
    return Path(programdata) / APP_NAME / 'logs' / username


# =============================================================================
# Directory creators (filesystem-mutating)
#
# These functions DO create directories on disk with appropriate permissions.
# Everything above this block is a pure path constructor. Adopters call
# the functions below explicitly at startup (typically in server_entry or
# bootstrap_daemon) to materialize per-user directories before the daemon
# starts writing to them.
#
# Config and per-user directories default to SECURE_DIR_MODE (0o700) because
# they may hold secrets. Data and shared directories default to
# DEFAULT_DIR_MODE (0o755) because they are expected to be readable by other
# users (e.g., /opt/<app>, %ProgramData%\<app>). On Windows, mode is ignored
# and ACLs govern access.
# =============================================================================


def _ensure_directory(
    path: Path,
    mode: int | None = None,
    secure: bool = False,
) -> Path:
    """Create a directory on disk with the requested permissions.

    Low-level helper. Prefer the ``ensure_*_dir`` wrappers below for
    typed per-directory creation — they route to the right getter + mode
    automatically.

    Args:
        path: Directory path to create. Parents are created as needed.
        mode: Explicit permission mode (Unix only, ignored on Windows).
              When None, defaults to ``SECURE_DIR_MODE`` if ``secure=True``,
              otherwise ``DEFAULT_DIR_MODE``.
        secure: If True and ``mode`` is None, uses 0o700 instead of 0o755.

    Returns:
        The same path, for chaining convenience.

    Raises:
        OSError: If directory creation fails (disk full, permission denied,
                 read-only filesystem). Does NOT raise on already-exists.

    Notes:
        - Already-existing directories are left alone: ``chmod`` is only
          applied when the directory is newly created. This avoids
          surprising in-place permission changes on adopter-managed dirs.
        - On filesystems that don't support chmod (e.g., FAT32, some SMB
          mounts), chmod failures are swallowed so the caller can still
          use the directory.
    """
    if mode is None:
        mode = SECURE_DIR_MODE if secure else DEFAULT_DIR_MODE

    if not path.exists():
        path.mkdir(parents=True, exist_ok=True)

        if sys.platform != 'win32':
            try:
                path.chmod(mode)
            except OSError:
                # Non-fatal: some filesystems don't support chmod
                pass

    return path


def ensure_config_dir() -> Path:
    """Create the config directory with restrictive 0o700 permissions.

    Config dirs may contain secrets (API keys, session tokens); secure
    mode defends against other local users on multi-user systems.

    Returns:
        Path to the created (or already-existing) config directory.
    """
    return _ensure_directory(get_config_dir(), secure=True)


def ensure_logs_dir() -> Path:
    """Create the logs directory with default 0o755 permissions.

    Logs are typically readable by administrators / log shippers; secure
    mode is not applied. Adopters who want restrictive log perms should
    call ``_ensure_directory(get_logs_dir(), secure=True)`` directly.

    Returns:
        Path to the created (or already-existing) logs directory.
    """
    return _ensure_directory(get_logs_dir(), secure=False)


def ensure_data_dir() -> Path:
    """Create the data directory with default 0o755 permissions.

    Returns:
        Path to the created (or already-existing) data directory.
    """
    return _ensure_directory(get_data_dir(), secure=False)


def ensure_user_dir() -> Path:
    """Create the per-user base directory with restrictive 0o700 permissions.

    Per-user dirs may contain cached credentials and session state; secure
    mode defends against cross-user reads.

    Returns:
        Path to the created (or already-existing) per-user directory.
    """
    return _ensure_directory(get_user_dir(), secure=True)


def ensure_venv_dir() -> Path:
    """Create the venv directory with default 0o755 permissions.

    The venv itself contains no secrets; permissive mode is appropriate.

    Returns:
        Path to the created (or already-existing) venv directory.
    """
    return _ensure_directory(get_venv_dir(), secure=False)


def ensure_all_user_dirs() -> dict[str, Path]:
    """Create all per-user directories in one call.

    Intended to be called once during daemon startup (from server_entry
    or bootstrap_daemon) so adopters can materialize the full set of
    directories with correct permissions in a single line:

        from PACKAGE_NAME.infrastructure.paths import ensure_all_user_dirs
        ensure_all_user_dirs()

    Config and user dirs get 0o700; logs, data, and venv get 0o755.
    Does NOT create shared/system directories (get_shared_*) because
    those typically require elevated privileges and are created by the
    installer, not the daemon itself.

    Returns:
        Dict mapping directory name to created Path:
            {'config': ..., 'logs': ..., 'data': ..., 'user': ..., 'venv': ...}
    """
    return {
        'config': ensure_config_dir(),
        'logs': ensure_logs_dir(),
        'data': ensure_data_dir(),
        'user': ensure_user_dir(),
        'venv': ensure_venv_dir(),
    }


# [TEMPLATE:ANCHOR id=domain_paths]
# ADOPTER: define domain-specific path helpers below this marker. Follow
# the same get_*_dir() / get_*_file() naming used above. Build paths from
# get_user_dir() or get_shared_dir() so they remain platform-portable.
# Example:
# def get_exports_dir() -> Path:
#     """Directory for domain export artifacts."""
#     return get_user_dir() / 'exports'

from typing import Optional  # noqa: E402 -- domain block (claude-jsonl-mcp)


# Claude Code projects-dir resolution (fix 8b64941): a Windows service runs as
# LocalSystem, where expanduser('~') is the systemprofile, so the interactive
# user's profile is resolved through the active WTS console session instead.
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
