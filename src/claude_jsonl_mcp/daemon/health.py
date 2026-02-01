"""Health check functionality for the daemon service."""

import json
from typing import Any

from ..paths import get_config_file_path, get_logs_dir


def check_health() -> dict[str, Any]:
    """Check the health status of the daemon.

    Verifies:
    - Config file is readable
    - Daemon enabled status
    - Logs directory exists

    Returns:
        Dictionary with health check results containing:
        - status: 'healthy', 'degraded', or 'unhealthy'
        - config_readable: bool
        - daemon_enabled: bool or None
        - logs_dir_exists: bool
        - message: str describing the overall status
    """
    result = {
        'status': 'healthy',
        'config_readable': False,
        'daemon_enabled': None,
        'logs_dir_exists': False,
        'message': ''
    }

    # Check config file
    config_path = get_config_file_path()
    if config_path.exists():
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                config = json.load(f)
            result['config_readable'] = True
            result['daemon_enabled'] = config.get('daemon', {}).get('enabled', False)
        except (json.JSONDecodeError, OSError, KeyError) as e:
            result['status'] = 'degraded'
            result['message'] = f'Config file error: {e}'
    else:
        result['status'] = 'degraded'
        result['message'] = 'Config file not found'

    # Check logs directory
    logs_dir = get_logs_dir()
    result['logs_dir_exists'] = logs_dir.exists()

    # Set overall status
    if result['status'] == 'healthy':
        if result['daemon_enabled']:
            result['message'] = 'Daemon is enabled and healthy'
        else:
            result['message'] = 'Daemon is disabled'
            result['status'] = 'degraded'

    return result
