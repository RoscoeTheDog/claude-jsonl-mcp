---
id: "5"
title: "Update uninstall.sh with comprehensive cleanup"
type: feature
status: queued
depends_on: ["3"]
created_at: "2026-02-02"
---

# Story 5: Update uninstall.sh with comprehensive cleanup

## Description

Replace the basic `scripts/uninstall.sh` with the template v1.9.0 version that provides:
- `--force` flag to skip confirmation prompts
- `--all` flag to remove all user data
- `--system` flag to remove system-wide files (requires sudo)
- Platform-specific service removal (launchd/systemd)
- Selective directory removal with prompts

## Source Template

Copy from: `C:\Users\Admin\Documents\GitHub\claude-code-tooling\claude-mcp\daemon-service\resources\snippets\scripts\uninstall.sh`

## Placeholder Substitutions

| Placeholder | Value |
|-------------|-------|
| `[APP_NAME]` | `Claude JSONL MCP` |
| `[APPNAME]` | `CLAUDE_JSONL_MCP` |
| `[appname]` | `claude-jsonl-mcp` |
| `[PACKAGE_NAME]` | `claude_jsonl_mcp` |

## Acceptance Criteria

- [ ] AC-5.1: `scripts/uninstall.sh` updated with template version
- [ ] AC-5.2: `--force`, `--all`, `--system` flags working
- [ ] AC-5.3: Platform detection (macOS/Linux)
- [ ] AC-5.4: macOS launchd plist removal (`launchctl unload`)
- [ ] AC-5.5: Linux systemd service removal (`systemctl --user disable/stop`)
- [ ] AC-5.6: Individual prompts for venv, config, logs, data, uv removal
- [ ] AC-5.7: System-wide files cleanup with sudo
- [ ] AC-5.8: pip package removal option
- [ ] AC-5.9: All placeholders replaced correctly

## Directories Handled

**macOS:**
- Config: `~/Library/Application Support/Claude JSONL MCP/`
- Logs: `~/Library/Logs/Claude JSONL MCP/`
- Venv: `~/.local/share/claude-jsonl-mcp/venv/`
- uv: `~/.local/share/claude-jsonl-mcp/uv/`
- System: `/Library/Application Support/Claude JSONL MCP/`
- Plist: `~/Library/LaunchAgents/com.claude-jsonl-mcp.daemon.plist`

**Linux:**
- Config: `~/.config/claude-jsonl-mcp/`
- Logs: `~/.local/state/claude-jsonl-mcp/logs/`
- Venv: `~/.local/share/claude-jsonl-mcp/venv/`
- uv: `~/.local/share/claude-jsonl-mcp/uv/`
- System: `/opt/claude-jsonl-mcp/`
- Service: `~/.config/systemd/user/claude-jsonl-mcp-daemon.service`

## Test Plan

1. Run `./uninstall.sh --help` - should show usage
2. Run `./uninstall.sh` - should prompt for each directory
3. Run `./uninstall.sh --force --all` - should remove everything without prompts
4. Verify service is removed (launchctl/systemctl)
