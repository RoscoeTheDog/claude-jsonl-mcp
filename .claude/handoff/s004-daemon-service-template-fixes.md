# Session Handoff: Daemon Service Template Fixes

**Session ID**: s004
**Date**: 2026-02-03
**Status**: ACTIVE - Template update pending
**Commit**: b111d85

---

## Objective

Update the daemon-service template to incorporate fixes for 7 bugs discovered while debugging the Windows service for claude-jsonl-mcp. These bugs will affect **every project** generated from the template.

---

## Template Bugs (Priority Order)

### BUG 1 - CRITICAL: Missing SERVICE_RUNNING Status Report

**Template file**: `windows_service.py` - `SvcDoRun()` method

**Problem**: `SvcDoRun()` does not call `self.ReportServiceStatus(win32service.SERVICE_RUNNING)`. The Windows Service Control Manager (SCM) requires services to report running status within ~30 seconds. Without this, SCM kills the process with **error 1053** ("The service did not respond to the start or control request in a timely fashion").

**Fix**: Add as the **first line** of `SvcDoRun()`:
```python
def SvcDoRun(self):
    # CRITICAL: Report running status to SCM immediately
    # The SCM expects this within ~30 seconds or it will timeout (error 1053)
    self.ReportServiceStatus(win32service.SERVICE_RUNNING)
    # ... rest of method
```

**Reference**: `windows_service.py:99-101` in the fixed code.

---

### BUG 2 - CRITICAL: Signal Handler Crash in Service Context

**Template file**: `bootstrap.py` - `BootstrapDaemon.__init__()`

**Problem**: `signal.signal(signal.SIGINT, handler)` raises `ValueError: signal only works in main thread of the main interpreter` when running as a Windows service. `pythonservice.exe` runs the service class in a **non-main thread**.

**Fix**: Wrap signal registration in try/except:
```python
try:
    signal.signal(signal.SIGINT, self._signal_handler)
    if sys.platform != 'win32':
        signal.signal(signal.SIGTERM, self._signal_handler)
except ValueError:
    # "signal only works in main thread" - expected when running as Windows service
    logger.debug("Signal handlers not registered (not in main thread)")
```

**Reference**: `bootstrap.py:88-95` in the fixed code.

---

### BUG 3 - CRITICAL: sys.executable Returns pythonservice.exe

**Template file**: `bootstrap.py` - `_start_mcp_server()`

**Problem**: When running via `pythonservice.exe`, `sys.executable` returns the path to `pythonservice.exe`, not `python.exe`. Using `sys.executable` to spawn the MCP server subprocess launches it with the wrong executable. Additionally, `sys.prefix` may point to the parent app directory (e.g., `C:\Users\Admin\AppData\Local\Claude JSONL MCP`) rather than the venv itself (`.../venv`), so naive `sys.prefix / 'Scripts' / 'python.exe'` also fails.

**Fix**: Add `_get_python_executable()` method with multi-candidate search:
```python
def _get_python_executable(self) -> str:
    exe_name = Path(sys.executable).name.lower()
    if exe_name in ('python.exe', 'python', 'python3.exe', 'python3'):
        return sys.executable

    candidates = []
    if sys.platform == 'win32':
        scripts_dir, python_name = 'Scripts', 'python.exe'
    else:
        scripts_dir, python_name = 'bin', 'python'

    # Standard venv layout
    candidates.append(Path(sys.prefix) / scripts_dir / python_name)
    # Parent app dir with venv subdirectory
    candidates.append(Path(sys.prefix) / 'venv' / scripts_dir / python_name)
    # Next to sys.executable
    candidates.append(Path(sys.executable).parent / python_name)

    for candidate in candidates:
        if candidate.exists():
            return str(candidate)

    return sys.executable  # Last resort fallback
```

**Reference**: `bootstrap.py:166-221` in the fixed code.

---

### BUG 4 - CRITICAL: Subprocess Pipe Buffer Deadlock

**Template file**: `bootstrap.py` - `_start_mcp_server()`

**Problem**: The original code uses `stdout=subprocess.PIPE, stderr=subprocess.PIPE` but the daemon **never reads from the pipes**. When the MCP server writes enough output to stderr (uvicorn startup banner, logs), the pipe buffer fills up (typically 64KB on Windows) and the subprocess **blocks permanently**. The MCP server process appears alive but never binds to a port.

**Fix**: Redirect stderr to a file and devnull stdout:
```python
stderr_log = self.log_file.parent / "mcp_server_stderr.log"
self._stderr_file = open(stderr_log, 'w', encoding='utf-8')

self.mcp_process = subprocess.Popen(
    [python_exe, '-m', 'your_package.server'],
    stdout=subprocess.DEVNULL,
    stderr=self._stderr_file,
)
```

