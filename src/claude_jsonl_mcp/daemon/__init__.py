"""Daemon package for MCP server lifecycle management.

This package provides:
- BootstrapDaemon: Single-user daemon for CLI and non-Windows platforms
- MultiUserDispatcher: Multi-user dispatcher for Windows service context

On Windows with pywin32, it also provides Windows service infrastructure
via the windows_service module, which uses MultiUserDispatcher to manage
per-user MCP server workers.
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

# Windows-specific components (only available on Windows with pywin32)
if sys.platform == 'win32':
    try:
        from .dispatcher import MultiUserDispatcher
        from .windows_service import (
            ClaudeJsonlMcpService,
            install_service,
            start_service,
            stop_service,
            uninstall_service,
        )
        __all__.extend([
            'MultiUserDispatcher',
            'ClaudeJsonlMcpService',
            'install_service',
            'start_service',
            'stop_service',
            'uninstall_service',
        ])
    except ImportError:
        # pywin32 not installed - service components unavailable
        pass
