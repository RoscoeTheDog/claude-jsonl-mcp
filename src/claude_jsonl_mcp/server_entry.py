"""Crash-protected entry point for the MCP server.

This module wraps the import and execution of the server's main logic
in crash protection so that import errors, config failures, and unexpected
exceptions are always logged to a file -- even when stderr is not
available (Windows service context via pythonservice.exe).

All service launchers (dispatcher, ServiceManager, bootstrap) should call:
    python -c "from claude_jsonl_mcp.server_entry import main; main()"

This replaces the previous direct call to claude_jsonl_mcp.server.main()
which could crash silently if the import of claude_jsonl_mcp.server itself
failed (e.g., missing dependency, broken import chain after code change).
"""

import os
import sys
from pathlib import Path
from typing import Optional


APP_NAME = "claude-jsonl-mcp"


def _get_crash_log_path() -> Optional[Path]:
    """Best-effort crash log path using only stdlib (no package imports).

    Works even if the package's paths module fails to import, because it
    uses raw environment variables and platform detection.
    """
    try:
        if sys.platform == "win32":
            localappdata = os.environ.get("LOCALAPPDATA")
            if localappdata:
                log_dir = Path(localappdata) / APP_NAME / "logs"
            else:
                log_dir = Path.home() / "AppData" / "Local" / APP_NAME / "logs"
        elif sys.platform == "darwin":
            log_dir = Path.home() / "Library" / "Logs" / APP_NAME
        else:
            log_dir = Path.home() / ".local" / "state" / APP_NAME / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        return log_dir / "crash.log"
    except Exception:
        return None


def _write_crash(crash_log: Optional[Path], message: str) -> None:
    """Write crash message to log file and stderr (best-effort both)."""
    if crash_log:
        try:
            with open(crash_log, "a", encoding="utf-8") as f:
                from datetime import datetime, timezone
                f.write(f"\n{'=' * 60}\n")
                f.write(f"{datetime.now(timezone.utc).isoformat()} | PID {os.getpid()}\n")
                f.write(message)
        except Exception:
            pass

    if sys.stderr is not None:
        try:
            sys.stderr.write(message)
        except Exception:
            pass


def main() -> None:
    """Crash-protected server entry point.

    Catches ALL exceptions -- including import errors from the server
    module itself -- and logs them to {logs_dir}/crash.log before exiting.

    SystemExit is re-raised so exit codes (e.g., 48 for port conflict)
    propagate correctly to the bootstrap/dispatcher for handling.
    """
    crash_log = _get_crash_log_path()

    try:
        from claude_jsonl_mcp.server import _main_inner
        _main_inner()
    except SystemExit:
        raise  # Let exit codes propagate (e.g., 48 = port conflict)
    except Exception:
        import traceback
        _write_crash(
            crash_log,
            f"[CRASH] {APP_NAME} server (PID {os.getpid()}) crashed\n"
            f"{traceback.format_exc()}\n",
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
