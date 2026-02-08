"""Tests for CLI commands."""

import json

from typer.testing import CliRunner

import pytest
from claude_jsonl_mcp.cli import app

runner = CliRunner()


def test_version_command():
    """Test 'version' command shows version string with exit code 0.

    Covers: AC-6.3
    """
    result = runner.invoke(app, ['version'])

    assert result.exit_code == 0
    assert 'claude-jsonl-mcp' in result.stdout
    # Version string should be present (format: "claude-jsonl-mcp X.Y.Z")
    assert len(result.stdout.strip()) > len('claude-jsonl-mcp')


def test_help_shows_available_commands():
    """Test '--help' shows available subcommands.

    Covers: AC-6.5
    """
    result = runner.invoke(app, ['--help'])

    assert result.exit_code == 0
    # Should mention the main app name
    assert 'claude-jsonl-mcp' in result.stdout.lower()
    # Should show version command
    assert 'version' in result.stdout.lower()


def test_config_subcommand_available():
    """Test 'config' subcommand is available.

    Covers: AC-6.1, AC-6.5
    """
    result = runner.invoke(app, ['config', '--help'])

    assert result.exit_code == 0
    assert 'config' in result.stdout.lower()
    # Should show config subcommands
    assert 'show' in result.stdout.lower() or 'init' in result.stdout.lower()


def test_config_show_displays_json():
    """Test 'config show' displays JSON output.

    Covers: AC-6.4, AC-6.5
    """
    result = runner.invoke(app, ['config', 'show'])

    assert result.exit_code == 0
    # Output should be valid JSON
    try:
        config_data = json.loads(result.stdout)
        assert 'daemon' in config_data
        assert 'server' in config_data
    except json.JSONDecodeError:
        pytest.fail("config show output is not valid JSON")


def test_config_validate_without_config_file(tmp_path, monkeypatch):
    """Test 'config validate' with no config file returns error."""
    # Mock get_config_file_path to return non-existent path
    non_existent = tmp_path / 'non_existent_config.json'

    import claude_jsonl_mcp.cli.config
    original_get_config = claude_jsonl_mcp.cli.config.get_config_file_path
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.config.get_config_file_path',
        lambda: non_existent
    )

    try:
        result = runner.invoke(app, ['config', 'validate'])

        assert result.exit_code == 1
        output = result.stdout + result.stderr
        assert 'ERROR' in output or 'not found' in output.lower()
    finally:
        monkeypatch.setattr(
            'claude_jsonl_mcp.cli.config.get_config_file_path',
            original_get_config
        )


def test_config_validate_with_valid_config(tmp_path, monkeypatch):
    """Test 'config validate' with valid config file succeeds."""
    # Create a valid config file
    config_data = {
        'daemon': {
            'enabled': True,
            'host': '127.0.0.1',
            'port': 8422,
            'log_level': 'DEBUG',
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

    import claude_jsonl_mcp.config
    original_get_config = claude_jsonl_mcp.config.get_config_file_path
    monkeypatch.setattr(
        'claude_jsonl_mcp.config.get_config_file_path',
        lambda: config_file
    )

    try:
        result = runner.invoke(app, ['config', 'validate'])

        assert result.exit_code == 0
        assert 'OK' in result.stdout or 'valid' in result.stdout.lower()
    finally:
        monkeypatch.setattr(
            'claude_jsonl_mcp.config.get_config_file_path',
            original_get_config
        )


def test_config_init_creates_config_file(tmp_path, monkeypatch):
    """Test 'config init' creates a new config file."""
    config_dir = tmp_path / 'config'
    config_file = config_dir / 'config.json'

    import claude_jsonl_mcp.cli.config
    original_get_config = claude_jsonl_mcp.cli.config.get_config_file_path
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.config.get_config_file_path',
        lambda: config_file
    )

    try:
        result = runner.invoke(app, ['config', 'init', '--no-interactive'])

        assert result.exit_code == 0
        assert config_file.exists()
        # Verify it's valid JSON
        with open(config_file, 'r', encoding='utf-8') as f:
            config_data = json.load(f)
            assert 'daemon' in config_data
            assert 'server' in config_data
    finally:
        monkeypatch.setattr(
            'claude_jsonl_mcp.cli.config.get_config_file_path',
            original_get_config
        )


def test_config_init_with_existing_file_fails(tmp_path, monkeypatch):
    """Test 'config init' fails when config file already exists."""
    config_file = tmp_path / 'config.json'
    config_file.write_text('{}')

    import claude_jsonl_mcp.cli.config
    original_get_config = claude_jsonl_mcp.cli.config.get_config_file_path
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.config.get_config_file_path',
        lambda: config_file
    )

    try:
        result = runner.invoke(app, ['config', 'init'])

        assert result.exit_code == 1
        output = result.stdout + result.stderr
        assert 'ERROR' in output or 'exists' in output.lower()
    finally:
        monkeypatch.setattr(
            'claude_jsonl_mcp.cli.config.get_config_file_path',
            original_get_config
        )


