"""Tests for configuration management."""

import json
import socket
import time

import pytest

from claude_jsonl_mcp.config import (
    DEFAULT_PORT,
    ConfigWatcher,
    DaemonConfig,
    ResilientConfigLoader,
    ServerConfig,
    Settings,
    find_available_port,
    generate_default_config,
    get_settings,
    init_config,
    load_config,
    mutate_config,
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
    assert config.startup_grace_seconds == 60
    assert config.backoff_base_seconds == 5
    assert config.backoff_max_seconds == 300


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
    monkeypatch.setenv('CLAUDE_JSONL_MCP_DAEMON__PORT', '9000')

    settings = Settings()

    assert settings.daemon.port == 9000
    # Other values should remain default
    assert settings.daemon.host == '127.0.0.1'
    assert settings.daemon.enabled is True
    assert settings.daemon.log_level == 'DEBUG'


def test_env_var_override_daemon_host(monkeypatch):
    """Test environment variable overrides for daemon host."""
    monkeypatch.setenv('CLAUDE_JSONL_MCP_DAEMON__HOST', '0.0.0.0')

    settings = Settings()

    assert settings.daemon.host == '0.0.0.0'
    assert settings.daemon.port == 8422


def test_env_var_override_daemon_enabled(monkeypatch):
    """Test environment variable overrides for daemon enabled flag."""
    monkeypatch.setenv('CLAUDE_JSONL_MCP_DAEMON__ENABLED', 'false')

    settings = Settings()

    assert settings.daemon.enabled is False


def test_env_var_override_server_timeout(monkeypatch):
    """Test environment variable overrides for server timeout."""
    monkeypatch.setenv('CLAUDE_JSONL_MCP_SERVER__DEFAULT_TIMEOUT_SECONDS', '60.0')

    settings = Settings()

    assert settings.server.default_timeout_seconds == 60.0
    assert settings.server.poll_interval == 0.5


def test_env_var_override_server_poll_interval(monkeypatch):
    """Test environment variable overrides for server poll interval."""
    monkeypatch.setenv('CLAUDE_JSONL_MCP_SERVER__POLL_INTERVAL', '1.0')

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
    monkeypatch.setenv('CLAUDE_JSONL_MCP_DAEMON__PORT', '9000')
    monkeypatch.setenv('CLAUDE_JSONL_MCP_DAEMON__HOST', '0.0.0.0')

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


def test_daemon_config_rejects_empty_host():
    """Test DaemonConfig raises ValueError when host is empty string."""
    with pytest.raises(Exception):
        DaemonConfig(host='')


def test_get_settings_caching():
    """Test get_settings() returns the same instance on repeated calls."""
    from claude_jsonl_mcp import config as config_module
    config_module._settings_cache = None

    s1 = get_settings()
    s2 = get_settings()

    assert s1 is s2


def test_get_settings_force_reload():
    """Test get_settings(_force_reload=True) returns a new instance."""
    from claude_jsonl_mcp import config as config_module
    config_module._settings_cache = None

    s1 = get_settings()
    s2 = get_settings(_force_reload=True)

    assert s1 is not s2
    # Both should be valid Settings instances
    assert isinstance(s1, Settings)
    assert isinstance(s2, Settings)


# ---- AC-5.6: DEFAULT_PORT constant ----

def test_default_port_constant():
    """Test DEFAULT_PORT is 8422."""
    assert DEFAULT_PORT == 8422


# ---- AC-5.1: mutate_config ----

def test_mutate_config_creates_file(tmp_path, monkeypatch):
    """Test mutate_config creates config file if it doesn't exist."""
    config_file = tmp_path / 'config.json'
    monkeypatch.setattr('claude_jsonl_mcp.config.get_config_file_path', lambda: config_file)

    result = mutate_config(daemon_enabled=True)

    assert result == config_file
    assert config_file.exists()
    data = json.loads(config_file.read_text(encoding='utf-8'))
    assert data['daemon']['enabled'] is True


def test_mutate_config_updates_existing(tmp_path, monkeypatch):
    """Test mutate_config updates fields in an existing config file."""
    config_file = tmp_path / 'config.json'
    config_file.write_text(json.dumps({'daemon': {'port': 8422, 'enabled': True}}), encoding='utf-8')
    monkeypatch.setattr('claude_jsonl_mcp.config.get_config_file_path', lambda: config_file)

    mutate_config(daemon_enabled=False)

    data = json.loads(config_file.read_text(encoding='utf-8'))
    assert data['daemon']['enabled'] is False
    assert data['daemon']['port'] == 8422


def test_mutate_config_atomic_write(tmp_path, monkeypatch):
    """Test mutate_config writes atomically (no partial files)."""
    config_file = tmp_path / 'config.json'
    monkeypatch.setattr('claude_jsonl_mcp.config.get_config_file_path', lambda: config_file)

    mutate_config(daemon_enabled=True)

    # Should produce valid JSON with no temp files left behind
    assert config_file.exists()
    tmp_files = list(tmp_path.glob('.config_*.tmp'))
    assert len(tmp_files) == 0
    data = json.loads(config_file.read_text(encoding='utf-8'))
    assert isinstance(data, dict)


def test_mutate_config_with_username(tmp_path, monkeypatch):
    """Test mutate_config routes to per-user config file when username given."""
    user_config = tmp_path / 'user_config.json'
    monkeypatch.setattr(
        'claude_jsonl_mcp.config.get_user_config_file_path',
        lambda u: user_config,
    )

    result = mutate_config(username='alice', daemon_enabled=False)

    assert result == user_config
    assert user_config.exists()
    data = json.loads(user_config.read_text(encoding='utf-8'))
    assert data['daemon']['enabled'] is False


def test_mutate_config_kwargs_nested(tmp_path, monkeypatch):
    """Test mutate_config supports nested field updates via kwargs."""
    config_file = tmp_path / 'config.json'
    monkeypatch.setattr('claude_jsonl_mcp.config.get_config_file_path', lambda: config_file)

    mutate_config(**{'daemon__port': 9000})

    data = json.loads(config_file.read_text(encoding='utf-8'))
    assert data['daemon']['port'] == 9000


# ---- AC-5.2: load_config ----

def test_load_config_default(tmp_path, monkeypatch):
    """Test load_config returns Settings loaded from default path."""
    config_file = tmp_path / 'config.json'
    config_file.write_text(
        json.dumps({'daemon': {'port': 7777}}), encoding='utf-8'
    )
    monkeypatch.setattr('claude_jsonl_mcp.config.get_config_file_path', lambda: config_file)

    settings = load_config()

    assert isinstance(settings, Settings)
    assert settings.daemon.port == 7777


def test_load_config_with_username(tmp_path, monkeypatch):
    """Test load_config with username uses per-user config file."""
    user_config = tmp_path / 'user_config.json'
    user_config.write_text(
        json.dumps({'daemon': {'port': 6666}}), encoding='utf-8'
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.config.get_user_config_file_path',
        lambda u: user_config,
    )

    settings = load_config(username='bob')

    assert isinstance(settings, Settings)
    assert settings.daemon.port == 6666


# ---- AC-5.3: generate_default_config ----

def test_generate_default_config_defaults():
    """Test generate_default_config returns dict with default port."""
    data = generate_default_config()

    assert isinstance(data, dict)
    assert 'daemon' in data
    assert data['daemon']['port'] == DEFAULT_PORT


def test_generate_default_config_custom_port():
    """Test generate_default_config respects custom port argument."""
    data = generate_default_config(port=9999)

    assert data['daemon']['port'] == 9999


def test_generate_default_config_has_help_fields():
    """Test generate_default_config includes _help documentation fields."""
    data = generate_default_config()

    daemon_section = data['daemon']
    assert '_help_daemon_port' in daemon_section
    assert '_help_daemon_enabled' in daemon_section
    assert '_help_daemon_host' in daemon_section


# ---- AC-5.4: find_available_port ----

def test_find_available_port_returns_first_free():
    """Test find_available_port returns a usable port."""
    port = find_available_port()

    assert isinstance(port, int)
    assert DEFAULT_PORT <= port <= 8521


def test_find_available_port_skips_busy(monkeypatch):
    """Test find_available_port skips ports that raise OSError on bind."""
    call_count = 0

    class FakeSocket:
        def __init__(self, *args, **kwargs):
            nonlocal call_count
            call_count += 1
            self._call_count = call_count

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def bind(self, addr):
            if self._call_count == 1:
                raise OSError('busy')
            # Second call succeeds (simulates free port)

    monkeypatch.setattr(socket, 'socket', FakeSocket)

    result = find_available_port(start=19000, end=19010)
    assert result == 19001


def test_find_available_port_raises_when_none_free(monkeypatch):
    """Test find_available_port raises RuntimeError when range exhausted."""
    # Patch socket.socket to always raise OSError on bind
    original_socket = socket.socket

    class AlwaysBusy:
        def __init__(self, *a, **kw):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *a):
            pass
        def bind(self, addr):
            raise OSError('busy')

    monkeypatch.setattr(socket, 'socket', AlwaysBusy)

    with pytest.raises(RuntimeError, match='No available port'):
        find_available_port(start=9000, end=9000)

    monkeypatch.setattr(socket, 'socket', original_socket)


