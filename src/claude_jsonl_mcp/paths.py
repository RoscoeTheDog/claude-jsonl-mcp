"""Cross-platform path helpers for claude-jsonl-mcp.

This module provides platform-aware functions for locating configuration,
data, logs, and installation directories according to OS conventions.
"""

import os
import sys
from pathlib import Path

__all__ = [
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
]

APP_NAME = 'claude-jsonl-mcp'
APP_NAME_DISPLAY = 'Claude JSONL MCP'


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
        - Windows: C:\\Program Files or user-local equivalent
        - macOS: /Applications or ~/Applications
        - Linux: /usr/local or ~/.local
    """
    platform = _get_platform()

    if platform == 'windows':
        # Try Program Files, fall back to user local
        program_files = os.environ.get('PROGRAMFILES')
        if program_files:
            return Path(program_files) / APP_NAME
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
        - Windows: C:\\ProgramData\\Claude JSONL MCP\\
        - macOS: /Library/Application Support/Claude JSONL MCP/
        - Linux: /opt/claude-jsonl-mcp/
    """
    platform = _get_platform()

    if platform == 'windows':
        programdata = os.environ.get('PROGRAMDATA')
        if programdata:
            return Path(programdata) / APP_NAME_DISPLAY
        return Path('C:/ProgramData') / APP_NAME_DISPLAY

    elif platform == 'darwin':
        return Path('/Library/Application Support') / APP_NAME_DISPLAY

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
        - Windows: %LOCALAPPDATA%\\Claude JSONL MCP\\
        - macOS: ~/Library/Application Support/Claude JSONL MCP/
        - Linux: ~/.local/share/claude-jsonl-mcp/
    """
    platform = _get_platform()

    if platform == 'windows':
        localappdata = os.environ.get('LOCALAPPDATA')
        if localappdata:
            return Path(localappdata) / APP_NAME_DISPLAY
        return Path.home() / 'AppData' / 'Local' / APP_NAME_DISPLAY

    elif platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / APP_NAME_DISPLAY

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
