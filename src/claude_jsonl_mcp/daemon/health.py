"""Health check functionality for the daemon service."""

import json
import socket
from typing import Any

from ..paths import get_config_file_path, get_data_dir, get_logs_dir


def _is_port_listening(host: str, port: int, timeout: float = 2.0) -> bool:
    """Check if a TCP port is accepting connections.

    Args:
        host: Host address to check
        port: Port number to check
        timeout: Connection timeout in seconds

    Returns:
        True if something is listening on the port
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        result = sock.connect_ex((host, port))
        return result == 0
    finally:
        sock.close()


def check_health() -> dict[str, Any]:
    """Check the health status of the daemon.

    Verifies:
    - Config file is readable
    - Daemon enabled status
    - Logs directory exists
    - Port is accepting connections (if daemon is enabled)

    Returns:
        Dictionary with health check results containing:
        - status: 'healthy', 'degraded', or 'unhealthy'
        - config_readable: bool
        - daemon_enabled: bool or None
        - logs_dir_exists: bool
        - port_listening: bool or None (None if check not applicable)
        - host: configured host (if config readable)
        - port: configured port (if config readable)
        - message: str describing the overall status
    """
    result = {
        'status': 'healthy',
        'config_readable': False,
        'daemon_enabled': None,
        'logs_dir_exists': False,
        'port_listening': None,
        'host': None,
        'port': None,
        'message': ''
    }

    # Check config file
    config_path = get_config_file_path()
    daemon_config = {}
    if config_path.exists():
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                config = json.load(f)
            result['config_readable'] = True
            daemon_config = config.get('daemon', {})
            result['daemon_enabled'] = daemon_config.get('enabled', False)
        except (json.JSONDecodeError, OSError, KeyError) as e:
            result['status'] = 'degraded'
            result['message'] = f'Config file error: {e}'
    else:
        result['status'] = 'degraded'
        result['message'] = 'Config file not found'

    # Check logs directory
    logs_dir = get_logs_dir()
    result['logs_dir_exists'] = logs_dir.exists()

    # Check port connectivity (only if daemon is enabled)
    host = daemon_config.get('host', '127.0.0.1')
    port = daemon_config.get('port', 8422)
    result['host'] = host
    result['port'] = port

    if result['daemon_enabled']:
        listening = _is_port_listening(host, port)
        result['port_listening'] = listening
        if not listening:
            result['status'] = 'unhealthy'
            result['message'] = (
                f'Port {port} is not listening on {host} - '
                f'server may have failed to start'
            )
            return result

    # Set overall status
    if result['status'] == 'healthy':
        if result['daemon_enabled']:
            result['message'] = 'Daemon is enabled and healthy'
        else:
            result['message'] = 'Daemon is disabled'
            result['status'] = 'degraded'

    return result


def get_daemon_status(username: str | None = None) -> dict[str, Any]:
    """Get detailed status information about the daemon service.

    Args:
        username: If provided, load config from the per-user config path.

    Returns:
        Dictionary with keys:
        - state (str): 'running', 'stopped', or 'unknown'
        - port (int): Configured port number
        - enabled (bool): Whether daemon is enabled in config
        - pid (int | None): Process ID if detectable
        - uptime (float | None): Uptime in seconds if detectable
        - circuit_breaker (dict): Circuit breaker state if available
    """
    from ..config import load_config

    result: dict[str, Any] = {
        'state': 'unknown',
        'port': 8422,
        'enabled': False,
        'pid': None,
        'uptime': None,
        'circuit_breaker': {}
    }

    # Load config to get port and enabled status
    try:
        settings = load_config(username)
        result['port'] = settings.daemon.port
        result['enabled'] = settings.daemon.enabled
    except Exception:
        pass

    # Determine state by checking if port is listening
    port = result['port']
    if _is_port_listening('127.0.0.1', port):
        result['state'] = 'running'
    elif result['enabled']:
        result['state'] = 'stopped'
    else:
        result['state'] = 'stopped'

    # Read circuit breaker state if available
    try:
        cb_path = get_data_dir() / 'circuit_breaker_state.json'
        if cb_path.exists():
            with open(cb_path, 'r', encoding='utf-8') as f:
                result['circuit_breaker'] = json.load(f)
    except (json.JSONDecodeError, OSError):
        result['circuit_breaker'] = {}

    return result
