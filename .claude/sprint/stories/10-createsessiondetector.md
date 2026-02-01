---
id: "10"
title: "Create session detector"
type: feature
status: queued
depends_on: ["2"]
acceptance_criteria:
  - "AC-10.1: daemon/session_detector.py created"
  - "AC-10.2: get_active_sessions() returns list of active user sessions"
  - "AC-10.3: is_user_session_active() checks specific user"
  - "AC-10.4: Works on Windows (query session)"
  - "AC-10.5: Works on macOS (who command)"
  - "AC-10.6: Works on Linux (loginctl/who)"
---

## Description

Implement cross-platform user session detection following snippets/common/session_detector.py pattern. This allows the bootstrap daemon to start/stop the MCP server based on user login state.

## Implementation Notes

**daemon/session_detector.py:**
```python
import subprocess
import sys
import os

def get_active_sessions() -> list[str]:
    """Get list of active user sessions."""
    if sys.platform == "win32":
        return _get_windows_sessions()
    elif sys.platform == "darwin":
        return _get_macos_sessions()
    else:
        return _get_linux_sessions()

def _get_windows_sessions() -> list[str]:
    """Query Windows sessions using 'query session'."""
    try:
        result = subprocess.run(
            ["query", "session"],
            capture_output=True,
            text=True,
        )
        sessions = []
        for line in result.stdout.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "Active":
                sessions.append(parts[0])
        return sessions
    except Exception:
        return [os.getlogin()]

def _get_macos_sessions() -> list[str]:
    """Query macOS sessions using 'who'."""
    result = subprocess.run(["who"], capture_output=True, text=True)
    return list(set(line.split()[0] for line in result.stdout.splitlines()))

def _get_linux_sessions() -> list[str]:
    """Query Linux sessions using loginctl or who."""
    try:
        result = subprocess.run(
            ["loginctl", "list-sessions", "--no-legend"],
            capture_output=True,
            text=True,
        )
        return list(set(line.split()[2] for line in result.stdout.splitlines()))
    except FileNotFoundError:
        return _get_macos_sessions()  # Fallback to who

def is_user_session_active(username: str | None = None) -> bool:
    """Check if specific user has active session."""
    if username is None:
        username = os.getlogin()
    return username in get_active_sessions()
```

## Verification

```bash
uv run python -c "from claude_jsonl_mcp.daemon.session_detector import is_user_session_active; print(is_user_session_active())"
# Should print: True
```
