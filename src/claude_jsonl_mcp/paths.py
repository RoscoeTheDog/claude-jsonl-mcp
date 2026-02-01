"""Cross-platform path helpers for claude-jsonl-mcp.

This module provides platform-aware functions for locating configuration,
data, logs, and installation directories according to OS conventions.
"""

import os
import sys
from pathlib import Path

APP_NAME = 'claude-jsonl-mcp'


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
        - Linux: ~/.config/claude-jsonl-mcp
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
        return Path.home() / '.config' / APP_NAME


def get_logs_dir() -> Path:
    """Get platform-appropriate logs directory.

    Returns:
        Path to logs directory (not created automatically)
        - Windows: %LOCALAPPDATA%\\claude-jsonl-mcp\\logs
        - macOS: ~/Library/Logs/claude-jsonl-mcp
        - Linux: ~/.local/share/claude-jsonl-mcp/logs
    """
    platform = _get_platform()

    if platform == 'windows':
        localappdata = os.environ.get('LOCALAPPDATA')
        if localappdata:
            return Path(localappdata) / APP_NAME / 'logs'
        return Path.home() / 'AppData' / 'Local' / APP_NAME / 'logs'

    elif platform == 'darwin':
        return Path.home() / 'Library' / 'Logs' / APP_NAME

    else:  # linux
        return Path.home() / '.local' / 'share' / APP_NAME / 'logs'


def get_data_dir() -> Path:
    """Get platform-appropriate data directory.

    Returns:
        Path to data directory (not created automatically)
        - Windows: %LOCALAPPDATA%\\claude-jsonl-mcp\\data
        - macOS: ~/Library/Application Support/claude-jsonl-mcp
        - Linux: ~/.local/share/claude-jsonl-mcp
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
        return Path.home() / '.local' / 'share' / APP_NAME


def get_config_file_path() -> Path:
    """Get platform-appropriate configuration file path.

    Returns:
        Path to config.json file (not created automatically)
    """
    return get_config_dir() / 'config.json'