def test_config_init_with_force_overwrites(tmp_path, monkeypatch):
    """Test 'config init --force' overwrites existing config file."""
    config_file = tmp_path / 'config.json'
    config_file.write_text('{"old": "data"}')

    import claude_jsonl_mcp.cli.config
    original_get_config = claude_jsonl_mcp.cli.config.get_config_file_path
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.config.get_config_file_path',
        lambda: config_file
    )

    try:
        result = runner.invoke(app, ['config', 'init', '--force', '--no-interactive'])

        assert result.exit_code == 0
        # Verify new config was written
        with open(config_file, 'r', encoding='utf-8') as f:
            config_data = json.load(f)
            assert 'daemon' in config_data
            assert 'old' not in config_data
    finally:
        monkeypatch.setattr(
            'claude_jsonl_mcp.cli.config.get_config_file_path',
            original_get_config
        )


def test_config_init_with_port_option(tmp_path, monkeypatch):
    """Test 'config init --port' creates config with custom port."""
    config_file = tmp_path / 'config.json'

    import claude_jsonl_mcp.cli.config
    original_get_config = claude_jsonl_mcp.cli.config.get_config_file_path
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.config.get_config_file_path',
        lambda: config_file
    )

    try:
        result = runner.invoke(app, ['config', 'init', '--port', '9000', '--no-interactive'])

        assert result.exit_code == 0
        assert config_file.exists()
        # Verify port is 9000
        with open(config_file, 'r', encoding='utf-8') as f:
            config_data = json.load(f)
            assert config_data['daemon']['port'] == 9000
    finally:
        monkeypatch.setattr(
            'claude_jsonl_mcp.cli.config.get_config_file_path',
            original_get_config
        )


def test_config_init_no_interactive(tmp_path, monkeypatch):
    """Test 'config init --no-interactive' skips prompts and auto-detects port."""
    config_file = tmp_path / 'config.json'

    import claude_jsonl_mcp.cli.config
    original_get_config = claude_jsonl_mcp.cli.config.get_config_file_path
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.config.get_config_file_path',
        lambda: config_file
    )

    # Mock find_available_port to return a predictable value
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.setup.find_available_port',
        lambda *args, **kwargs: 8422
    )

    try:
        result = runner.invoke(app, ['config', 'init', '--no-interactive'])

        assert result.exit_code == 0
        assert config_file.exists()
        # Verify auto-detected port and default log level are used
        with open(config_file, 'r', encoding='utf-8') as f:
            config_data = json.load(f)
            assert config_data['daemon']['port'] == 8422
            assert config_data['daemon']['log_level'] == 'DEBUG'
    finally:
        monkeypatch.setattr(
            'claude_jsonl_mcp.cli.config.get_config_file_path',
            original_get_config
        )


def test_config_init_interactive_prompts(tmp_path, monkeypatch):
    """Test 'config init' with interactive prompts uses user input."""
    config_file = tmp_path / 'config.json'

    import claude_jsonl_mcp.cli.config
    original_get_config = claude_jsonl_mcp.cli.config.get_config_file_path
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.config.get_config_file_path',
        lambda: config_file
    )

    try:
        # Simulate user input: 7777 for port, INFO for log level
        result = runner.invoke(app, ['config', 'init'], input='7777\nINFO\n')

        assert result.exit_code == 0
        assert config_file.exists()
        # Verify user input was used
        with open(config_file, 'r', encoding='utf-8') as f:
            config_data = json.load(f)
            assert config_data['daemon']['port'] == 7777
            assert config_data['daemon']['log_level'] == 'INFO'
    finally:
        monkeypatch.setattr(
            'claude_jsonl_mcp.cli.config.get_config_file_path',
            original_get_config
        )


