"""Configuration management using pydantic-settings.

This module provides configuration loading from JSON files with environment
variable overrides for daemon and server settings.
"""

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .paths import get_config_file_path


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
    """
    enabled: bool = True
    host: str = '127.0.0.1'
    port: int = 8422
    transport: str = 'sse'
    log_level: str = 'DEBUG'
    config_poll_seconds: int = 3
    session_poll_seconds: int = 3
    wait_for_session: bool = True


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
    Environment variables can override settings using the CLAUDE_JSONL_ prefix
    and __ delimiter for nested fields.

    Examples:
        CLAUDE_JSONL_DAEMON__PORT=9000  # Override daemon port
        CLAUDE_JSONL_SERVER__POLL_INTERVAL=1.0  # Override server poll interval

    Attributes:
        daemon: Daemon-specific configuration
        server: Server-specific configuration
    """

    model_config = SettingsConfigDict(
        env_prefix='CLAUDE_JSONL_',
        env_nested_delimiter='__'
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


def get_settings() -> Settings:
    """Get application settings singleton.

    Returns:
        Configured Settings instance with values from JSON file and env vars
    """
    return Settings()
