"""Tests for cross-platform path helpers."""

import sys
from pathlib import Path

from claude_jsonl_mcp.paths import (
    APP_NAME,
    _get_platform,
    get_config_dir,
    get_config_file_path,
    get_data_dir,
    get_install_dir,
    get_logs_dir,
    get_shared_dir,
    get_shared_python_dir,
    get_shared_uv_dir,
    get_user_dir,
    get_user_config_file_path,
    get_user_logs_dir,
    get_venv_dir,
)


def test_get_platform_returns_valid_string():
    """Test _get_platform returns valid platform identifier."""
    platform = _get_platform()

    assert platform in ['windows', 'darwin', 'linux']
    assert isinstance(platform, str)


def test_get_config_dir_returns_path():
    """Test get_config_dir returns a Path object."""
    config_dir = get_config_dir()

    assert isinstance(config_dir, Path)
    assert APP_NAME in str(config_dir)


def test_get_logs_dir_returns_path():
    """Test get_logs_dir returns a Path object."""
    logs_dir = get_logs_dir()

    assert isinstance(logs_dir, Path)
    assert APP_NAME in str(logs_dir)


def test_get_data_dir_returns_path():
    """Test get_data_dir returns a Path object."""
    data_dir = get_data_dir()

    assert isinstance(data_dir, Path)
    assert APP_NAME in str(data_dir)


def test_get_install_dir_returns_path():
    """Test get_install_dir returns a Path object."""
    install_dir = get_install_dir()

    assert isinstance(install_dir, Path)
    assert APP_NAME in str(install_dir)


def test_get_config_file_path_returns_config_json():
    """Test get_config_file_path returns path ending with config.json."""
    config_file = get_config_file_path()

    assert isinstance(config_file, Path)
    assert config_file.name == 'config.json'
    assert APP_NAME in str(config_file)


def test_config_dir_structure_on_windows(monkeypatch):
    """Test config dir structure on Windows platform."""
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setenv('LOCALAPPDATA', 'C:\\Users\\TestUser\\AppData\\Local')

    config_dir = get_config_dir()

    assert isinstance(config_dir, Path)
    expected_parts = ['claude-jsonl-mcp', 'config']
    assert all(part in config_dir.parts for part in expected_parts)


def test_config_dir_fallback_without_env_var(monkeypatch):
    """Test config dir falls back when LOCALAPPDATA is not set on Windows."""
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.delenv('LOCALAPPDATA', raising=False)
    monkeypatch.delenv('PROGRAMFILES', raising=False)

    config_dir = get_config_dir()

    assert isinstance(config_dir, Path)
    assert APP_NAME in str(config_dir)


def test_logs_dir_structure_on_darwin(monkeypatch):
    """Test logs dir structure on macOS (darwin) platform."""
    monkeypatch.setattr(sys, 'platform', 'darwin')

    logs_dir = get_logs_dir()

    assert isinstance(logs_dir, Path)
    # macOS should use ~/Library/Logs/
    expected_parts = ['Library', 'Logs', 'claude-jsonl-mcp']
    path_str = str(logs_dir)
    assert all(part in path_str for part in expected_parts)


def test_data_dir_structure_on_linux(monkeypatch):
    """Test data dir structure on Linux platform."""
    monkeypatch.setattr(sys, 'platform', 'linux')

    data_dir = get_data_dir()

    assert isinstance(data_dir, Path)
    # Linux should use ~/.local/share/
    expected_parts = ['.local', 'share', 'claude-jsonl-mcp']
    path_str = str(data_dir)
    assert all(part in path_str for part in expected_parts)


def test_install_dir_on_windows_with_localappdata(monkeypatch):
    """Test install dir on Windows uses LOCALAPPDATA/Programs."""
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setenv('LOCALAPPDATA', 'C:\\Users\\TestUser\\AppData\\Local')
    monkeypatch.delenv('PROGRAMFILES', raising=False)

    install_dir = get_install_dir()

    assert isinstance(install_dir, Path)
    assert APP_NAME in str(install_dir)
    assert 'Programs' in install_dir.parts


def test_install_dir_on_darwin(monkeypatch):
    """Test install dir on macOS prefers user Applications."""
    monkeypatch.setattr(sys, 'platform', 'darwin')

    install_dir = get_install_dir()

    assert isinstance(install_dir, Path)
    expected_parts = ['Applications', 'claude-jsonl-mcp']
    path_str = str(install_dir)
    assert all(part in path_str for part in expected_parts)


def test_install_dir_on_linux(monkeypatch):
    """Test install dir on Linux uses .local/bin."""
    monkeypatch.setattr(sys, 'platform', 'linux')

    install_dir = get_install_dir()

    assert isinstance(install_dir, Path)
    expected_parts = ['.local', 'bin', 'claude-jsonl-mcp']
    path_str = str(install_dir)
    assert all(part in path_str for part in expected_parts)