# ---- AC-5.5: init_config ----

def test_init_config_creates_file(tmp_path, monkeypatch):
    """Test init_config creates config file with default content."""
    config_file = tmp_path / 'config.json'
    monkeypatch.setattr('claude_jsonl_mcp.config.get_config_file_path', lambda: config_file)

    result = init_config(port=9001)

    assert result == config_file
    assert config_file.exists()
    data = json.loads(config_file.read_text(encoding='utf-8'))
    assert data['daemon']['port'] == 9001


def test_init_config_force_overwrites(tmp_path, monkeypatch):
    """Test init_config with force=True overwrites existing file."""
    config_file = tmp_path / 'config.json'
    config_file.write_text('{"daemon": {"port": 1234}}', encoding='utf-8')
    monkeypatch.setattr('claude_jsonl_mcp.config.get_config_file_path', lambda: config_file)

    init_config(force=True, port=5678)

    data = json.loads(config_file.read_text(encoding='utf-8'))
    assert data['daemon']['port'] == 5678


def test_init_config_raises_if_exists(tmp_path, monkeypatch):
    """Test init_config raises FileExistsError if file exists and not forced."""
    config_file = tmp_path / 'config.json'
    config_file.write_text('{}', encoding='utf-8')
    monkeypatch.setattr('claude_jsonl_mcp.config.get_config_file_path', lambda: config_file)

    with pytest.raises(FileExistsError):
        init_config(force=False)


