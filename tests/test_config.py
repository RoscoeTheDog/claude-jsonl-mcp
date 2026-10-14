"""Tests for the claude-jsonl-mcp domain configuration (claude_jsonl_mcp.app_settings).

Since the daemon-service 8.0.0 adoption the infrastructure config -- DaemonConfig,
ConfigWatcher, ResilientConfigLoader, init_config, generate_default_config,
find_available_port -- is snippet code (config/settings.py, config/config_watcher.py,
config/config_init.py), tested upstream. These tests cover what this repo owns: the
`server` and `otel` sections, the config-file helpers, and the pre-8.0.0 migration.
"""

import json

import pytest
from pydantic import ValidationError

from claude_jsonl_mcp.app_settings import (
    AppSettings,
    OtelConfig,
    get_app_settings,
    load_config,
    migrate_legacy_config,
    mutate_config,
)
from claude_jsonl_mcp.config.settings import ServerConfig
from claude_jsonl_mcp.template_values import DEFAULT_PORT


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    """Point every config-path lookup the domain code makes at one temp file."""
    path = tmp_path / 'config.json'
    monkeypatch.setattr('claude_jsonl_mcp.config.settings.get_config_file_path', lambda: path)
    monkeypatch.setattr('claude_jsonl_mcp.app_settings.get_config_file_path', lambda: path)
    return path


def test_default_port_constant():
    assert DEFAULT_PORT == 8422


def test_server_config_defaults():
    config = ServerConfig()
    assert config.default_timeout_seconds == 30.0
    assert config.poll_interval == 0.5
    assert config.idle_threshold_seconds == 120.0


def test_otel_config_defaults():
    config = OtelConfig()
    assert config.enabled is False
    assert config.receiver_host == '127.0.0.1'
    assert config.receiver_port == 4317
    assert config.protocol == 'grpc'


def test_app_settings_defaults(config_file):
    settings = AppSettings()
    assert settings.daemon.port == 8422
    assert settings.daemon.transport == 'streamable-http'
    assert settings.server.poll_interval == 0.5
    assert settings.otel.enabled is False


def test_json_file_loading_keeps_top_level_sections(config_file):
    """The pre-8.0.0 file shape (server + otel beside daemon) loads unchanged."""
    config_file.write_text(json.dumps({
        'daemon': {'port': 7000, 'host': '192.168.1.1'},
        'server': {'default_timeout_seconds': 45.0, 'poll_interval': 0.25},
        'otel': {'enabled': True, 'receiver_port': 4400},
        '_help_daemon_port': 'comment fields are stripped',
    }), encoding='utf-8')

    settings = AppSettings()

    assert settings.daemon.port == 7000
    assert settings.daemon.host == '192.168.1.1'
    assert settings.server.default_timeout_seconds == 45.0
    assert settings.server.poll_interval == 0.25
    assert settings.otel.enabled is True
    assert settings.otel.receiver_port == 4400


def test_json_file_with_invalid_content_uses_defaults(config_file):
    config_file.write_text('{not json', encoding='utf-8')
    settings = AppSettings()
    assert settings.daemon.port == 8422
    assert settings.otel.enabled is False


def test_env_vars_no_longer_override(config_file, monkeypatch):
    """Env overrides were dropped at the 8.0.0 adoption (owner ruling 2026-10-14)."""
    monkeypatch.setenv('CLAUDE_JSONL_MCP_DAEMON__PORT', '9000')
    assert AppSettings().daemon.port == 8422


def test_legacy_sse_transport_is_rejected(config_file):
    """Why migrate_legacy_config exists: the snippet DaemonConfig refuses "sse"."""
    config_file.write_text(json.dumps({'daemon': {'transport': 'sse'}}), encoding='utf-8')
    with pytest.raises(ValidationError):
        AppSettings()


def test_get_app_settings_caching_and_reload(config_file):
    s1 = get_app_settings()
    assert get_app_settings() is s1
    assert get_app_settings(_force_reload=True) is not s1


def test_mutate_config_creates_file(config_file):
    result = mutate_config(daemon_enabled=True)
    assert result == config_file
    assert json.loads(config_file.read_text(encoding='utf-8'))['daemon']['enabled'] is True


def test_mutate_config_updates_existing_and_keeps_other_keys(config_file):
    config_file.write_text(json.dumps({'daemon': {'enabled': True, 'port': 8422},
                                       'otel': {'enabled': True}}), encoding='utf-8')
    mutate_config(daemon_enabled=False)
    data = json.loads(config_file.read_text(encoding='utf-8'))
    assert data['daemon'] == {'enabled': False, 'port': 8422}
    assert data['otel'] == {'enabled': True}


def test_mutate_config_kwargs_nested(config_file):
    mutate_config(daemon__port=9001, server__poll_interval=1.5)
    data = json.loads(config_file.read_text(encoding='utf-8'))
    assert data['daemon']['port'] == 9001
    assert data['server']['poll_interval'] == 1.5


def test_mutate_config_with_username(tmp_path, monkeypatch):
    user_file = tmp_path / 'bob' / 'config.json'
    monkeypatch.setattr('claude_jsonl_mcp.app_settings.get_user_config_file_path', lambda u: user_file)
    result = mutate_config(username='bob', daemon_enabled=False)
    assert result == user_file
    assert json.loads(user_file.read_text(encoding='utf-8'))['daemon']['enabled'] is False


def test_load_config_default(config_file):
    config_file.write_text(json.dumps({'daemon': {'port': 7777}}), encoding='utf-8')
    settings = load_config()
    assert isinstance(settings, AppSettings)
    assert settings.daemon.port == 7777


def test_load_config_with_username(tmp_path, monkeypatch):
    user_file = tmp_path / 'user_config.json'
    user_file.write_text(json.dumps({'daemon': {'port': 6666}, 'otel': {'enabled': True}}),
                         encoding='utf-8')
    monkeypatch.setattr('claude_jsonl_mcp.app_settings.get_user_config_file_path', lambda u: user_file)
    settings = load_config(username='bob')
    assert settings.daemon.port == 6666
    assert settings.otel.enabled is True


def test_migrate_legacy_config_rewrites_sse(config_file):
    config_file.write_text(json.dumps({
        'daemon': {'transport': 'sse', 'port': 8422, '_help_daemon_port': 'kept'},
        'server': {'poll_interval': 0.5},
    }), encoding='utf-8')

    assert migrate_legacy_config() is True

    data = json.loads(config_file.read_text(encoding='utf-8'))
    assert data['daemon'] == {'transport': 'streamable-http', 'port': 8422,
                              '_help_daemon_port': 'kept'}
    assert data['server'] == {'poll_interval': 0.5}
    assert AppSettings().daemon.transport == 'streamable-http'


def test_migrate_legacy_config_is_idempotent(config_file):
    config_file.write_text(json.dumps({'daemon': {'transport': 'sse'}}), encoding='utf-8')
    assert migrate_legacy_config() is True
    before = config_file.read_bytes()
    assert migrate_legacy_config() is False
    assert config_file.read_bytes() == before


@pytest.mark.parametrize('content', [
    None,                                              # no file
    '{not json',                                       # unreadable
    json.dumps({'daemon': {'transport': 'stdio'}}),    # already current
    json.dumps({'server': {}}),                        # no daemon section
])
def test_migrate_legacy_config_leaves_other_files_alone(config_file, content):
    if content is not None:
        config_file.write_text(content, encoding='utf-8')
    before = config_file.read_bytes() if config_file.exists() else None
    assert migrate_legacy_config() is False
    assert (config_file.read_bytes() if config_file.exists() else None) == before
