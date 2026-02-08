"""Tests for configuration management."""

import json

from claude_jsonl_mcp.config import (
    DaemonConfig,
    ServerConfig,
    Settings,
    get_settings,
)


def test_daemon_config_defaults():
    """Test DaemonConfig has correct default values."""
    config = DaemonConfig()

    assert config.enabled is True
    assert config.host == '127.0.0.1'
    assert config.port == 8422
    assert config.log_level == 'DEBUG'
    assert config.config_poll_seconds == 3
    assert config.session_poll_seconds == 3
    assert config.wait_for_session is True


def test_server_config_defaults():
    """Test ServerConfig has correct default values."""
    config = ServerConfig()

    assert config.default_timeout_seconds == 30.0
    assert config.poll_interval == 0.5


def test_settings_defaults():
    """Test Settings aggregates config classes with correct defaults."""
    settings = Settings()

    # Check daemon defaults
    assert settings.daemon.enabled is True
    assert settings.daemon.host == '127.0.0.1'
    assert settings.daemon.port == 8422
    assert settings.daemon.log_level == 'DEBUG'
    assert settings.daemon.wait_for_session is True

    # Check server defaults
    assert settings.server.default_timeout_seconds == 30.0
    assert settings.server.poll_interval == 0.5


def test_env_var_override_daemon_port(monkeypatch):
    """Test environment variable overrides for daemon port."""
    monkeypatch.setenv('CLAUDE_JSONL_DAEMON__PORT', '9000')

    settings = Settings()

    assert settings.daemon.port == 9000
    # Other values should remain default
    assert settings.daemon.host == '127.0.0.1'
    assert settings.daemon.enabled is True
    assert settings.daemon.log_level == 'DEBUG'


def test_env_var_override_daemon_host(monkeypatch):
    """Test environment variable overrides for daemon host."""
    monkeypatch.setenv('CLAUDE_JSONL_DAEMON__HOST', '0.0.0.0')

    settings = Settings()

    assert settings.daemon.host == '0.0.0.0'
    assert settings.daemon.port == 8422


def test_env_var_override_daemon_enabled(monkeypatch):
    """Test environment variable overrides for daemon enabled flag."""
    monkeypatch.setenv('CLAUDE_JSONL_DAEMON__ENABLED', 'false')

    settings = Settings()

    assert settings.daemon.enabled is False


def test_env_var_override_server_timeout(monkeypatch):
    """Test environment variable overrides for server timeout."""
    monkeypatch.setenv('CLAUDE_JSONL_SERVER__DEFAULT_TIMEOUT_SECONDS', '60.0')

    settings = Settings()

    assert settings.server.default_timeout_seconds == 60.0
    assert settings.server.poll_interval == 0.5


def test_env_var_override_server_poll_interval(monkeypatch):
    """Test environment variable overrides for server poll interval."""
    monkeypatch.setenv('CLAUDE_JSONL_SERVER__POLL_INTERVAL', '1.0')

    settings = Settings()

    assert settings.server.poll_interval == 1.0


def test_json_file_loading(monkeypatch, tmp_path):
    """Test loading configuration from JSON file."""
    # Create a temporary config file
    config_data = {
        'daemon': {
            'enabled': False,
            'host': '192.168.1.1',
            'port': 7000,
            'log_level': 'DEBUG'
        },
        'server': {
            'default_timeout_seconds': 45.0,
            'poll_interval': 0.25
        }
    }

    config_file = tmp_path / 'config.json'
    with open(config_file, 'w', encoding='utf-8') as f:
        json.dump(config_data, f)

    # Mock get_config_file_path to return our temp file
    import claude_jsonl_mcp.config
    original_get_config = claude_jsonl_mcp.config.get_config_file_path
    monkeypatch.setattr(
        'claude_jsonl_mcp.config.get_config_file_path',
        lambda: config_file
    )

    try:
        settings = Settings()

        assert settings.daemon.enabled is False
        assert settings.daemon.host == '192.168.1.1'
        assert settings.daemon.port == 7000
        assert settings.daemon.log_level == 'DEBUG'
        assert settings.server.default_timeout_seconds == 45.0
        assert settings.server.poll_interval == 0.25
    finally:
        monkeypatch.setattr(
            'claude_jsonl_mcp.config.get_config_file_path',
            original_get_config
        )