# ---- AC-5.7: ConfigWatcher init ----

def test_config_watcher_init_defaults(tmp_path, monkeypatch):
    """Test ConfigWatcher initialises with default config path and debounce."""
    config_file = tmp_path / 'config.json'
    monkeypatch.setattr('claude_jsonl_mcp.config.get_config_file_path', lambda: config_file)

    watcher = ConfigWatcher()

    assert watcher._config_path == config_file
    assert watcher._debounce_seconds == 1.0
    assert watcher._last_mtime is None
    assert watcher._last_check_time == 0.0


def test_config_watcher_init_custom(tmp_path):
    """Test ConfigWatcher accepts custom path and debounce_seconds."""
    custom_path = tmp_path / 'custom.json'

    watcher = ConfigWatcher(config_path=custom_path, debounce_seconds=5.0)

    assert watcher._config_path == custom_path
    assert watcher._debounce_seconds == 5.0


# ---- AC-5.8: ConfigWatcher.check_for_changes ----

def test_check_for_changes_first_call_returns_false(tmp_path, monkeypatch):
    """Test check_for_changes returns False on first call (establishes baseline)."""
    config_file = tmp_path / 'config.json'
    config_file.write_text('{}', encoding='utf-8')

    watcher = ConfigWatcher(config_path=config_file, debounce_seconds=0.0)

    assert watcher.check_for_changes() is False


def test_check_for_changes_debounce_window_returns_false(tmp_path):
    """Test check_for_changes returns False within debounce window."""
    config_file = tmp_path / 'config.json'
    config_file.write_text('{}', encoding='utf-8')

    watcher = ConfigWatcher(config_path=config_file, debounce_seconds=60.0)

    # First call sets baseline
    watcher.check_for_changes()
    # Second call within debounce window
    assert watcher.check_for_changes() is False


def test_check_for_changes_detects_mtime_change(tmp_path, monkeypatch):
    """Test check_for_changes returns True when mtime changes."""
    config_file = tmp_path / 'config.json'
    config_file.write_text('{}', encoding='utf-8')

    watcher = ConfigWatcher(config_path=config_file, debounce_seconds=0.0)

    # First call establishes baseline (always False)
    watcher.check_for_changes()

    # Simulate mtime change by writing new content
    import os
    new_mtime = config_file.stat().st_mtime + 1.0
    os.utime(str(config_file), (new_mtime, new_mtime))

    assert watcher.check_for_changes() is True


def test_check_for_changes_missing_file_returns_false(tmp_path):
    """Test check_for_changes returns False when config file is missing."""
    config_file = tmp_path / 'nonexistent.json'

    watcher = ConfigWatcher(config_path=config_file, debounce_seconds=0.0)

    assert watcher.check_for_changes() is False


# ---- AC-5.9: ResilientConfigLoader ----

def test_resilient_loader_caches_good_config(tmp_path, monkeypatch):
    """Test ResilientConfigLoader caches a successfully loaded config."""
    config_file = tmp_path / 'config.json'
    config_file.write_text(json.dumps({'daemon': {'port': 8500}}), encoding='utf-8')

    loader = ResilientConfigLoader(config_path=config_file)
    settings = loader.load()

    assert settings.daemon.port == 8500
    assert loader._last_good is settings


def test_resilient_loader_returns_cached_on_error(tmp_path):
    """Test ResilientConfigLoader returns last-known-good on load failure."""
    config_file = tmp_path / 'config.json'
    config_file.write_text(json.dumps({'daemon': {'port': 8500}}), encoding='utf-8')

    loader = ResilientConfigLoader(config_path=config_file)
    good = loader.load()
    assert good.daemon.port == 8500

    # Corrupt the file
    config_file.write_text('{ not valid json }', encoding='utf-8')

    fallback = loader.load()
    assert fallback is good


def test_resilient_loader_returns_defaults_when_no_cache(tmp_path):
    """Test ResilientConfigLoader returns Settings() defaults when no cache and file bad."""
    config_file = tmp_path / 'config.json'
    config_file.write_text('{ invalid }', encoding='utf-8')

    loader = ResilientConfigLoader(config_path=config_file)
    settings = loader.load()

    assert isinstance(settings, Settings)
    assert settings.daemon.port == DEFAULT_PORT
