---
id: "12"
title: "Create Windows service infrastructure"
type: feature
status: queued
depends_on: ["11"]
acceptance_criteria:
  - "AC-12.1: daemon/windows_service.py created"
  - "AC-12.2: Service name follows pattern: claude-jsonl-mcp-daemon-{username}"
  - "AC-12.3: Service uses SERVICE_AUTO_START on boot"
  - "AC-12.4: Service runs as LocalSystem or current user"
  - "AC-12.5: Admin elevation handled via UAC prompt"
  - "AC-12.6: Service can be installed, started, stopped, uninstalled"
  - "AC-12.7: Graceful degradation if pywin32 not available"
---

## Description

Implement Windows service using pywin32 following snippets/windows/bootstrap_service.py pattern. Service runs at system startup and manages the bootstrap daemon.

## Implementation Notes

**daemon/windows_service.py:**
```python
import sys
import os

if sys.platform != "win32":
    raise ImportError("Windows service only available on Windows")

try:
    import win32serviceutil
    import win32service
    import win32event
    import servicemanager
except ImportError:
    raise ImportError("pywin32 required: pip install pywin32")

class ClaudeJsonlMcpService(win32serviceutil.ServiceFramework):
    _svc_name_ = f"claude-jsonl-mcp-daemon-{os.getlogin()}"
    _svc_display_name_ = f"Claude JSONL MCP Daemon ({os.getlogin()})"
    _svc_description_ = "Bootstrap daemon for Claude JSONL MCP server"

    def __init__(self, args):
        win32serviceutil.ServiceFramework.__init__(self, args)
        self.stop_event = win32event.CreateEvent(None, 0, 0, None)
        self.daemon = None

    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        win32event.SetEvent(self.stop_event)
        if self.daemon:
            self.daemon.running = False

    def SvcDoRun(self):
        import asyncio
        from .bootstrap import BootstrapDaemon

        self.daemon = BootstrapDaemon()
        asyncio.run(self.daemon.run())

def install_service():
    """Install the Windows service."""
    win32serviceutil.InstallService(
        ClaudeJsonlMcpService._svc_name_,
        ClaudeJsonlMcpService._svc_name_,
        ClaudeJsonlMcpService._svc_display_name_,
    )

def uninstall_service():
    """Uninstall the Windows service."""
    win32serviceutil.RemoveService(ClaudeJsonlMcpService._svc_name_)
```

## Verification

```powershell
# Requires admin
uv run python -c "from claude_jsonl_mcp.daemon.windows_service import ClaudeJsonlMcpService; print(ClaudeJsonlMcpService._svc_name_)"
```
