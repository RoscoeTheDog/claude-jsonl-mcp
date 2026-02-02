---
id: "2"
title: "Update install.bat with uv support"
type: feature
status: queued
depends_on: ["1"]
created_at: "2026-02-02"
---

# Story 2: Update install.bat with uv support

## Description

Replace the basic `scripts/install.bat` with the template v1.9.0 version that supports:
- uv package manager (10-100x faster than pip)
- System-wide Python architecture at `C:\ProgramData\Claude JSONL MCP\`
- Per-user virtual environment at `%LOCALAPPDATA%\Claude JSONL MCP\venv\`
- Bundle mode detection for offline/enterprise deployment
- Automatic pip fallback when uv unavailable

## Source Template

Copy from: `C:\Users\Admin\Documents\GitHub\claude-code-tooling\claude-mcp\daemon-service\resources\snippets\scripts\install.bat`

## Placeholder Substitutions

| Placeholder | Value |
|-------------|-------|
| `[APP_NAME]` | `Claude JSONL MCP` |
| `[APPNAME]` | `CLAUDE_JSONL_MCP` |
| `[appname]` | `claude-jsonl-mcp` |
| `[PACKAGE_NAME]` | `claude_jsonl_mcp` |
| `[PORT]` | `8422` |

## Acceptance Criteria

- [ ] AC-2.1: `scripts/install.bat` updated with template version
- [ ] AC-2.2: Admin privilege check and elevation working
- [ ] AC-2.3: System-wide Python+uv installation to `C:\ProgramData\Claude JSONL MCP\`
- [ ] AC-2.4: Per-user venv creation at `%LOCALAPPDATA%\Claude JSONL MCP\venv\`
- [ ] AC-2.5: uv-based package installation with pip fallback
- [ ] AC-2.6: pywin32 installation for Windows Service support
- [ ] AC-2.7: Config initialization via CLI
- [ ] AC-2.8: Service installation and startup
- [ ] AC-2.9: Bundle mode detection (python/ and uv/ subdirectories)
- [ ] AC-2.10: All placeholders replaced correctly

## Architecture

```
SYSTEM-WIDE (shared, read-only after install):
  C:\ProgramData\Claude JSONL MCP\python\    - Embedded Python 3.12
  C:\ProgramData\Claude JSONL MCP\uv\        - uv package manager

PER-USER (each user's data):
  %LOCALAPPDATA%\Claude JSONL MCP\venv\      - User virtual environment
  %LOCALAPPDATA%\Claude JSONL MCP\config\    - User config
  %LOCALAPPDATA%\Claude JSONL MCP\logs\      - User logs
  %LOCALAPPDATA%\Claude JSONL MCP\data\      - User data
```

## Test Plan

1. Run install.bat as non-admin - should request elevation
2. Run install.bat as admin - should complete full installation
3. Verify uv is installed to system location
4. Verify venv created for current user
5. Verify service starts successfully