def test_all_paths_are_absolute():
    """Test that all path functions return absolute paths."""
    paths = [
        get_config_dir(),
        get_logs_dir(),
        get_data_dir(),
        get_install_dir(),
        get_config_file_path(),
    ]

    for path in paths:
        assert path.is_absolute(), f"Path {path} is not absolute"


def test_config_file_path_parent_is_config_dir():
    """Test that config file path's parent is the config directory."""
    config_file = get_config_file_path()
    config_dir = get_config_dir()

    assert config_file.parent == config_dir


def test_get_shared_dir_returns_path():
    """Test get_shared_dir returns a Path object."""
    shared_dir = get_shared_dir()

    assert isinstance(shared_dir, Path)
    assert shared_dir.is_absolute()


def test_get_shared_python_dir_returns_path():
    """Test get_shared_python_dir returns a Path object."""
    shared_python_dir = get_shared_python_dir()

    assert isinstance(shared_python_dir, Path)
    assert shared_python_dir.is_absolute()
    assert 'python' in str(shared_python_dir)


def test_get_shared_uv_dir_returns_path():
    """Test get_shared_uv_dir returns a Path object."""
    shared_uv_dir = get_shared_uv_dir()

    assert isinstance(shared_uv_dir, Path)
    assert shared_uv_dir.is_absolute()
    assert 'uv' in str(shared_uv_dir)


def test_get_user_dir_returns_path():
    """Test get_user_dir returns a Path object."""
    user_dir = get_user_dir()

    assert isinstance(user_dir, Path)
    assert user_dir.is_absolute()


def test_get_venv_dir_returns_path():
    """Test get_venv_dir returns a Path object."""
    venv_dir = get_venv_dir()

    assert isinstance(venv_dir, Path)
    assert venv_dir.is_absolute()
    assert 'venv' in str(venv_dir)


def test_shared_dir_on_windows(monkeypatch):
    """Test shared dir structure on Windows platform."""
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setenv('PROGRAMDATA', 'C:\\ProgramData')

    shared_dir = get_shared_dir()

    assert isinstance(shared_dir, Path)
    assert APP_NAME in str(shared_dir)
    assert 'ProgramData' in str(shared_dir)


def test_shared_dir_on_darwin(monkeypatch):
    """Test shared dir structure on macOS platform."""
    monkeypatch.setattr(sys, 'platform', 'darwin')

    shared_dir = get_shared_dir()

    assert isinstance(shared_dir, Path)
    assert shared_dir.parts[-1] == APP_NAME
    assert 'Library' in shared_dir.parts
    assert 'Application Support' in shared_dir.parts


def test_shared_dir_on_linux(monkeypatch):
    """Test shared dir structure on Linux platform."""
    monkeypatch.setattr(sys, 'platform', 'linux')

    shared_dir = get_shared_dir()

    assert isinstance(shared_dir, Path)
    assert shared_dir.parts[-1] == APP_NAME
    assert 'opt' in shared_dir.parts


def test_user_dir_on_windows(monkeypatch):
    """Test user dir structure on Windows platform."""
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setenv('LOCALAPPDATA', 'C:\\Users\\TestUser\\AppData\\Local')

    user_dir = get_user_dir()

    assert isinstance(user_dir, Path)
    assert APP_NAME in str(user_dir)


def test_user_dir_on_darwin(monkeypatch):
    """Test user dir structure on macOS platform."""
    monkeypatch.setattr(sys, 'platform', 'darwin')

    user_dir = get_user_dir()

    assert isinstance(user_dir, Path)
    assert user_dir.parts[-1] == APP_NAME
    assert 'Library' in user_dir.parts
    assert 'Application Support' in user_dir.parts


def test_user_dir_on_linux(monkeypatch):
    """Test user dir structure on Linux platform."""
    monkeypatch.setattr(sys, 'platform', 'linux')

    user_dir = get_user_dir()

    assert isinstance(user_dir, Path)
    assert user_dir.parts[-1] == APP_NAME
    assert '.local' in user_dir.parts
    assert 'share' in user_dir.parts


def test_xdg_config_home_respected(monkeypatch):
    """Test that XDG_CONFIG_HOME is respected on Linux."""
    monkeypatch.setattr(sys, 'platform', 'linux')
    monkeypatch.setenv('XDG_CONFIG_HOME', '/custom/config')

    config_dir = get_config_dir()

    assert isinstance(config_dir, Path)
    assert 'custom' in config_dir.parts
    assert 'config' in config_dir.parts
    assert APP_NAME in str(config_dir)