Also close the file handle in `_stop_mcp_server()`:
```python
finally:
    self.mcp_process = None
    if hasattr(self, '_stderr_file') and self._stderr_file:
        try:
            self._stderr_file.close()
        except Exception:
            pass
        self._stderr_file = None
```

**Reference**: `bootstrap.py:223-278` in the fixed code.

---

### BUG 5 - HIGH: No File Logging Configured

**Template file**: `bootstrap.py`

**Problem**: The daemon uses `from loguru import logger` but never configures a file handler. All log output goes to stderr only, which is **invisible** when running as a Windows service. There is no way to troubleshoot service issues.

**Fix**: Add `configure_logging()` function:
```python
def configure_logging() -> Path:
    log_dir = get_logs_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "daemon.log"

    logger.remove()
    logger.add(
        log_file,
        rotation="10 MB",
        retention=3,
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level:<8} | {name}:{function}:{line} | {message}",
        level="DEBUG",
        enqueue=False,  # IMPORTANT: enqueue=True causes threading issues in service context
    )

    # Also log to stderr when running interactively
    if sys.stdout is not None and sys.stdout.isatty():
        logger.add(sys.stderr, ...)

    return log_file
```

Call in `BootstrapDaemon.__init__()`:
```python
self.log_file = configure_logging()
logger.info(f"Logging configured, writing to: {self.log_file}")
```

**Key detail**: Use `enqueue=False`. loguru's `enqueue=True` creates a background thread for writes, which may not be scheduled properly in the Windows service thread context.

**Reference**: `bootstrap.py:18-56` in the fixed code.

---

### BUG 6 - HIGH: Log Path Inaccessible for Windows Service

**Template file**: `paths.py` - `get_logs_dir()`

**Problem**: When running as LocalSystem, `LOCALAPPDATA` is set but points to `C:\WINDOWS\system32\config\systemprofile\AppData\Local`. The existing fallback only checks if `LOCALAPPDATA` is set (it is), so the ProgramData fallback is never triggered. Logs are written to a directory that regular users cannot access.

**Fix**: Add `_is_windows_service_context()` detection:
```python
def _is_windows_service_context() -> bool:
    localappdata = os.environ.get('LOCALAPPDATA', '')
    return 'systemprofile' in localappdata.lower()

def get_logs_dir() -> Path:
    if platform == 'windows':
        if not _is_windows_service_context():
            localappdata = os.environ.get('LOCALAPPDATA')
            if localappdata:
                return Path(localappdata) / APP_NAME / 'logs'
        # Fallback for Windows services running as LocalSystem
        programdata = os.environ.get('PROGRAMDATA', 'C:\\ProgramData')
        return Path(programdata) / APP_NAME / 'logs'
```

**Reference**: `paths.py:106-145` in the fixed code.

---

### BUG 7 - MEDIUM: BootstrapDaemon Creation Not Guarded

**Template file**: `windows_service.py` - `SvcDoRun()`

**Problem**: `BootstrapDaemon()` creation is unguarded. If it throws (e.g., due to import errors, missing dependencies, signal handler crash), the exception propagates and the service crashes without any useful error message in the Windows event log.

**Fix**: Wrap in try/except with event log error:
```python
try:
    self.daemon = BootstrapDaemon()
except Exception as e:
    logger.error(f"Failed to create daemon: {e}")
    servicemanager.LogErrorMsg(f"Failed to create daemon: {e}")
    return
```

**Reference**: `windows_service.py:111-117` in the fixed code.

---

## Environment Details (for context)

- `pythonservice.exe` loads Python via `python{VER}.dll` + `python{VER}._pth`
- Service runs as **LocalSystem** by default
- `os.getlogin()` returns `SYSTEM` (not the installing user) when running as LocalSystem
- `sys.prefix` may point to the app directory (parent of venv), not the venv itself
- `sys.executable` is `pythonservice.exe`, not `python.exe`
- `LOCALAPPDATA` is `C:\WINDOWS\system32\config\systemprofile\AppData\Local`
- The service thread is NOT the main thread (signal handlers fail)

## Installer Post-Install Requirements (for template installer)

After installing pywin32 in a venv, `pythonservice.exe` needs:
1. Run `pywin32_postinstall.py -install` from venv Scripts
2. Copy `python{VER}.dll` from base Python to venv root
3. Create `python{VER}._pth` in venv root with paths to stdlib, site-packages, pywin32 subdirs, and app source
4. Set registry Environment variables for the service (PYTHONHOME, PYTHONPATH, PATH, LOCALAPPDATA)

---

## Fixed Code Reference

All fixes are in commit `b111d85` on main branch:
- `src/claude_jsonl_mcp/daemon/bootstrap.py` - Bugs 2, 3, 4, 5
- `src/claude_jsonl_mcp/daemon/windows_service.py` - Bugs 1, 7
- `src/claude_jsonl_mcp/paths.py` - Bug 6
