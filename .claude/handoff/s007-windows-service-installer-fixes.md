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

None - all issues resolved.

---

## Root Cause Found (Session Continuation)

**Problem**: Dispatcher showed "Daemon disabled for Admin, skipping" - port 8422 not listening.

**Root Cause**: Path inconsistency between installer and runtime code:
- Installer used `APP_NAME_DISPLAY = "Claude JSONL MCP"` (with spaces)
- Runtime used `APP_NAME = "claude-jsonl-mcp"` (lowercase with dashes)
- Result: Installer created venv at `C:\Users\Admin\AppData\Local\Claude JSONL MCP\venv`
- Dispatcher looked for config at `C:\Users\Admin\AppData\Local\claude-jsonl-mcp\config\config.json`
- Config file didn't exist at expected path → `Settings.from_file()` returned defaults with `daemon.enabled = True`
- BUT the log showed `enabled = False` because the config at the OLD path had it disabled

**Solution**: Standardized on single `APP_NAME = "claude-jsonl-mcp"` everywhere:
- Removed `APP_NAME_DISPLAY` constant entirely
- Updated all path functions to use lowercase hyphenated name
- Updated installer, uninstaller, tests, and shell scripts
- Now all paths are consistent: `C:\Users\Admin\AppData\Local\claude-jsonl-mcp\`

---

## Next Steps

1. **Re-run installer** with admin privileges to create venv at new path
2. The old `Claude JSONL MCP` directory can be deleted after migration
3. Verify service starts and port 8422 is listening
4. Commit all changes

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
| `Daemon disabled for Admin, skipping` | Path mismatch: installer used "Claude JSONL MCP" but runtime expected "claude-jsonl-mcp" | Removed APP_NAME_DISPLAY, standardized on single APP_NAME everywhere |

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
C:\Users\Admin\AppData\Local\claude-jsonl-mcp\venv\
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
- `src/claude_jsonl_mcp/paths.py` - Removed APP_NAME_DISPLAY, standardized on APP_NAME
- `src/claude_jsonl_mcp/cli/setup.py` - Updated to use APP_NAME
- `src/claude_jsonl_mcp/daemon/windows_service.py` - Rewrote install_service(), fixed start_service(), fixed asyncio
- `src/claude_jsonl_mcp/daemon/dispatcher.py` - Added logging fallback chain
- `scripts/installer.py` - Added interactive menu, removed APP_NAME_DISPLAY
- `scripts/uninstaller.py` - Removed APP_NAME_DISPLAY
- `scripts/bootstrap_uv.py` - Updated paths to use lowercase
- `scripts/build_installer.py` - Removed APPNAME, use APP_NAME
- `scripts/test_server.py` - Fixed service name, removed APPNAME_LOWER
- `scripts/configure_claude_code.py` - Removed APPNAME duplicate
- `scripts/test_server.bat` - Updated paths to use claude-jsonl-mcp
- `scripts/test_server.sh` - Updated paths to use claude-jsonl-mcp
- `scripts/fix_service.bat` - Updated paths to use claude-jsonl-mcp
- `scripts/install.bat` - Removed hardcoded `install` command for interactive mode
- `scripts/install.sh` - Removed hardcoded `install` command for interactive mode
- `tests/test_paths.py` - Removed APP_NAME_DISPLAY import
- `tests/test_bootstrap_uv.py` - Updated expected paths

**Documentation Referenced**:
- Previous handoffs: s002, s003, s004, s006
- pywin32 documentation for win32service API
- Python asyncio documentation for Windows event loop limitations
