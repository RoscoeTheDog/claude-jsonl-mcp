"""Daemon package for MCP server lifecycle management.

This package provides the BootstrapDaemon class that monitors user sessions
and configuration to automatically manage the MCP server process.

On Windows, it also provides Windows service infrastructure via windows_service
module (requires pywin32).
"""

import sys

from .bootstrap import BootstrapDaemon
from .installer import InstallerBase, get_installer
from .session_detector import get_active_sessions, is_user_session_active

__all__ = [
    'BootstrapDaemon',
    'get_active_sessions',
    'is_user_session_active',
    'get_installer',
    'InstallerBase',
]

# Windows service components (only available on Windows with pywin32)
if sys.platform == 'win32':
    try:
        from .windows_service import (
            ClaudeJsonlMcpService,
            install_service,
            start_service,
            stop_service,
            uninstall_service,
        )
        __all__.extend([
            'ClaudeJsonlMcpService',
            'install_service',
            'start_service',
            'stop_service',
            'uninstall_service',
        ])
    except ImportError:
        # pywin32 not installed - service components unavailable
        pass
