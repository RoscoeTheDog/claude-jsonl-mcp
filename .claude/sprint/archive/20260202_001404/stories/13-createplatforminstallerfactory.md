---
id: "13"
title: "Create platform installer factory"
type: feature
status: queued
depends_on: ["12"]
acceptance_criteria:
  - "AC-13.1: daemon/installer.py created with installer factory"
  - "AC-13.2: get_installer() returns platform-appropriate installer"
  - "AC-13.3: WindowsServiceInstaller implements install/uninstall/start/stop/status"
  - "AC-13.4: LaunchdInstaller skeleton for macOS (creates plist)"
  - "AC-13.5: SystemdInstaller skeleton for Linux (creates unit file)"
  - "AC-13.6: All installers implement common InstallerBase interface"
---

## Description

Implement factory pattern for platform-specific service installers following SERVICE.template.md pattern.

## Implementation Notes

**daemon/installer.py:**
```python
import sys
from abc import ABC, abstractmethod
from pathlib import Path

class InstallerBase(ABC):
    @abstractmethod
    def install(self) -> None: ...
    @abstractmethod
    def uninstall(self) -> None: ...
    @abstractmethod
    def start(self) -> None: ...
    @abstractmethod
    def stop(self) -> None: ...
    @abstractmethod
    def status(self) -> str: ...
    @abstractmethod
    def list(self) -> list[str]: ...

class WindowsServiceInstaller(InstallerBase):
    def install(self):
        from .windows_service import install_service
        install_service()

    def uninstall(self):
        from .windows_service import uninstall_service
        uninstall_service()

    def start(self):
        import subprocess
        subprocess.run(["sc", "start", self._service_name()])

    def stop(self):
        import subprocess
        subprocess.run(["sc", "stop", self._service_name()])

    def status(self) -> str:
        import subprocess
        result = subprocess.run(
            ["sc", "query", self._service_name()],
            capture_output=True, text=True
        )
        if "RUNNING" in result.stdout:
            return "running"
        elif "STOPPED" in result.stdout:
            return "stopped"
        return "unknown"

    def list(self) -> list[str]:
        import subprocess
        result = subprocess.run(
            ["sc", "query", "type=", "service", "state=", "all"],
            capture_output=True, text=True
        )
        return [l for l in result.stdout.splitlines() if "claude-jsonl-mcp" in l.lower()]

    def _service_name(self):
        import os
        return f"claude-jsonl-mcp-daemon-{os.getlogin()}"

class LaunchdInstaller(InstallerBase):
    """macOS LaunchAgent installer (skeleton)."""
    # Implementation for macOS plist management

class SystemdInstaller(InstallerBase):
    """Linux systemd --user installer (skeleton)."""
    # Implementation for systemd unit management

def get_installer() -> InstallerBase:
    """Factory function for platform installer."""
    if sys.platform == "win32":
        return WindowsServiceInstaller()
    elif sys.platform == "darwin":
        return LaunchdInstaller()
    else:
        return SystemdInstaller()
```

## Verification

```bash
uv run python -c "from claude_jsonl_mcp.daemon.installer import get_installer; i = get_installer(); print(type(i).__name__)"
```