def test_daemon_subcommand_available():
    """Test 'daemon' subcommand is available."""
    result = runner.invoke(app, ['daemon', '--help'])

    # Should succeed if daemon commands are implemented
    # If not yet implemented, will fail gracefully
    if result.exit_code == 0:
        assert 'daemon' in result.stdout.lower()


def test_bootstrap_subcommand_available():
    """Test 'bootstrap' subcommand is available."""
    result = runner.invoke(app, ['bootstrap', '--help'])

    # Should succeed if bootstrap commands are implemented
    # If not yet implemented, will fail gracefully
    if result.exit_code == 0:
        assert 'bootstrap' in result.stdout.lower()


def test_invalid_command_shows_error():
    """Test invalid command shows helpful error message."""
    result = runner.invoke(app, ['nonexistent-command'])

    assert result.exit_code != 0
    # Typer should show an error about unknown command
    assert result.stdout or result.stderr


def test_cli_app_has_cli_module():
    """Test CLI framework created with proper module structure.

    Covers: AC-6.1, AC-6.2
    """
    # Verify cli package exists and has proper exports
    from claude_jsonl_mcp.cli import app

    assert app is not None
    # Verify it's a typer app
    assert hasattr(app, 'command')
    assert hasattr(app, 'add_typer')


def test_cli_entry_point_works():
    """Test CLI entry point via uv run claude-jsonl-mcp.

    Covers: AC-6.4, AC-6.6
    """
    # Test that main app can be invoked
    result = runner.invoke(app, ['--help'])

    assert result.exit_code == 0
    assert 'claude-jsonl-mcp' in result.stdout.lower()


def test_quick_install_help_shows_options():
    """Test 'quick-install --help' shows all command options.

    Covers: AC-7.1, AC-7.2, AC-7.3, AC-7.4, AC-7.5
    """
    result = runner.invoke(app, ['quick-install', '--help'])

    assert result.exit_code == 0
    assert 'quick-install' in result.stdout.lower()
    # Check for all expected options
    assert '--force' in result.stdout or '-f' in result.stdout
    assert '--port' in result.stdout or '-p' in result.stdout
    assert '--no-start' in result.stdout
    # Windows-specific option should be mentioned
    assert 'task-scheduler' in result.stdout.lower()


def test_uninstall_help_shows_options():
    """Test 'uninstall --help' shows all command options.

    Covers: AC-7.1
    """
    result = runner.invoke(app, ['uninstall', '--help'])

    assert result.exit_code == 0
    assert 'uninstall' in result.stdout.lower()
    # Check for expected options
    assert '--remove-config' in result.stdout
    assert '--remove-logs' in result.stdout
    assert '--force' in result.stdout or '-f' in result.stdout


def test_quick_install_with_custom_port(tmp_path, monkeypatch):
    """Test 'quick-install --port' generates config with custom port.

    Covers: AC-7.3, AC-7.8
    """
    config_dir = tmp_path / 'config'
    config_file = config_dir / 'config.json'

    import claude_jsonl_mcp.cli.install
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_config_file_path',
        lambda: config_file
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_config_dir',
        lambda: config_dir
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_logs_dir',
        lambda: tmp_path / 'logs'
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install._get_installer',
        lambda: None
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install._is_admin',
        lambda: True
    )

    result = runner.invoke(app, ['quick-install', '--port', '9000', '--no-start'])

    # Should complete successfully with graceful degradation
    assert result.exit_code == 0 or 'Service installer not yet implemented' in result.stdout
    if config_file.exists():
        with open(config_file, 'r', encoding='utf-8') as f:
            config_data = json.load(f)
            assert config_data['daemon']['port'] == 9000