def test_json_file_with_invalid_content(monkeypatch, tmp_path):
    """Test that invalid JSON file content falls back gracefully."""
    # Create a file with invalid JSON
    config_file = tmp_path / 'config.json'
    with open(config_file, 'w', encoding='utf-8') as f:
        f.write('{ invalid json content }')

    # Mock get_config_file_path to return our temp file
    import claude_jsonl_mcp.config
    original_get_config = claude_jsonl_mcp.config.get_config_file_path
    monkeypatch.setattr(
        'claude_jsonl_mcp.config.get_config_file_path',
        lambda: config_file
    )

    try:
        settings = Settings()

        # Should fall back to defaults
        assert settings.daemon.enabled is True
        assert settings.daemon.host == '127.0.0.1'
        assert settings.daemon.port == 8422
        assert settings.daemon.log_level == 'DEBUG'
        assert settings.server.default_timeout_seconds == 30.0
    finally:
        monkeypatch.setattr(
            'claude_jsonl_mcp.config.get_config_file_path',
            original_get_config
        )


def test_env_vars_override_json_file(monkeypatch, tmp_path):
    """Test that environment variables take precedence over JSON file."""
    # Create a config file with all required fields
    config_data = {
        'daemon': {
            'enabled': True,
            'port': 7000,
            'host': '192.168.1.1',
            'log_level': 'INFO',
            'config_poll_seconds': 3,
            'session_poll_seconds': 3,
            'wait_for_session': True
        },
        'server': {
            'default_timeout_seconds': 30.0,
            'poll_interval': 0.5
        }
    }

    config_file = tmp_path / 'config.json'
    with open(config_file, 'w', encoding='utf-8') as f:
        json.dump(config_data, f)

    # Set environment variables
    monkeypatch.setenv('CLAUDE_JSONL_DAEMON__PORT', '9000')
    monkeypatch.setenv('CLAUDE_JSONL_DAEMON__HOST', '0.0.0.0')

    # Mock get_config_file_path - must patch in config module where Settings uses it
    import claude_jsonl_mcp.config
    original_get_config = claude_jsonl_mcp.config.get_config_file_path
    monkeypatch.setattr(
        'claude_jsonl_mcp.config.get_config_file_path',
        lambda: config_file
    )

    try:
        settings = Settings()

        # Env vars should override JSON file
        assert settings.daemon.port == 9000
        assert settings.daemon.host == '0.0.0.0'
        # Non-overridden values: when env vars override any daemon field,
        # pydantic-settings uses model defaults for other daemon fields
        # (this is expected behavior - the JSON value is not preserved)
        assert settings.daemon.log_level == 'DEBUG'  # Uses new default, not JSON 'INFO'
        assert settings.daemon.config_poll_seconds == 3
    finally:
        monkeypatch.setattr(
            'claude_jsonl_mcp.config.get_config_file_path',
            original_get_config
        )


def test_get_settings_factory():
    """Test get_settings() factory function returns Settings instance."""
    settings = get_settings()

    assert isinstance(settings, Settings)
    assert hasattr(settings, 'daemon')
    assert hasattr(settings, 'server')


def test_daemon_config_custom_values():
    """Test DaemonConfig with custom values."""
    config = DaemonConfig(
        enabled=False,
        host='0.0.0.0',
        port=9999,
        log_level='DEBUG',
        config_poll_seconds=5,
        session_poll_seconds=10,
        wait_for_session=False
    )

    assert config.enabled is False
    assert config.host == '0.0.0.0'
    assert config.port == 9999
    assert config.log_level == 'DEBUG'
    assert config.config_poll_seconds == 5
    assert config.session_poll_seconds == 10
    assert config.wait_for_session is False


def test_server_config_custom_values():
    """Test ServerConfig with custom values."""
    config = ServerConfig(
        default_timeout_seconds=120.0,
        poll_interval=2.0
    )

    assert config.default_timeout_seconds == 120.0
    assert config.poll_interval == 2.0
