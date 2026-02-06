# Session Handoff: Windows Service Logging Debug

**Session ID**: s003
**Date**: 2026-02-03
**Status**: ACTIVE - Debugging in progress

---

## Summary

Continuing from s002. The Windows service now **starts and runs successfully** (error 1053 and signal handler issues are fixed). The MCP server responds on port 8422. However, the **daemon log file is not being written by the service process**. When `BootstrapDaemon` is instantiated directly from a shell, logging works correctly.

---

## What Was Accomplished This Session

### 1. Windows Service Startup Fixed (Complete)

Two bugs were fixed to get the service starting:

**a) Missing SERVICE_RUNNING report** (`windows_service.py:103`)
- Added `self.ReportServiceStatus(win32service.SERVICE_RUNNING)` at start of `SvcDoRun()`
- Without this, SCM timed out waiting (error 1053)

**b) Signal handler crash** (`bootstrap.py:45-52`)
- `signal.signal(signal.SIGINT, ...)` throws `ValueError: signal only works in main thread` when running as a Windows service
- Wrapped in try/except, service uses its own shutdown mechanism via `SvcStop()`

### 2. pywin32 DLL Setup (Complete from s002, verified)

Files placed in venv root (`C:\Users\Admin\AppData\Local\Claude JSONL MCP\venv\`):
- `python313.dll` - copied from `C:\python313\`
- `pythoncom313.dll` - copied by `pywin32_postinstall.py`
- `pywintypes313.dll` - copied by `pywin32_postinstall.py`
- `python313._pth` - path config for embedded Python

### 3. python313._pth File Created (Complete)

```
C:\python313\DLLs
C:\python313\Lib
C:\Users\Admin\AppData\Local\Claude JSONL MCP\venv
C:\Users\Admin\AppData\Local\Claude JSONL MCP\venv\Lib\site-packages
C:\Users\Admin\AppData\Local\Claude JSONL MCP\venv\Lib\site-packages\win32
C:\Users\Admin\AppData\Local\Claude JSONL MCP\venv\Lib\site-packages\win32\lib
C:\Users\Admin\AppData\Local\Claude JSONL MCP\venv\Lib\site-packages\Pythonwin
C:\Users\Admin\Documents\GitHub\claude-jsonl-mcp\src
import site
```

### 4. Service Registry Environment Variables (Complete)

Set via `scripts\set_service_env.ps1` (and later `fix_service_env.ps1`) at:
`HKLM\SYSTEM\CurrentControlSet\Services\claude-jsonl-mcp-daemon-Admin\Environment`

- `PYTHONHOME` = `C:\Users\Admin\AppData\Local\Claude JSONL MCP\venv`
- `PYTHONPATH` = semicolon-delimited list of all needed paths
- `PATH` = `...venv;C:\python313;C:\python313\DLLs`
- `LOCALAPPDATA` = `C:\Users\Admin\AppData\Local`

### 5. File Logging Added to BootstrapDaemon (Complete, but not writing from service)

- Added `configure_logging()` function in `bootstrap.py` that:
  - Uses `get_logs_dir()` from `paths.py` to determine log directory
  - Creates directory if needed
  - Adds loguru file handler with 10MB rotation and 3 file retention
  - Uses `enqueue=True` for thread-safe logging
  - Adds stderr handler only when running interactively (tty check)
- Called in `BootstrapDaemon.__init__()`, stores path as `self.log_file`
- **Works when run directly**: `BootstrapDaemon()` from shell writes to `daemon.log`
- **Does NOT write when running as Windows service** - this is the current issue

### 6. test_server.py Fixes (Complete)

- Fixed log directory path mismatch: was using `APP_NAME` ("Claude JSONL MCP") instead of `APPNAME_LOWER` ("claude-jsonl-mcp")
- Changed log file detection to find the **most recent** log file across all known names
- Added `get_log_dirs()` (plural) to check both user and ProgramData locations

### 7. paths.py ProgramData Fallback (Complete)

- Updated `get_logs_dir()` to fall back to `%PROGRAMDATA%\claude-jsonl-mcp\logs` when `LOCALAPPDATA` is not set (for LocalSystem account)

### 8. Python Executable Detection (Complete, but untested in service)

- Added `_get_python_executable()` to `BootstrapDaemon`
- When `sys.executable` is not `python.exe` (e.g., it's `pythonservice.exe`), finds venv Python via `sys.prefix / Scripts / python.exe`
- This was added because the MCP server was spawned with `C:\python313\python.exe` instead of venv Python

### 9. Wrapper Scripts Created (Complete)

- `scripts/test_server.bat` - Windows double-click wrapper
- `scripts/test_server.sh` - Unix/macOS wrapper (also handles MSYS/Git Bash on Windows)

### 10. Ephemeral Troubleshooting Scripts Cleaned (Partially)

Deleted from `scripts/`:
- `check_event_log.ps1`, `check_service_registry.ps1`, `test_embedded_python.py`, `test_pth_paths.py`, `test_service_import.py`, `test_service_run.py`

**Still present** (created during this session, should be deleted when debugging is done):
- `scripts/get_events.ps1`
- `scripts/get_all_events.ps1`
- `scripts/fix_service_env.ps1`
- `scripts/list_python_procs.ps1`

---

## Current Issue: Service Not Writing Logs

### Symptoms

- `BootstrapDaemon` instantiated directly from shell -> writes to `daemon.log` correctly
- `BootstrapDaemon` running via Windows service (`pythonservice.exe`) -> no log entries
- Service starts successfully (event log confirms, no errors)
- MCP server responds on port 8422
- No error messages anywhere

### Key Discovery: Stale MCP Server Process

The MCP server on port 8422 (PID 12316) was started on **2/2/2026 at 8:16:53 PM** from `C:\python313\python.exe`. This is a leftover process from a previous manual `daemon start` command - it was NOT spawned by the Windows service.

When the service restarts, the daemon likely sees port 8422 already in use and either:
1. Skips starting the MCP server (because it checks if `self.mcp_process is None` and it IS None since it's a new daemon instance, but the server might already be running)
2. OR crashes silently during startup

**Wait** - actually, the daemon checks `self.mcp_process is None` (which it is on fresh start) and `should_run` is True, so it WOULD try to spawn a new MCP server. But the old one has port 8422 bound. The new subprocess would fail with a port-in-use error. This error is caught by the try/except in `_start_mcp_server()` which logs it... but logging isn't working. Chicken-and-egg problem.

### Hypothesis: Why Logging Doesn't Work From Service

**Primary hypothesis**: `pythonservice.exe` uses a different Python initialization path than `python.exe`. When it loads Python via `python313.dll` + `python313._pth`, the `sys.prefix` might not be set correctly, which could affect:

1. `get_logs_dir()` → depends on `LOCALAPPDATA` env var → might not be set for LocalSystem even with registry Environment key
2. `loguru` file handler creation → might fail silently if directory can't be created
3. `configure_logging()` runs in `__init__()` which runs before `SvcDoRun()` logs the "starting" message

**Secondary hypothesis**: The `enqueue=True` parameter in loguru creates a background thread for writing. In the Windows service context, this thread might not get scheduled or might be blocked.

**Third hypothesis**: The service Environment registry key might not actually be passed to the process. Windows services have complex environment inheritance rules. The `pythonservice.exe` might not read the `Environment` subkey.

### Suggested Next Steps

1. **Kill the stale MCP server process** (PID 12316 on port 8422) and restart the service to get a clean test:
   ```cmd
   taskkill /PID 12316 /F
   sc stop claude-jsonl-mcp-daemon-Admin
   sc start claude-jsonl-mcp-daemon-Admin
   ```

2. **Add a fallback debug log** in `configure_logging()` that writes to a known location (like the venv directory) using plain file I/O instead of loguru, to verify if the code is even being reached:
   ```python
   # At the very start of configure_logging():
   try:
       debug_file = Path(sys.prefix) / 'debug_service.log'
       with open(debug_file, 'a') as f:
           f.write(f"{datetime.now()} configure_logging called\n")
           f.write(f"LOCALAPPDATA={os.environ.get('LOCALAPPDATA')}\n")
           f.write(f"sys.prefix={sys.prefix}\n")
           f.write(f"sys.executable={sys.executable}\n")
   except:
       pass
   ```

3. **Check if `configure_logging()` is even being called** by checking the debug file above. If it's not being called, the issue is in `__init__` or even earlier (import failure).

4. **Try `enqueue=False`** in the loguru handler to rule out the background thread issue.

5. **Check ProgramData logs**: After killing the stale process and restarting, check both:
   - `C:\Users\Admin\AppData\Local\claude-jsonl-mcp\logs\daemon.log`
   - `C:\ProgramData\claude-jsonl-mcp\logs\daemon.log`
   - `C:\Windows\System32\config\systemprofile\AppData\Local\claude-jsonl-mcp\logs\daemon.log`

---

## Files Modified This Session

| File | Changes |
|------|---------|
| `src/claude_jsonl_mcp/daemon/windows_service.py` | Added `ReportServiceStatus(SERVICE_RUNNING)` in `SvcDoRun()` |
| `src/claude_jsonl_mcp/daemon/bootstrap.py` | Wrapped signal handlers in try/except; added `configure_logging()` function; added `_get_python_executable()` method |
| `src/claude_jsonl_mcp/paths.py` | Added ProgramData fallback in `get_logs_dir()` for LocalSystem |
| `scripts/test_server.py` | Fixed log dir path (APPNAME_LOWER); improved log file detection (most recent across dirs) |
| `scripts/test_server.bat` | NEW - Windows wrapper for test_server.py |
| `scripts/test_server.sh` | NEW - Unix/MSYS wrapper for test_server.py |
| `scripts/get_events.ps1` | NEW (troubleshooting artifact - delete when done) |
| `scripts/get_all_events.ps1` | NEW (troubleshooting artifact - delete when done) |
| `scripts/fix_service_env.ps1` | NEW (troubleshooting artifact - delete when done) |
| `scripts/list_python_procs.ps1` | NEW (troubleshooting artifact - delete when done) |

---

## Key Commands for Testing

```bash
# Check service status
sc query claude-jsonl-mcp-daemon-Admin

# Check service config
sc qc claude-jsonl-mcp-daemon-Admin

# Check what's on port 8422
netstat -ano | grep 8422

# Check MCP connectivity
"C:/Users/Admin/AppData/Local/Claude JSONL MCP/venv/Scripts/python.exe" scripts/test_server.py

# Check event log (run via PowerShell)
powershell.exe -ExecutionPolicy Bypass -File scripts/get_all_events.ps1

# Check daemon log
cat "C:/Users/Admin/AppData/Local/claude-jsonl-mcp/logs/daemon.log"

# Check ProgramData log
cat "C:/ProgramData/claude-jsonl-mcp/logs/daemon.log" 2>/dev/null

# Kill stale MCP server (if needed)
taskkill /PID <pid> /F

# Restart service (requires elevation)
sc stop claude-jsonl-mcp-daemon-Admin
sc start claude-jsonl-mcp-daemon-Admin
```

---

## Git Status

Multiple files modified but not committed. The essential changes (service fixes, logging, wrapper scripts) should be committed once the logging issue is resolved.

---

## Context for Next Agent

The core functionality works - MCP server responds and the Windows service starts. The remaining issue is purely about getting the daemon to write log files when running as a service. The stale MCP server process from a previous manual start may be masking errors. **Kill it first** before continuing to debug.

The service runs as `LocalSystem` account via `pythonservice.exe` which uses an embedded Python loaded from `python313.dll` + `python313._pth`. Environment variables for the service are set in the registry at `HKLM\...\Services\claude-jsonl-mcp-daemon-Admin\Environment` but it's unclear if `pythonservice.exe` actually reads them.

---

## Daemon Service Template Issues (for upstream template update)

The following issues were discovered and patched in this project. They are **bugs in the daemon-service template** and should be fixed in the template so new projects don't hit them.

### 1. CRITICAL: Missing SERVICE_RUNNING Status Report

**Template file**: `windows_service.py` - `SvcDoRun()` method

**Bug**: `SvcDoRun()` does not call `self.ReportServiceStatus(win32service.SERVICE_RUNNING)`. The Windows Service Control Manager requires services to report running status within ~30 seconds, otherwise it kills the process with error 1053.

**Fix**: Add as the first line of `SvcDoRun()`:
```python
def SvcDoRun(self):
    self.ReportServiceStatus(win32service.SERVICE_RUNNING)  # ADD THIS
    # ... rest of method
```

### 2. CRITICAL: Signal Handler Crash in Service Context

**Template file**: `bootstrap.py` - `BootstrapDaemon.__init__()`

**Bug**: `signal.signal(signal.SIGINT, handler)` raises `ValueError: signal only works in main thread of the main interpreter` when running as a Windows service. `pythonservice.exe` runs the service class in a non-main thread.

**Fix**: Wrap signal registration in try/except:
```python
try:
    signal.signal(signal.SIGINT, self._signal_handler)
    if sys.platform != 'win32':
        signal.signal(signal.SIGTERM, self._signal_handler)
except ValueError:
    pass  # Expected when running as Windows service
```

### 3. CRITICAL: sys.executable Returns pythonservice.exe

**Template file**: `bootstrap.py` - `_start_mcp_server()`

**Bug**: When running via `pythonservice.exe`, `sys.executable` returns the path to `pythonservice.exe`, not `python.exe`. Using `sys.executable` to spawn the MCP server subprocess causes it to launch with the wrong executable. Observed behavior: MCP server launched with `C:\python313\python.exe` (system Python) instead of venv Python.

**Fix**: Add a `_get_python_executable()` method that detects when `sys.executable` is not a Python interpreter and falls back to `sys.prefix / Scripts / python.exe` (Windows) or `sys.prefix / bin / python` (Unix):
```python
def _get_python_executable(self) -> str:
    exe_name = Path(sys.executable).name.lower()
    if exe_name in ('python.exe', 'python'):
        return sys.executable
    if sys.platform == 'win32':
        python_exe = Path(sys.prefix) / 'Scripts' / 'python.exe'
    else:
        python_exe = Path(sys.prefix) / 'bin' / 'python'
    if python_exe.exists():
        return str(python_exe)
    return sys.executable
```

### 4. MEDIUM: No File Logging Configured

**Template file**: `bootstrap.py`

**Bug**: The daemon uses `from loguru import logger` but never configures a file handler. All log output goes to stderr only, which is invisible when running as a Windows service. There is no way to troubleshoot service issues without log files.

**Fix**: Add a `configure_logging()` function that:
- Determines log directory using platform-appropriate paths
- Creates the directory if it doesn't exist
- Adds a loguru file handler with rotation and retention
- Called in `BootstrapDaemon.__init__()`

### 5. MEDIUM: Installer Needs pywin32 Post-Install Step

**Template file**: `install.bat` / installer scripts

**Bug**: After installing pywin32 in a venv, `pythonservice.exe` cannot find `pythoncom{VER}.dll` and `pywintypes{VER}.dll`. The service fails to start with "PythonService was unable to locate the service manager" and then "Failed to import encodings module".

**Required post-install steps** (should be added to installer template):
1. Run `pywin32_postinstall.py -install` from the venv's Scripts directory
2. Copy `python{VER}.dll` from base Python to venv root
3. Create `python{VER}._pth` in venv root with paths to: base Python stdlib, venv site-packages, pywin32 subdirs, and the application source
4. Set registry Environment variables for the service (PYTHONHOME, PYTHONPATH, PATH, LOCALAPPDATA)

### 6. LOW: Log Path Inconsistency (APP_NAME vs APP_NAME_DISPLAY)

**Template files**: `paths.py`, `test_server.py`

**Bug**: `paths.py` uses `APP_NAME` (lowercase hyphenated, e.g., `claude-jsonl-mcp`) for config/logs directories, but `APP_NAME_DISPLAY` (with spaces, e.g., `Claude JSONL MCP`) for the user/venv directory. The `test_server.py` was using the display name for logs, causing a path mismatch.

**Fix**: Ensure consistent naming. The template should document which constant to use where, or use a single constant.

### 7. LOW: LocalSystem Account Has No LOCALAPPDATA

**Template file**: `paths.py` - `get_logs_dir()`

**Bug**: When running as a Windows service under LocalSystem, `os.environ.get('LOCALAPPDATA')` returns None or the system profile path. The fallback `Path.home()` resolves to the SYSTEM account's home, not the installing user's home.

**Fix**: Add a fallback to `%PROGRAMDATA%` for system-wide log location:
```python
if platform == 'windows':
    localappdata = os.environ.get('LOCALAPPDATA')
    if localappdata:
        return Path(localappdata) / APP_NAME / 'logs'
    programdata = os.environ.get('PROGRAMDATA', 'C:\\ProgramData')
    return Path(programdata) / APP_NAME / 'logs'
```
