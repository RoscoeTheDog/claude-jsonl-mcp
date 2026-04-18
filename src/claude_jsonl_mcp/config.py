"""Configuration management using pydantic-settings.

This module provides configuration loading from JSON files with environment
variable overrides for daemon and server settings.
"""

import json
import os
import socket
import tempfile
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .paths import get_config_file_path, get_user_config_file_path

DEFAULT_PORT = 8422


class DaemonConfig(BaseModel):
    """Configuration for the daemon service.

    Attributes:
        enabled: Whether the daemon should run
        host: Host to bind the daemon to
        port: Port to bind the daemon to
        transport: MCP transport type (sse or stdio)
        log_level: Logging level (DEBUG, INFO, WARNING, ERROR)
        config_poll_seconds: How often to check for config file changes
        session_poll_seconds: How often to poll for session updates
        wait_for_session: Whether to wait for Claude session before starting
        startup_grace_seconds: Seconds to wait for service to start before failing
        backoff_base_seconds: Base interval for exponential backoff on restart
        backoff_max_seconds: Maximum interval for exponential backoff on restart
    """
    enabled: bool = True
    host: str = '127.0.0.1'
    port: int = 8422
    transport: str = 'sse'
    log_level: str = 'DEBUG'
    config_poll_seconds: int = 3
    session_poll_seconds: int = 3
    wait_for_session: bool = True
    startup_grace_seconds: int = 60
    backoff_base_seconds: int = 5
    backoff_max_seconds: int = 300

    @field_validator('host', mode='before')
    @classmethod
    def host_must_not_be_empty(cls, v: str) -> str:
        if v == '':
            raise ValueError('host must not be empty')
        return v


class ServerConfig(BaseModel):
    """Configuration for MCP server operations.

    Attributes:
        default_timeout_seconds: Default timeout for server operations
        poll_interval: How often to poll for updates in seconds
        idle_threshold_seconds: Seconds after which a completed turn is idle
    """
    default_timeout_seconds: float = 30.0
    poll_interval: float = 0.5
    idle_threshold_seconds: float = 120.0


class OtelConfig(BaseModel):
    """Configuration for OpenTelemetry receiver.

    Attributes:
        enabled: Whether the OTel receiver should run
        receiver_host: Host to bind the gRPC receiver to
        receiver_port: Port to bind the gRPC receiver to (default: 4317 - standard OTLP)
        protocol: Protocol type (currently only 'grpc' is supported)
    """
    enabled: bool = False
    receiver_host: str = '127.0.0.1'
    receiver_port: int = 4317
    protocol: str = 'grpc'


class Settings(BaseSettings):
    """Application settings with JSON file and environment variable support.

    Configuration is loaded from the JSON file at get_config_file_path().
    Environment variables can override settings using the CLAUDE_JSONL_MCP_ prefix
    and __ delimiter for nested fields.

    Examples:
        CLAUDE_JSONL_MCP_DAEMON__PORT=9000  # Override daemon port
        CLAUDE_JSONL_MCP_SERVER__POLL_INTERVAL=1.0  # Override server poll interval

    Attributes:
        daemon: Daemon-specific configuration
        server: Server-specific configuration
    """

    model_config = SettingsConfigDict(
        env_prefix='CLAUDE_JSONL_MCP_',
        env_nested_delimiter='__',
        extra="ignore",
    )

    daemon: DaemonConfig = Field(default_factory=DaemonConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)
    otel: OtelConfig = Field(default_factory=OtelConfig)

    @model_validator(mode='before')
    @classmethod
    def load_json_config(cls, values: dict[str, Any]) -> dict[str, Any]:
        """Load configuration from JSON file if it exists.

        Args:
            values: Current configuration values

        Returns:
            Merged configuration with JSON file values as base
        """
        config_path = get_config_file_path()

        if config_path.exists():
            try:
                with open(config_path, 'r', encoding='utf-8') as f:
                    file_config = json.load(f)

                # Strip comment fields (_*, $*) before merging
                stripped = _strip_comment_fields(file_config)
                # Merge file config with provided values (values take precedence)
                merged = {**stripped, **values}
                return merged
            except (json.JSONDecodeError, OSError):
                # If file is invalid, just use provided values
                pass

        return values


    @classmethod
    def from_file(cls, config_path: Path) -> 'Settings':
        """Load settings from a specific config file path.

        Used by the multi-user dispatcher to load per-user configuration
        from an explicit path rather than the default location.

        Args:
            config_path: Explicit path to the config.json file

        Returns:
            Settings instance loaded from the given file, or defaults
            if the file does not exist or is invalid.
        """
        if config_path is not None and config_path.exists():
            try:
                with open(config_path, 'r', encoding='utf-8') as f:
                    file_config = json.load(f)
                stripped = _strip_comment_fields(file_config)
                return cls(**stripped)
            except (json.JSONDecodeError, OSError):
                pass
        return cls()


