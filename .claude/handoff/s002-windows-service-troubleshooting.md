# Session Handoff: Windows Service Bootstrap Troubleshooting

**Session ID**: s002
**Date**: 2026-02-02
**Status**: ACTIVE - Troubleshooting in progress

---

## Summary

The claude-jsonl-mcp project has been aligned with the daemon-service template v1.9.0. All installer scripts and configurations are updated, but the **Windows Service fails to start** when triggered via services.msc.

---

## What Was Accomplished This Session

### 1. Template Alignment (Complete)
- Added `transport` field to `DaemonConfig` in `config.py`
- Updated `server.py` to use configurable transport from config
- Added `--force` flag to `bootstrap install` CLI command
- Fixed `uninstall.bat` - removed invalid `--force` flag from `bootstrap uninstall`
- Added Claude Code CLI cleanup to both `uninstall.bat` and `uninstall.sh`

### 2. Test Script Created (Complete)
- Created `scripts/test_server.py` - post-installation server test
- Tests: MCP server connectivity, bootstrap service status, log files
- Integrated into `install.bat` and `install.sh`

### 3. Current Issue: Windows Service Won't Start

**Symptoms**:
- Service is installed: `claude-jsonl-mcp-daemon-Admin`
- Service status: STOPPED
- Starting via services.msc throws an error
- MCP server IS running on port 8422 (via `daemon start` command, not the service)

**Service Configuration** (from `sc qc`):
```
BINARY_PATH_NAME: "C:\Users\Admin\AppData\Local\Claude JSONL MCP\venv\pythonservice.exe"
SERVICE_START_NAME: LocalSystem
START_TYPE: DEMAND_START
```

**Registry** (PythonClass key exists and is correct):
```
HKLM\SYSTEM\CurrentControlSet\Services\claude-jsonl-mcp-daemon-Admin\PythonClass
(default) = claude_jsonl_mcp.daemon.windows_service.ClaudeJsonlMcpService
```

**Debug attempt**:
```bash
"C:/Users/Admin/AppData/Local/Claude JSONL MCP/venv/pythonservice.exe" -debug ...
# Output: "PythonService was unable to locate the service manager"
```

---

## Likely Root Cause

The `pythonservice.exe` cannot find the Python DLLs it needs. The DLLs are in:
```
C:\Users\Admin\AppData\Local\Claude JSONL MCP\venv\Lib\site-packages\pywin32_system32\
  - pythoncom313.dll
  - pywintypes313.dll
```

But `pythonservice.exe` is at:
```
C:\Users\Admin\AppData\Local\Claude JSONL MCP\venv\pythonservice.exe
```

The pywin32 post-install script (`pywin32_postinstall.py -install`) should copy these DLLs to a location where `pythonservice.exe` can find them, or register them properly.

---

## Files Modified This Session

| File | Changes |
|------|---------|
| `src/claude_jsonl_mcp/config.py` | Added `transport: str = 'sse'` field |
| `src/claude_jsonl_mcp/server.py` | Uses `settings.daemon.transport` |
| `src/claude_jsonl_mcp/cli/bootstrap.py` | Added `--force` flag to install |
| `scripts/uninstall.bat` | Removed `--force`, added CLI cleanup |
| `scripts/uninstall.sh` | Added CLI cleanup |
| `scripts/install.bat` | Added test_server.py invocation |
| `scripts/install.sh` | Added test_server.py invocation |
| `scripts/test_server.py` | NEW - post-install test script |

---

## Next Steps for Troubleshooting

1. **Run pywin32 post-install properly**:
   ```cmd
   "C:\Users\Admin\AppData\Local\Claude JSONL MCP\venv\Scripts\python.exe" -m pywin32_postinstall -install
   ```
   This should register the DLLs system-wide or copy them appropriately.

2. **Check if DLLs need to be copied**:
   The pythonservice.exe might need pythoncom313.dll and pywintypes313.dll in the same directory or in system PATH.

3. **Alternative: Use Scripts\pythonservice.exe**:
   Check if there's a pythonservice.exe in Scripts/ that's properly configured.

4. **Check Windows Event Viewer**:
   Look in Application log for Python/pywin32 service errors (couldn't query from bash due to shell escaping issues).

5. **Consider alternative service approach**:
   - NSSM (Non-Sucking Service Manager) as wrapper
   - Or fix the pywin32 DLL path issue

---

## Key Commands for Testing

```bash
# Check service status
sc query claude-jsonl-mcp-daemon-Admin

# Check service config
sc qc claude-jsonl-mcp-daemon-Admin

# Check MCP server is running (should be on 8422)
python scripts/test_server.py --skip-logs

# Check what's listening on 8422
netstat -ano | grep 8422

# Try to import service class
"C:/Users/Admin/AppData/Local/Claude JSONL MCP/venv/Scripts/python.exe" -c "from claude_jsonl_mcp.daemon.windows_service import ClaudeJsonlMcpService; print('OK')"
```

---

## Git Status

Multiple files modified but not committed. Run `git status` to see full list.
Key changes ready to commit:
- Template alignment changes
- test_server.py addition
- Uninstall script fixes

---

## Context for Next Agent

The MCP server itself works fine (running on port 8422 via `daemon start`). The issue is specifically with the Windows Service bootstrap mechanism that's supposed to auto-start the server. This is a pywin32/pythonservice.exe configuration issue, not a code logic issue.
