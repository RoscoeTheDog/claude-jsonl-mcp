---
id: "11"
title: "Create bootstrap daemon"
type: feature
status: queued
depends_on: ["10", "3"]
acceptance_criteria:
  - "AC-11.1: daemon/bootstrap.py created with BootstrapDaemon class"
  - "AC-11.2: Daemon polls for user session state"
  - "AC-11.3: Daemon watches config file for changes"
  - "AC-11.4: Daemon starts MCP server when session active AND enabled=true"
  - "AC-11.5: Daemon stops MCP server when session inactive OR enabled=false"
  - "AC-11.6: Graceful shutdown on SIGTERM/SIGINT"
  - "AC-11.7: Main loop handles exceptions without crashing"
---

## Description

Implement session-aware bootstrap daemon following BOOTSTRAP.template.md pattern. The daemon monitors user session state and config changes to manage the MCP server lifecycle.

## Implementation Notes

**daemon/bootstrap.py:**
```python
import asyncio
import signal
from pathlib import Path
from loguru import logger

class BootstrapDaemon:
    def __init__(self):
        self.running = False
        self.mcp_process = None
        self._setup_signals()

    def _setup_signals(self):
        signal.signal(signal.SIGTERM, self._handle_signal)
        signal.signal(signal.SIGINT, self._handle_signal)

    def _handle_signal(self, signum, frame):
        logger.info(f"Received signal {signum}, shutting down")
        self.running = False

    async def run(self):
        """Main daemon loop."""
        from .session_detector import is_user_session_active
        from ..config import Settings
        from ..paths import get_config_file_path

        self.running = True
        config_path = get_config_file_path()
        config_mtime = 0

        while self.running:
            try:
                # Check for config changes
                if config_path.exists():
                    mtime = config_path.stat().st_mtime
                    if mtime > config_mtime:
                        config_mtime = mtime
                        settings = Settings()
                        logger.debug("Config reloaded")

                # Determine desired state
                session_active = is_user_session_active()
                should_run = session_active and settings.daemon.enabled

                # Manage MCP server
                if should_run and self.mcp_process is None:
                    self._start_mcp_server()
                elif not should_run and self.mcp_process is not None:
                    self._stop_mcp_server()

                await asyncio.sleep(settings.daemon.session_poll_seconds)

            except Exception as e:
                logger.error(f"Daemon loop error: {e}")
                await asyncio.sleep(5)

        self._stop_mcp_server()

    def _start_mcp_server(self):
        """Start MCP server subprocess."""
        import subprocess
        import sys
        logger.info("Starting MCP server")
        self.mcp_process = subprocess.Popen(
            [sys.executable, "-m", "claude_jsonl_mcp.server"],
        )

    def _stop_mcp_server(self):
        """Stop MCP server subprocess."""
        if self.mcp_process:
            logger.info("Stopping MCP server")
            self.mcp_process.terminate()
            self.mcp_process.wait(timeout=5)
            self.mcp_process = None
```

## Verification

```bash
uv run python -c "from claude_jsonl_mcp.daemon.bootstrap import BootstrapDaemon; d = BootstrapDaemon(); print('OK')"
```
