"""claude-jsonl-mcp domain settings, layered on the daemon-service settings snippet.

The snippet (`config/settings.py`) owns the infrastructure sections (`daemon`,
`client_logger`, ...) and the `server` domain slot. This module adds what only this
product reads -- the `otel` section -- by subclassing its Settings, so the snippet
file stays byte-identical to canon outside its adopter regions. The JSON loader in
the snippet keys on `cls.model_fields`, so the subclass picks up `otel` from
config.json with no loader of its own.

Also here: the config-file helpers the CLI uses (`mutate_config`, `load_config`) and
the one-time migration of a pre-8.0.0 config file (`migrate_legacy_config`).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from loguru import logger
from pydantic import BaseModel, Field

from .config.config_watcher import atomic_write_config
from .config.settings import Settings
from .infrastructure.paths import get_config_file_path, get_user_config_file_path


class OtelConfig(BaseModel):
    """Configuration for the OpenTelemetry receiver (Layer 3 liveness).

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


class AppSettings(Settings):
    """Snippet Settings plus the `otel` domain section (top-level key, kept by ruling)."""

    otel: OtelConfig = Field(default_factory=OtelConfig)


_app_settings: AppSettings | None = None


def get_app_settings(*, _force_reload: bool = False) -> AppSettings:
    """Cached AppSettings singleton (the domain twin of config.settings.get_settings)."""
    global _app_settings
    if _app_settings is None or _force_reload:
        _app_settings = AppSettings()
    return _app_settings


def _config_path(username: str | None) -> Path:
    return get_user_config_file_path(username) if username is not None else get_config_file_path()


def _read_json(config_path: Path) -> dict:
    if not config_path.exists():
        return {}
    try:
        data = json.loads(config_path.read_text(encoding='utf-8'))
    except (json.JSONDecodeError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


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
    config_path = _config_path(username)
    data = _read_json(config_path)

    if daemon_enabled is not None:
        data.setdefault('daemon', {})['enabled'] = daemon_enabled

    for key, value in kwargs.items():
        parts = key.split('__')
        target = data
        for part in parts[:-1]:
            target = target.setdefault(part, {})
        target[parts[-1]] = value

    config_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_config(config_path, data)
    return config_path


def load_config(username: str | None = None) -> AppSettings:
    """Load and return a validated AppSettings object.

    Args:
        username: If provided, load from the per-user config file path.
    """
    if username is not None:
        return AppSettings.from_file(get_user_config_file_path(username))
    return AppSettings()


# daemon-service 8.0.0 serves streamable-HTTP only (owner ruling 2026-10-14); the
# snippet's DaemonConfig rejects the old value, so an unmigrated file stops the daemon.
_LEGACY_TRANSPORTS = {'sse': 'streamable-http'}


def migrate_legacy_config(config_path: Path | None = None) -> bool:
    """Rewrite a pre-8.0.0 config file in place. Idempotent.

    Today the only rewrite is `daemon.transport: "sse"` -> `"streamable-http"`.
    Every other key -- including the `_help_*` comment fields -- is left as written.

    Returns:
        True when the file was rewritten.
    """
    config_path = config_path or get_config_file_path()
    data = _read_json(config_path)
    daemon = data.get('daemon')
    if not isinstance(daemon, dict):
        return False
    old = daemon.get('transport')
    if old not in _LEGACY_TRANSPORTS:
        return False
    daemon['transport'] = _LEGACY_TRANSPORTS[old]
    atomic_write_config(config_path, data)
    logger.info(f"Migrated {config_path}: daemon.transport {old!r} -> {daemon['transport']!r}")
    return True


__all__ = [
    'OtelConfig', 'AppSettings', 'get_app_settings',
    'mutate_config', 'load_config', 'migrate_legacy_config',
]
