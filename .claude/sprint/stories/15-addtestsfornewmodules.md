---
id: "15"
title: "Add tests for new modules"
type: feature
status: queued
depends_on: ["14"]
---

## Description

Add test coverage for new configuration, paths, and CLI modules. Tests verify the new infrastructure works correctly.

## Acceptance Criteria

- [ ] AC-15.1: tests/test_config.py created with config system tests (P0)
- [ ] AC-15.2: tests/test_paths.py created with path helper tests (P0)
- [ ] AC-15.3: tests/test_cli.py created with CLI command tests (P0)
- [ ] AC-15.4: All new tests pass with pytest (P0)
- [ ] AC-15.5: Test coverage includes default values, env overrides, file loading (P1)
- [ ] AC-15.6: Existing test_get_last_tool_call.py still passes (P1)

## Implementation Notes

**tests/test_config.py:**
```python
import pytest
from claude_jsonl_mcp.config import Settings, DaemonConfig, ServerConfig

def test_default_settings():
    settings = Settings()
    assert settings.daemon.port == 8450
    assert settings.daemon.enabled == True
    assert settings.server.default_timeout_seconds == 30.0

def test_env_override(monkeypatch):
    monkeypatch.setenv("CLAUDE_JSONL_DAEMON__PORT", "9000")
    settings = Settings()
    assert settings.daemon.port == 9000

def test_daemon_config_defaults():
    config = DaemonConfig()
    assert config.host == "127.0.0.1"
    assert config.log_level == "INFO"
```

**tests/test_paths.py:**
```python
import pytest
from claude_jsonl_mcp.paths import get_config_dir, get_logs_dir, get_config_file_path

def test_config_dir_exists():
    path = get_config_dir()
    assert path is not None

def test_config_file_path_ends_with_json():
    path = get_config_file_path()
    assert path.name == "config.json"
```

**tests/test_cli.py:**
```python
from typer.testing import CliRunner
from claude_jsonl_mcp.cli import app

runner = CliRunner()

def test_version():
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert "claude-jsonl-mcp" in result.stdout

def test_help():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "bootstrap" in result.stdout
    assert "daemon" in result.stdout
    assert "config" in result.stdout
```

## Verification

```bash
uv run pytest tests/ -v
```
