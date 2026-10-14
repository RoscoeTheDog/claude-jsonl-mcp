# [TEMPLATE:FILE id=01KR6N6ERVB3DT5RJHR8MX2KKC]
"""Health check functionality for the daemon service.

Provides application-level health checking beyond simple service status.
Verifies config readability, daemon enabled status, logs directory,
port connectivity (ADR-012), Python version, dependency availability,
disk space, and uptime.

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""

import json
import shutil
import socket
import sys
import time
from typing import Any

from ..infrastructure.paths import get_config_file_path, get_logs_dir
from ..template_values import DEFAULT_PORT, PACKAGE_NAME


# Module-level start time for uptime tracking
_start_time: float = time.time()


def _probe_host(host: str) -> str:
    """The address to PROBE for a loopback daemon.

    A daemon listening on ``::1`` only is invisible to an ``AF_INET`` socket,
    so the previous shape reported a running service as down. ``localhost``
    lets ``getaddrinfo`` offer both families and ``create_connection`` try each
    in turn. A non-loopback host is passed through untouched -- the ambiguity
    only exists for the local machine.

    Probe-only, deliberately. A port-AVAILABILITY check must NOT use this: a
    ``::1`` listener does not block a ``127.0.0.1`` bind, so widening it would
    report a bindable port as taken.
    """
    return "localhost" if host in ("127.0.0.1", "::1") else host


def _is_port_listening(host: str, port: int, timeout: float = 2.0) -> bool:
    """Check if a TCP port is accepting connections.

    Args:
        host: Host address to check
        port: Port number to check
        timeout: Connection timeout in seconds

    Returns:
        True if something is listening on the port
    """
    try:
        with socket.create_connection((_probe_host(host), port), timeout=timeout):
            return True
    except OSError:
        return False


def _check_python_version() -> dict[str, Any]:
    """Check Python version meets requirements.

    Returns:
        Dict with version string and whether it meets minimum (3.10+).
    """
    version = sys.version_info
    version_str = f"{version.major}.{version.minor}.{version.micro}"
    meets_minimum = version >= (3, 10)
    return {
        'version': version_str,
        'meets_minimum': meets_minimum,
    }


def _check_dependency_available(package_name: str) -> bool:
    """Check if a Python package is importable.

    Args:
        package_name: Package to try importing (e.g., 'my_mcp_server')

    Returns:
        True if the package can be imported
    """
    try:
        __import__(package_name)
        return True
    except ImportError:
        return False


def _check_disk_space(path, min_mb: int = 100) -> dict[str, Any]:
    """Check available disk space at the given path.

    Args:
        path: Directory path to check
        min_mb: Minimum free space in MB to be considered healthy

    Returns:
        Dict with free_mb, total_mb, and sufficient flag.
    """
    try:
        usage = shutil.disk_usage(str(path))
        free_mb = usage.free // (1024 * 1024)
        total_mb = usage.total // (1024 * 1024)
        return {
            'free_mb': free_mb,
            'total_mb': total_mb,
            'sufficient': free_mb >= min_mb,
        }
    except OSError:
        return {
            'free_mb': None,
            'total_mb': None,
            'sufficient': None,
        }


def _get_uptime_seconds() -> float:
    """Get seconds since health module was loaded (proxy for service uptime)."""
    return time.time() - _start_time


def check_health() -> dict[str, Any]:
    """Check the health status of the daemon.

    Verifies:
    - Config file is readable and valid JSON
    - Daemon enabled status
    - Logs directory exists
    - Port is accepting connections (if daemon is enabled, ADR-012)
    - Circuit breaker state (ADR-013)
    - Python version meets minimum requirements
    - Core package is importable
    - Disk space on logs directory
    - Service uptime

    Returns:
        Dictionary with health check results containing:
        - status: 'healthy', 'degraded', or 'unhealthy'
        - config_readable: bool
        - daemon_enabled: bool or None
        - logs_dir_exists: bool
        - port_listening: bool or None (None if check not applicable)
        - host: configured host (if config readable)
        - port: configured port (if config readable)
        - circuit_breaker: dict or None (ADR-013 circuit breaker state)
        - python: dict with version and meets_minimum
        - dependency_available: bool
        - disk_space: dict with free_mb, total_mb, sufficient
        - uptime_seconds: float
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
        'circuit_breaker': None,
        'python': None,
        'dependency_available': None,
        'disk_space': None,
        'uptime_seconds': _get_uptime_seconds(),
        'message': '',
    }

    # Check Python version
    python_info = _check_python_version()
    result['python'] = python_info
    if not python_info['meets_minimum']:
        result['status'] = 'degraded'
        result['message'] = f"Python {python_info['version']} below minimum 3.10"

    # Check core package importability
    result['dependency_available'] = _check_dependency_available(PACKAGE_NAME)
    if not result['dependency_available']:
        result['status'] = 'unhealthy'
        result['message'] = f'Core package {PACKAGE_NAME} is not importable'
        return result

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

    # Check disk space on logs directory
    if logs_dir.exists():
        disk_info = _check_disk_space(logs_dir)
        result['disk_space'] = disk_info
        if disk_info.get('sufficient') is False:
            if result['status'] != 'unhealthy':
                result['status'] = 'degraded'
                result['message'] = (
                    f"Low disk space: {disk_info['free_mb']}MB free "
                    f"on logs directory"
                )

    # Check port connectivity (only if daemon is enabled, ADR-012)
    host = daemon_config.get('host', '127.0.0.1')
    port = daemon_config.get('port', DEFAULT_PORT)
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

    # Check circuit breaker state (ADR-013)
    cb_state_file = get_logs_dir() / 'circuit_breaker_state.json'
    if cb_state_file.exists():
        try:
            with open(cb_state_file, 'r', encoding='utf-8') as f:
                cb_state = json.load(f)
            result['circuit_breaker'] = cb_state
            if result['status'] != 'unhealthy':
                result['status'] = 'degraded'
                result['message'] = (
                    f"Circuit breaker active: {cb_state.get('consecutive_failures', 0)} "
                    f"consecutive failures, backoff {cb_state.get('backoff_seconds', 0)}s"
                )
        except (json.JSONDecodeError, OSError):
            pass

    # Set overall status
    if result['status'] == 'healthy':
        if result['daemon_enabled']:
            result['message'] = 'Daemon is enabled and healthy'
        else:
            result['message'] = 'Daemon is disabled'
            result['status'] = 'degraded'

    # [TEMPLATE:ANCHOR id=domain_health_fields]
    # ADOPTER: mutate `result` dict to add domain-specific health fields
    # (cache stats, upstream manager state, queue depths, etc.). Do NOT
    # reassign `result` or return early — downstream template code below
    # may still modify it. If a domain check fails, set
    # result['status'] = 'degraded' (or 'unhealthy') and append to
    # result['message'].

    return result