def _strip_comment_fields(data: dict) -> dict:
    """Recursively remove comment fields from config dictionaries.

    JSON doesn't support comments natively. This enables inline documentation
    in config.json files using _-prefixed or $-prefixed keys::

        {
            "_comment": "Daemon configuration",
            "daemon": {
                "port": 8422,
                "_port_help": "null = auto-assign based on username"
            },
            "$schema": "https://example.com/schema.json"
        }

    These keys are stripped at load time so they don't interfere with
    Pydantic validation.
    """
    if not isinstance(data, dict):
        return data
    return {
        k: _strip_comment_fields(v) if isinstance(v, dict) else v
        for k, v in data.items()
        if not k.startswith('_') and not k.startswith('$')
    }


_settings_cache: Settings | None = None


def get_settings(_force_reload: bool = False) -> Settings:
    """Get application settings singleton.

    Returns the same Settings instance on repeated calls. Pass
    _force_reload=True to discard the cache and create a fresh instance
    (useful in tests and after config file changes).

    Args:
        _force_reload: If True, discard cached instance and reload.

    Returns:
        Configured Settings instance with values from JSON file and env vars
    """
    global _settings_cache
    if _settings_cache is None or _force_reload:
        _settings_cache = Settings()
    return _settings_cache


def mutate_config(
    username: str | None = None,
    daemon_enabled: bool | None = None,
    **kwargs: Any,
) -> Path:
    """Read, update, and atomically write config fields.

    Args:
        username: If provided, operate on the per-user config file.
        daemon_enabled: If not None, set daemon.enabled to this value.
        **kwargs: Additional nested fields (e.g., daemon__port=9000).

    Returns:
        Path to the config file that was written.
    """
    if username is not None:
        config_path = get_user_config_file_path(username)
    else:
        config_path = get_config_file_path()

    # Load existing JSON (or empty dict if file doesn't exist)
    data: dict = {}
    if config_path.exists():
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError):
            data = {}

    # Apply daemon_enabled update
    if daemon_enabled is not None:
        daemon_section = data.setdefault('daemon', {})
        daemon_section['enabled'] = daemon_enabled

    # Apply kwargs as nested field updates (e.g., daemon__port -> data['daemon']['port'])
    for key, value in kwargs.items():
        parts = key.split('__')
        target = data
        for part in parts[:-1]:
            target = target.setdefault(part, {})
        target[parts[-1]] = value

    # Atomic write: write to temp file then os.replace()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        dir=str(config_path.parent),
        suffix='.tmp',
        prefix='.config_',
    )
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)
        os.replace(tmp_path, str(config_path))
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise

    return config_path


def load_config(username: str | None = None) -> Settings:
    """Load and return a validated Settings object.

    Args:
        username: If provided, load from the per-user config file path.

    Returns:
        Settings instance loaded from the appropriate config file.
    """
    if username is not None:
        return Settings.from_file(get_user_config_file_path(username))
    return Settings()


def generate_default_config(port: int = DEFAULT_PORT) -> dict:
    """Generate a default config dict including _help comment fields.

    Args:
        port: Daemon port to use in the generated config.

    Returns:
        Dict with all config fields plus _help documentation fields.
    """
    settings = Settings(daemon=DaemonConfig(port=port))
    data = settings.model_dump()

    # Inject _help comment fields into daemon section
    daemon_section = data.setdefault('daemon', {})
    daemon_section['_help_daemon_port'] = 'TCP port for SSE transport (null = auto-assign)'
    daemon_section['_help_daemon_enabled'] = 'Set to false to disable the daemon service'
    daemon_section['_help_daemon_host'] = 'Host to bind the SSE server to'
    daemon_section['_help_daemon_log_level'] = 'Logging level: DEBUG, INFO, WARNING, ERROR'

    return data


