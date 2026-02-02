---
id: "4"
title: "Update uninstall.bat with comprehensive cleanup"
type: feature
status: queued
depends_on: ["2"]
created_at: "2026-02-02"
---

# Story 4: Update uninstall.bat with comprehensive cleanup

## Description

Replace the basic `scripts/uninstall.bat` with the template v1.9.0 version that provides:
- Interactive prompts for selective directory removal
- Separate handling of venv, config, logs, and data directories
- System-wide file cleanup option
- Legacy program files cleanup
- Service stop and uninstallation
- pip package removal option

## Source Template

Copy from: `C:\Users\Admin\Documents\GitHub\claude-code-tooling\claude-mcp\daemon-service\resources\snippets\scripts\uninstall.bat`

## Placeholder Substitutions

| Placeholder | Value |
|-------------|-------|
| `[APP_NAME]` | `Claude JSONL MCP` |
| `[APPNAME]` | `CLAUDE_JSONL_MCP` |
| `[appname]` | `claude-jsonl-mcp` |
| `[PACKAGE_NAME]` | `claude_jsonl_mcp` |

## Acceptance Criteria

- [ ] AC-4.1: `scripts/uninstall.bat` updated with template version
- [ ] AC-4.2: Admin privilege check and elevation working
- [ ] AC-4.3: Confirmation prompt before uninstall
- [ ] AC-4.4: Daemon stop via CLI command
- [ ] AC-4.5: Service stop and uninstall
- [ ] AC-4.6: Individual prompts for venv, config, logs, data removal
- [ ] AC-4.7: Legacy program files cleanup option
- [ ] AC-4.8: System-wide files cleanup option (with warning)
- [ ] AC-4.9: pip package removal option
- [ ] AC-4.10: All placeholders replaced correctly

## Directories Handled

```
System-Wide:
  C:\ProgramData\Claude JSONL MCP\python\
  C:\ProgramData\Claude JSONL MCP\uv\

Per-User:
  %LOCALAPPDATA%\Claude JSONL MCP\venv\
  %LOCALAPPDATA%\Claude JSONL MCP\config\
  %LOCALAPPDATA%\Claude JSONL MCP\logs\
  %LOCALAPPDATA%\Claude JSONL MCP\data\

Legacy:
  %LOCALAPPDATA%\Programs\Claude JSONL MCP\
```

## Test Plan

1. Run uninstall.bat as non-admin - should request elevation
2. Run uninstall.bat, answer 'n' to all prompts - should only remove service
3. Run uninstall.bat, answer 'y' to config removal - should remove config only
4. Verify service is removed after uninstall
