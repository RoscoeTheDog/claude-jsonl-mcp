---
id: "3"
title: "Update install.sh with uv support"
type: feature
status: queued
depends_on: ["1"]
created_at: "2026-02-02"
---

# Story 3: Update install.sh with uv support

## Description

Replace the basic `scripts/install.sh` with the template v1.9.0 version that supports:
- uv package manager installation and usage
- `--system` flag for system-wide installation (requires sudo)
- `--no-uv` flag to skip uv and use pip only
- `--force` flag for reinstallation
- Platform detection (macOS vs Linux)
- launchd (macOS) and systemd (Linux) service setup

## Source Template

Copy from: `C:\Users\Admin\Documents\GitHub\claude-code-tooling\claude-mcp\daemon-service\resources\snippets\scripts\install.sh`

## Placeholder Substitutions

| Placeholder | Value |
|-------------|-------|
| `[APP_NAME]` | `Claude JSONL MCP` |
| `[APPNAME]` | `CLAUDE_JSONL_MCP` |
| `[appname]` | `claude-jsonl-mcp` |
| `[PACKAGE_NAME]` | `claude_jsonl_mcp` |
| `[PORT]` | `8422` |

## Acceptance Criteria

- [ ] AC-3.1: `scripts/install.sh` updated with template version
- [ ] AC-3.2: `--system`, `--no-uv`, `--force` flags working
- [ ] AC-3.3: Platform detection (macOS/Linux) working
- [ ] AC-3.4: uv download and installation for correct architecture
- [ ] AC-3.5: Virtual environment creation at correct XDG paths
- [ ] AC-3.6: macOS launchd plist generation and loading
- [ ] AC-3.7: Linux systemd service file generation and enabling
- [ ] AC-3.8: Config initialization via CLI
- [ ] AC-3.9: All placeholders replaced correctly

## Directory Structure

**macOS:**
- Config: `~/Library/Application Support/Claude JSONL MCP/`
- Logs: `~/Library/Logs/Claude JSONL MCP/`
- Venv: `~/.local/share/claude-jsonl-mcp/venv/`
- uv: `~/.local/share/claude-jsonl-mcp/uv/`

**Linux:**
- Config: `~/.config/claude-jsonl-mcp/`
- Logs: `~/.local/state/claude-jsonl-mcp/logs/`
- Venv: `~/.local/share/claude-jsonl-mcp/venv/`
- uv: `~/.local/share/claude-jsonl-mcp/uv/`

## Test Plan

1. Run `./install.sh --help` - should show usage
2. Run `./install.sh` - should install with uv
3. Run `./install.sh --no-uv` - should install with pip only
4. Verify service is running (launchctl or systemctl)