def find_available_port(start: int = DEFAULT_PORT, end: int = 8521) -> int:
    """Scan for the next available port in the given range.

    Args:
        start: First port to try (inclusive).
        end: Last port to try (inclusive).

    Returns:
        The first available port number.

    Raises:
        RuntimeError: If no port in the range is available.
    """
    for port in range(start, end + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(('127.0.0.1', port))
                return port
            except OSError:
                continue
    raise RuntimeError(f'No available port in range {start}-{end}')


def init_config(
    force: bool = False,
    port: int | None = None,
    interactive: bool = False,
) -> Path:
    """Generate and write a default config JSON file.

    Args:
        force: If True, overwrite an existing config file.
        port: Explicit port to use. If None and interactive, auto-detects.
        interactive: If True and port is None, calls find_available_port().

    Returns:
        Path to the config file that was written.

    Raises:
        FileExistsError: If config file exists and force is False.
    """
    config_path = get_config_file_path()

    if config_path.exists() and not force:
        raise FileExistsError(f'Config file already exists: {config_path}')

    resolved_port = port
    if resolved_port is None and interactive:
        resolved_port = find_available_port()
    if resolved_port is None:
        resolved_port = DEFAULT_PORT

    config_data = generate_default_config(port=resolved_port)
    config_path.parent.mkdir(parents=True, exist_ok=True)

    with open(config_path, 'w', encoding='utf-8') as f:
        json.dump(config_data, f, indent=2)

    return config_path


class ConfigWatcher:
    """Monitors a config file for mtime-based changes with debounce.

    Attributes:
        _config_path: Path to the config file to watch.
        _debounce_seconds: Minimum seconds between checks.
        _last_mtime: Last observed mtime, or None if not yet checked.
        _last_check_time: Monotonic time of last check.
    """

    def __init__(
        self,
        config_path: Path | None = None,
        debounce_seconds: float = 1.0,
    ) -> None:
        self._config_path = config_path or get_config_file_path()
        self._debounce_seconds = debounce_seconds
        self._last_mtime: float | None = None
        self._last_check_time: float = 0.0

    def check_for_changes(self) -> bool:
        """Check if the config file has changed since last call.

        Returns False within the debounce window, on first call, or if
        the file is missing. Returns True when mtime has changed.

        Returns:
            True if the config file mtime changed since last check.
        """
        now = time.monotonic()
        if now - self._last_check_time < self._debounce_seconds:
            return False
        self._last_check_time = now

        try:
            current_mtime = self._config_path.stat().st_mtime
        except OSError:
            return False

        if self._last_mtime is None:
            self._last_mtime = current_mtime
            return False

        if current_mtime != self._last_mtime:
            self._last_mtime = current_mtime
            return True

        return False


class ResilientConfigLoader:
    """Wraps Settings loading with last-known-good caching.

    On load failure (ValidationError, JSONDecodeError, OSError), returns
    the last successfully loaded Settings if available, otherwise returns
    fresh defaults.

    Attributes:
        _config_path: Path to the config file.
        _last_good: Last successfully loaded Settings instance.
    """

    def __init__(self, config_path: Path | None = None) -> None:
        self._config_path = config_path or get_config_file_path()
        self._last_good: Settings | None = None

    def load(self) -> Settings:
        """Load settings, falling back to last-known-good or defaults on error.

        Reads and parses the config file directly so that JSON/OS errors
        are visible (Settings.from_file silently swallows them).

        Returns:
            Settings instance from file, cache, or defaults.
        """
        import logging
        _log = logging.getLogger(__name__)

        try:
            with open(self._config_path, 'r', encoding='utf-8') as f:
                raw = json.load(f)
            stripped = _strip_comment_fields(raw)
            settings = Settings(**stripped)
            self._last_good = settings
            return settings
        except (ValidationError, json.JSONDecodeError, OSError) as e:
            if self._last_good is not None:
                _log.warning('Config load failed (%s), using last-known-good', e)
                return self._last_good
            _log.warning('Config load failed (%s), using defaults', e)
            return Settings()
