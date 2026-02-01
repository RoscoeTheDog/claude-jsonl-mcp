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


def test_install_dir_on_windows_with_program_files(monkeypatch):
    """Test install dir on Windows with PROGRAMFILES set."""
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setenv('PROGRAMFILES', 'C:\\Program Files')

    install_dir = get_install_dir()

    assert isinstance(install_dir, Path)
    assert APP_NAME in str(install_dir)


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
