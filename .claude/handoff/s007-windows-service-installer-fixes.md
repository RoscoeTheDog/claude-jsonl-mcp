# Session 007: Windows Service & Interactive Installer Fixes

**Status**: ACTIVE
**Created**: 2026-02-06 20:10
**Objective**: Fix Windows service startup failures and add interactive installer menu

---

## Completed

- **Interactive Installer Menu**: Added `interactive_menu()` function to `scripts/installer.py` with options:
  1. Install (fresh)
  2. Reinstall (force recreate venv)
  3. Uninstall
  4. Repair (fix service configuration)

- **Repair Mode**: Added `run_repair()` function that reconfigures pythonservice.exe and reinstalls service without full reinstall

- **Uninstall Function**: Added `run_uninstall()` function with options to remove user data and system files

- **Fixed service startup type**: Changed from `customInstallOptions='startup=auto'` (which doesn't work) to `argv=[..., '--startup', 'auto']`

- **Fixed service installation**: Replaced `HandleCommandLine` approach with direct `win32service.CreateService()` API call for more reliable installation and better error messages

- **Fixed PythonClass registry**: Now writes directly to registry using `winreg.CreateKeyEx()` instead of relying on HandleCommandLine

- **Fixed test_server.py service name**: Changed from per-user format `{name}-daemon-{username}` to system-wide `{name}-daemon`

- **Created multiple ._pth files**: Now creates `python312._pth`, `pythonservice._pth`, and `python._pth` for broader compatibility

- **Fixed dispatcher logging permissions**: Added fallback from `%PROGRAMDATA%` to `%LOCALAPPDATA%` when permission denied

- **Fixed asyncio signal handler error**: Changed from `asyncio.run()` to manual event loop creation to avoid "set_wakeup_fd only works in main thread" error

---

## Blocked

- **Service still not starting**: The asyncio fix was just applied but not tested. Need to run repair again to verify the fix works.

---

## Next Steps

1. Run `install.bat` with admin privileges, choose option 4 (Repair) to test the asyncio fix
2. Verify service starts and stays running with `sc query claude-jsonl-mcp-daemon`
3. Run `test_server.py` to verify connectivity
4. Commit all changes with descriptive message
5. Consider adding service recovery options (auto-restart on failure)

---

## Decisions Made

- **System-wide service name**: Use `claude-jsonl-mcp-daemon` without per-user suffix. The service runs as LocalSystem and manages per-user workers internally via the MultiUserDispatcher.

- **Direct win32service API**: Use `win32service.CreateService()` directly instead of `win32serviceutil.HandleCommandLine()` because:
  - HandleCommandLine prints usage and exits with code 1 on errors instead of raising exceptions
  - Direct API gives better error messages (e.g., "Access denied" instead of usage dump)
  - More control over service parameters

- **Multiple ._pth files**: Create all variants because pythonservice.exe behavior may vary by version

- **Manual asyncio event loop**: Windows services run SvcDoRun in a different thread context where signal handlers can't be installed. Using `asyncio.new_event_loop()` + `loop.run_until_complete()` instead of `asyncio.run()` avoids this issue.

- **Logging fallback chain**: `%PROGRAMDATA%` → `%LOCALAPPDATA%` → `%TEMP%` to handle permission issues gracefully

---

## Errors Resolved

| Error | Root Cause | Solution |
|-------|------------|----------|
| `customInstallOptions='startup=auto'` not working | Wrong parameter usage for HandleCommandLine | Use `argv=['...', '--startup', 'auto']` as command-line args |
| Service install prints usage and exits | HandleCommandLine behavior on existing service | Use direct `win32service.CreateService()` API |
| `ModuleNotFoundError: No module named 'servicemanager'` | pythonservice.exe can't find pywin32 modules | Create proper `._pth` files with all required paths |
| `[Errno 13] Permission denied: 'dispatcher.log'` | Existing log file has restricted permissions | Add fallback to LocalAppData when ProgramData fails |
| `set_wakeup_fd only works in main thread` | `asyncio.run()` tries to install signal handlers in non-main thread | Use manual event loop: `asyncio.new_event_loop()` + `loop.run_until_complete()` |
| Test checking wrong service name | test_server.py used legacy per-user naming | Changed to system-wide service name |

---

## Architecture Notes

### Windows Service Execution Flow
```
pythonservice.exe (venv root)
    ├── Reads python312._pth for Python paths
    ├── Reads HKLM\...\Services\{name}\PythonClass for class name
    ├── Loads python312.dll (venv root, copied from uv cache)
    ├── Imports claude_jsonl_mcp.daemon.windows_service.ClaudeJsonlMcpService
    ├── Calls SvcDoRun() in a service thread (NOT main thread)
    │   ├── Reports SERVICE_RUNNING to SCM immediately
    │   ├── Creates MultiUserDispatcher
    │   ├── Runs async loop with manual event loop (no signal handlers)
    │   └── Handles SESSION_CHANGE events for user logon/logoff
    └── pythoncom312.dll + pywintypes312.dll required in venv root
```

### Critical Files in Venv Root
```
C:\Users\Admin\AppData\Local\Claude JSONL MCP\venv\
├── pythonservice.exe      # pywin32 service host
├── python312.dll          # Copied from uv's managed Python
├── pythoncom312.dll       # Copied from pywin32_system32
├── pywintypes312.dll      # Copied from pywin32_system32
├── python312._pth         # Path configuration for Python
├── pythonservice._pth     # Backup path config
└── python._pth            # Backup path config
```

### Registry Configuration
```
HKLM\SYSTEM\CurrentControlSet\Services\claude-jsonl-mcp-daemon\
├── ImagePath = "C:\...\venv\pythonservice.exe"
├── Start = 2 (AUTO_START)
├── ObjectName = "LocalSystem"
└── PythonClass\
    └── (Default) = "claude_jsonl_mcp.daemon.windows_service.ClaudeJsonlMcpService"
```

---

## Context

**Files Modified/Created**:
- `scripts/installer.py` - Added interactive menu, repair mode, uninstall, admin checks
- `scripts/install.bat` - Removed hardcoded `install` command for interactive mode
- `scripts/install.sh` - Removed hardcoded `install` command for interactive mode
- `scripts/test_server.py` - Fixed service name to system-wide format
- `scripts/fix_service.bat` - NEW: Standalone service fix script
- `src/claude_jsonl_mcp/daemon/windows_service.py` - Rewrote install_service(), fixed start_service(), fixed asyncio
- `src/claude_jsonl_mcp/daemon/dispatcher.py` - Added logging fallback chain

**Documentation Referenced**:
- Previous handoffs: s002, s003, s004, s006
- pywin32 documentation for win32service API
- Python asyncio documentation for Windows event loop limitations
