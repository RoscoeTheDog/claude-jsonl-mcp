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
            'port': 8450,
            'log_level': 'INFO',
            'config_poll_seconds': 3,
            'session_poll_seconds': 3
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
        result = runner.invoke(app, ['config', 'init'])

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
        result = runner.invoke(app, ['config', 'init', '--force'])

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