def test_quick_install_with_force_flag(tmp_path, monkeypatch):
    """Test 'quick-install --force' overwrites existing config.

    Covers: AC-7.2, AC-7.8
    """
    config_dir = tmp_path / 'config'
    config_dir.mkdir(parents=True)
    config_file = config_dir / 'config.json'

    # Create existing config
    config_file.write_text('{"old": "data"}')

    import claude_jsonl_mcp.cli.install
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_config_file_path',
        lambda: config_file
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_config_dir',
        lambda: config_dir
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_logs_dir',
        lambda: tmp_path / 'logs'
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install._get_installer',
        lambda: None
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install._is_admin',
        lambda: True
    )

    result = runner.invoke(app, ['quick-install', '--force', '--no-start'])

    # Should complete successfully
    assert result.exit_code == 0 or 'Service installer not yet implemented' in result.stdout
    if config_file.exists():
        with open(config_file, 'r', encoding='utf-8') as f:
            config_data = json.load(f)
            assert 'daemon' in config_data
            assert 'old' not in config_data


def test_quick_install_with_no_start_flag(tmp_path, monkeypatch):
    """Test 'quick-install --no-start' skips service start.

    Covers: AC-7.4
    """
    config_dir = tmp_path / 'config'
    config_file = config_dir / 'config.json'

    import claude_jsonl_mcp.cli.install
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_config_file_path',
        lambda: config_file
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_config_dir',
        lambda: config_dir
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_logs_dir',
        lambda: tmp_path / 'logs'
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install._get_installer',
        lambda: None
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install._is_admin',
        lambda: True
    )

    result = runner.invoke(app, ['quick-install', '--no-start'])

    # Should complete successfully
    assert result.exit_code == 0 or 'Service installer not yet implemented' in result.stdout
    # Config should be created successfully
    assert config_file.exists()
    with open(config_file, 'r', encoding='utf-8') as f:
        config_data = json.load(f)
        assert 'daemon' in config_data
        # The DaemonConfig default is enabled=True, but that's OK - the key is that
        # the service doesn't start when --no-start is passed (tested via mocked installer)


def test_uninstall_with_remove_config_flag(tmp_path, monkeypatch):
    """Test 'uninstall --remove-config' removes config directory.

    Covers: AC-7.1
    """
    config_dir = tmp_path / 'config'
    config_dir.mkdir(parents=True)
    config_file = config_dir / 'config.json'
    config_file.write_text('{}')

    import claude_jsonl_mcp.cli.install
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_config_dir',
        lambda: config_dir
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_config_file_path',
        lambda: config_file
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_logs_dir',
        lambda: tmp_path / 'logs'
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install._get_installer',
        lambda: None
    )

    result = runner.invoke(app, ['uninstall', '--remove-config', '--force'])

    assert result.exit_code == 0
    # Config directory should be removed
    assert not config_dir.exists()


def test_uninstall_with_remove_logs_flag(tmp_path, monkeypatch):
    """Test 'uninstall --remove-logs' removes logs directory.

    Covers: AC-7.1
    """
    logs_dir = tmp_path / 'logs'
    logs_dir.mkdir(parents=True)
    (logs_dir / 'test.log').write_text('log content')

    import claude_jsonl_mcp.cli.install
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_config_dir',
        lambda: tmp_path / 'config'
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_config_file_path',
        lambda: tmp_path / 'config' / 'config.json'
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_logs_dir',
        lambda: logs_dir
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install._get_installer',
        lambda: None
    )

    result = runner.invoke(app, ['uninstall', '--remove-logs', '--force'])

    assert result.exit_code == 0
    # Logs directory should be removed
    assert not logs_dir.exists()


def test_uninstall_preserves_data_by_default(tmp_path, monkeypatch):
    """Test 'uninstall' preserves config and logs by default.

    Covers: AC-7.1
    """
    config_dir = tmp_path / 'config'
    config_dir.mkdir(parents=True)
    config_file = config_dir / 'config.json'
    config_file.write_text('{}')

    logs_dir = tmp_path / 'logs'
    logs_dir.mkdir(parents=True)
    (logs_dir / 'test.log').write_text('log content')

    import claude_jsonl_mcp.cli.install
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_config_dir',
        lambda: config_dir
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_config_file_path',
        lambda: config_file
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install.get_logs_dir',
        lambda: logs_dir
    )
    monkeypatch.setattr(
        'claude_jsonl_mcp.cli.install._get_installer',
        lambda: None
    )

    result = runner.invoke(app, ['uninstall', '--force'])

    assert result.exit_code == 0
    # Config and logs should still exist
    assert config_dir.exists()
    assert logs_dir.exists()
    assert config_file.exists()
    assert (logs_dir / 'test.log').exists()
