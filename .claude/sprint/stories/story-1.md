---
id: "1"
title: "Add bootstrap_uv.py utility"
type: feature
status: queued
depends_on: []
created_at: "2026-02-02"
---

# Story 1: Add bootstrap_uv.py utility

## Description

Create a cross-platform uv bootstrap utility that downloads and installs the uv package manager. This is the foundation for all uv-based installation improvements in the template v1.9.0 integration.

The utility should provide:
- Download of uv binaries for Windows/macOS/Linux
- Installation to system-wide or user-specific locations
- Virtual environment creation using uv
- pip install operations via uv (10-100x faster than pip)
- Verification of uv installation

## Source Template

Copy from: `C:\Users\Admin\Documents\GitHub\claude-code-tooling\claude-mcp\daemon-service\resources\snippets\scripts\bootstrap_uv.py`

## Placeholder Substitutions

| Placeholder | Value |
|-------------|-------|
| `[APP_NAME]` | `Claude JSONL MCP` |
| `[APPNAME]` | `CLAUDE_JSONL_MCP` |
| `[appname]` | `claude-jsonl-mcp` |

## Acceptance Criteria

- [ ] AC-1.1: `scripts/bootstrap_uv.py` exists and is executable
- [ ] AC-1.2: Supports Windows (x86_64), macOS (x86_64, arm64), and Linux (x86_64, aarch64)
- [ ] AC-1.3: Implements functions: `get_platform_binary()`, `download_uv()`, `install_uv()`, `create_venv_with_uv()`, `pip_install_with_uv()`, `verify_uv()`, `check_uv_available()`
- [ ] AC-1.4: CLI interface supports `--target`, `--system`, `--force`, `--check`, `--quiet` flags
- [ ] AC-1.5: All placeholders replaced with claude-jsonl-mcp specific values
- [ ] AC-1.6: Default install paths follow template architecture:
  - Windows system: `C:\ProgramData\Claude JSONL MCP\uv\`
  - Windows user: `%LOCALAPPDATA%\Claude JSONL MCP\uv\`
  - macOS/Linux user: `~/.local/share/claude-jsonl-mcp/uv/`

## Implementation Notes

- Use `urllib.request` for downloads (no external dependencies)
- uv releases URL: `https://github.com/astral-sh/uv/releases/latest/download`
- Windows binary: `uv-x86_64-pc-windows-msvc.zip`
- macOS arm64: `uv-aarch64-apple-darwin.tar.gz`
- macOS x86: `uv-x86_64-apple-darwin.tar.gz`
- Linux: `uv-x86_64-unknown-linux-gnu.tar.gz`

## Test Plan

1. Run `python scripts/bootstrap_uv.py --check` - should report uv not found initially
2. Run `python scripts/bootstrap_uv.py` - should download and install uv
3. Run `python scripts/bootstrap_uv.py --check` - should report uv available
4. Verify uv version output
