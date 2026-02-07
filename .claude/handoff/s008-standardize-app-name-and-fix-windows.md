# Session 008: Standardize APP_NAME and Fix Windows Service

**Status**: ACTIVE
**Created**: 2026-02-06 21:33
**Objective**: Standardize APP_NAME and fix Windows service pythonservice.exe copy

---

## Completed

- **Removed APP_NAME_DISPLAY constant**: Eliminated the dual naming convention that caused path mismatches
- **Standardized on single APP_NAME**: `APP_NAME = "claude-jsonl-mcp"` (lowercase with dashes) used everywhere
- **Updated all path functions**: `paths.py` now uses consistent naming for all directories
- **Updated all scripts**: `installer.py`, `uninstaller.py`, `bootstrap_uv.py`, `build_installer.py`, `test_server.py`, `configure_claude_code.py`
- **Updated shell scripts**: `test_server.bat`, `test_server.sh`, `fix_service.bat`
- **Updated tests**: `test_paths.py`, `test_bootstrap_uv.py`
- **Fixed pythonservice.exe copy**: Added step to copy `pythonservice.exe` from `site-packages/win32/` to venv root
- **Cleaned up old directories**: Removed all 4 stale directories (~158 MB reclaimed):
  - `C:\Users\Admin\AppData\Local\Claude JSONL MCP\`
  - `C:\ProgramData\Claude JSONL MCP\`
  - `C:\Users\Admin\AppData\Local\claude-jsonl-mcp\`
  - `C:\ProgramData\claude-jsonl-mcp\`
- **Updated handoff s007**: Added root cause analysis and resolution documentation

---

## Blocked

None

---

## Next Steps

1. Run `scripts/install.bat` as Administrator and choose option 4 (Repair) or option 1 (Install)
2. Verify service starts and port 8422 is listening
3. Run `scripts/test_server.py` to verify connectivity
4. Commit all changes with descriptive message

---

## Decisions Made

- **Single APP_NAME convention**: Use `claude-jsonl-mcp` (lowercase with dashes) everywhere instead of having separate `APP_NAME` and `APP_NAME_DISPLAY` constants. This eliminates path mismatches between installer and runtime code.

- **pythonservice.exe copy location**: Copy from `site-packages/win32/pythonservice.exe` to venv root during `_configure_pythonservice()`. Previously assumed it was already there.

---

## Errors Resolved

| Error | Root Cause | Solution |
|-------|------------|----------|
| `Daemon disabled for Admin, skipping` | Path mismatch: installer used "Claude JSONL MCP" (spaces) but dispatcher expected "claude-jsonl-mcp" (lowercase dashes) | Removed APP_NAME_DISPLAY, standardized on single APP_NAME |
| `pythonservice.exe not found` | Installer configured DLLs but didn't copy pythonservice.exe from site-packages/win32/ to venv root | Added copy step in `_configure_pythonservice()` |

---

## Context

**Files Modified/Created**:
- `src/claude_jsonl_mcp/paths.py` - Removed APP_NAME_DISPLAY, updated docstrings
- `src/claude_jsonl_mcp/cli/setup.py` - Updated to use APP_NAME
- `scripts/installer.py` - Removed APP_NAME_DISPLAY, added pythonservice.exe copy
- `scripts/uninstaller.py` - Removed APP_NAME_DISPLAY
- `scripts/bootstrap_uv.py` - Updated paths to use lowercase
- `scripts/build_installer.py` - Removed APPNAME, use APP_NAME
- `scripts/test_server.py` - Removed APPNAME_LOWER
- `scripts/configure_claude_code.py` - Removed APPNAME duplicate
- `scripts/test_server.bat` - Updated paths
- `scripts/test_server.sh` - Updated paths
- `scripts/fix_service.bat` - Updated paths
- `tests/test_paths.py` - Removed APP_NAME_DISPLAY import
- `tests/test_bootstrap_uv.py` - Updated expected paths
- `.claude/handoff/s007-windows-service-installer-fixes.md` - Updated with root cause

**Documentation Referenced**:
- Previous handoffs: s002, s003, s004, s006, s007
