---
id: "8"
title: "Update paths.py for new directory architecture"
type: feature
status: queued
depends_on: []
created_at: "2026-02-02"
---

# Story 8: Update paths.py for new directory architecture

## Description

Update the `src/claude_jsonl_mcp/paths.py` module to support the template v1.9.0 directory architecture:
- System-wide shared directories (Python, uv)
- Per-user virtual environment
- Per-user config, logs, data directories
- Multi-user isolation support

## Current State

Need to examine current `paths.py` implementation and align with template architecture.

## Target Architecture

**Windows:**
```
System-Wide (shared):
  C:\ProgramData\Claude JSONL MCP\python\
  C:\ProgramData\Claude JSONL MCP\uv\
  C:\ProgramData\Claude JSONL MCP\VERSION

Per-User:
  %LOCALAPPDATA%\Claude JSONL MCP\venv\
  %LOCALAPPDATA%\Claude JSONL MCP\config\
  %LOCALAPPDATA%\Claude JSONL MCP\logs\
  %LOCALAPPDATA%\Claude JSONL MCP\data\
```

**macOS:**
```
System-Wide (if --system):
  /Library/Application Support/Claude JSONL MCP/

Per-User:
  ~/Library/Application Support/Claude JSONL MCP/  (config)
  ~/Library/Logs/Claude JSONL MCP/                 (logs)
  ~/.local/share/claude-jsonl-mcp/venv/            (venv)
  ~/.local/share/claude-jsonl-mcp/uv/              (uv)
```

**Linux:**
```
System-Wide (if --system):
  /opt/claude-jsonl-mcp/

Per-User:
  ~/.config/claude-jsonl-mcp/                      (config)
  ~/.local/state/claude-jsonl-mcp/logs/            (logs)
  ~/.local/share/claude-jsonl-mcp/                 (data)
  ~/.local/share/claude-jsonl-mcp/venv/            (venv)
  ~/.local/share/claude-jsonl-mcp/uv/              (uv)
```

## Acceptance Criteria

- [ ] AC-8.1: `paths.py` exports functions for all directory types
- [ ] AC-8.2: `get_shared_dir()` - system-wide directory
- [ ] AC-8.3: `get_shared_python_dir()` - embedded Python location
- [ ] AC-8.4: `get_shared_uv_dir()` - uv binary location
- [ ] AC-8.5: `get_user_dir()` - per-user base directory
- [ ] AC-8.6: `get_venv_dir()` - per-user virtual environment
- [ ] AC-8.7: `get_config_dir()` - per-user config
- [ ] AC-8.8: `get_logs_dir()` - per-user logs
- [ ] AC-8.9: `get_data_dir()` - per-user data
- [ ] AC-8.10: All functions are platform-aware (Windows/macOS/Linux)
- [ ] AC-8.11: XDG compliance on Linux

## Implementation Notes

- Use `os.environ` for environment variables
- Use `pathlib.Path` for path construction
- Follow XDG Base Directory Specification on Linux
- Support `LOCALAPPDATA`, `PROGRAMDATA` on Windows
- Support `~/Library/...` paths on macOS

## Test Plan

1. Unit tests for each path function on all platforms
2. Verify XDG compliance on Linux
3. Verify Windows paths use correct environment variables