def test_xdg_state_home_respected(monkeypatch):
    """Test that XDG_STATE_HOME is respected on Linux."""
    monkeypatch.setattr(sys, 'platform', 'linux')
    monkeypatch.setenv('XDG_STATE_HOME', '/custom/state')

    logs_dir = get_logs_dir()

    assert isinstance(logs_dir, Path)
    assert 'custom' in logs_dir.parts
    assert 'state' in logs_dir.parts
    assert APP_NAME in str(logs_dir)
    assert 'logs' in str(logs_dir)


def test_xdg_data_home_respected(monkeypatch):
    """Test that XDG_DATA_HOME is respected on Linux."""
    monkeypatch.setattr(sys, 'platform', 'linux')
    monkeypatch.setenv('XDG_DATA_HOME', '/custom/data')

    data_dir = get_data_dir()

    assert isinstance(data_dir, Path)
    assert 'custom' in data_dir.parts
    assert 'data' in data_dir.parts
    assert APP_NAME in str(data_dir)


def test_xdg_fallback_when_not_set(monkeypatch):
    """Test fallback behavior when XDG variables are not set."""
    monkeypatch.setattr(sys, 'platform', 'linux')
    monkeypatch.delenv('XDG_CONFIG_HOME', raising=False)
    monkeypatch.delenv('XDG_STATE_HOME', raising=False)
    monkeypatch.delenv('XDG_DATA_HOME', raising=False)

    config_dir = get_config_dir()
    logs_dir = get_logs_dir()
    data_dir = get_data_dir()

    assert '.config' in config_dir.parts
    assert '.local' in logs_dir.parts
    assert 'state' in logs_dir.parts
    assert '.local' in data_dir.parts
    assert 'share' in data_dir.parts


def test_venv_dir_uses_user_dir(monkeypatch):
    """Test that venv_dir is a subdirectory of user_dir."""
    venv_dir = get_venv_dir()
    user_dir = get_user_dir()

    assert venv_dir.parent == user_dir
    assert venv_dir.name == 'venv'


def test_shared_python_dir_uses_shared_dir(monkeypatch):
    """Test that shared_python_dir is a subdirectory of shared_dir."""
    shared_python_dir = get_shared_python_dir()
    shared_dir = get_shared_dir()

    assert shared_python_dir.parent == shared_dir
    assert shared_python_dir.name == 'python'


def test_all_new_paths_are_absolute():
    """Test that all new path functions return absolute paths."""
    paths = [
        get_shared_dir(),
        get_shared_python_dir(),
        get_shared_uv_dir(),
        get_user_dir(),
        get_venv_dir(),
    ]

    for path in paths:
        assert path.is_absolute(), f"Path {path} is not absolute"


def test_get_user_logs_dir_returns_path(monkeypatch):
    """Test get_user_logs_dir returns correct per-user ProgramData path."""
    monkeypatch.setenv('PROGRAMDATA', 'C:\\ProgramData')

    logs_dir = get_user_logs_dir('alice')

    assert isinstance(logs_dir, Path)
    assert logs_dir.is_absolute()
    assert 'alice' in str(logs_dir)
    assert APP_NAME in str(logs_dir)
    assert 'logs' in str(logs_dir)


def test_get_user_logs_dir_different_users(monkeypatch):
    """Test get_user_logs_dir returns different paths for different users."""
    monkeypatch.setenv('PROGRAMDATA', 'C:\\ProgramData')

    alice_dir = get_user_logs_dir('alice')
    bob_dir = get_user_logs_dir('bob')

    assert alice_dir != bob_dir
    assert 'alice' in str(alice_dir)
    assert 'bob' in str(bob_dir)


def test_get_user_logs_dir_fallback_programdata(monkeypatch):
    """Test get_user_logs_dir falls back to C:\\ProgramData when env not set."""
    monkeypatch.delenv('PROGRAMDATA', raising=False)

    logs_dir = get_user_logs_dir('testuser')

    assert isinstance(logs_dir, Path)
    assert 'ProgramData' in str(logs_dir)
    assert 'testuser' in str(logs_dir)


def test_get_user_config_file_path_structure(monkeypatch):
    """Test get_user_config_file_path constructs correct path structure."""
    monkeypatch.setattr(sys, 'platform', 'win32')

    # Mock _get_user_profile_path to avoid registry lookups
    from unittest.mock import patch
    with patch('claude_jsonl_mcp.paths._get_user_profile_path',
               return_value=Path('C:/Users/testuser')):
        config_path = get_user_config_file_path('testuser')

    assert isinstance(config_path, Path)
    assert config_path.name == 'config.json'
    assert APP_NAME in str(config_path)
    assert 'AppData' in str(config_path)
    assert 'Local' in str(config_path)
    assert 'config' in str(config_path)
