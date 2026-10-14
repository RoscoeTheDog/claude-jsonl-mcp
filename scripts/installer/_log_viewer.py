# [TEMPLATE:FILE id=01KR6N6EWWAXM1FGDBZ5PF9379]
"""Log viewing and parsing for the installer UI.

Provides the human-friendly log viewer submenu and all JSONL parsing/
formatting utilities. Uses read-time filtering only — the underlying
JSONL data is never modified (USL philosophy).

IMPORTANT: This file uses ONLY Python stdlib. No third-party imports.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from installer._core import (
    PACKAGE_NAME,
    Colors,
    _resolve_logs_dir,
    print_error,
    print_info,
    print_warn,
)


def _resolve_log_file() -> Optional[Path]:
    """Find the active log file. Returns None if not found."""
    logs_dir = _resolve_logs_dir()
    if logs_dir is None:
        return None
    for name in ["mcp_server.log", "server.log", "daemon.log"]:
        candidate = logs_dir / name
        if candidate.exists():
            return candidate
    return None


def _parse_log_record(line: str) -> Optional[dict]:
    """Parse a JSONL log line into a flat dict for display."""
    line = line.strip()
    if not line or not line.startswith("{"):
        return None
    try:
        data = json.loads(line)
    except json.JSONDecodeError:
        return None

    rec = data.get("record", {})

    # Timestamp
    ts = rec.get("time", {})
    if isinstance(ts, dict):
        ts = ts.get("repr", "")
    # Shorten: "2026-04-09 10:21:33.401032-07:00" -> "10:21:33"
    ts_short = ""
    if isinstance(ts, str) and len(ts) > 19:
        try:
            ts_short = ts[11:19]  # HH:MM:SS
        except (IndexError, ValueError):
            ts_short = str(ts)[:19]
    else:
        ts_short = str(ts)[:19]

    # Level
    level_raw = rec.get("level", {})
    level = level_raw.get("name", "?") if isinstance(level_raw, dict) else str(level_raw)
    level_no = level_raw.get("no", 0) if isinstance(level_raw, dict) else 0

    # Module
    name = rec.get("name", "?")

    # Message
    msg = rec.get("message", "")

    # Exception
    exc = rec.get("exception")

    return {
        "ts": ts_short,
        "ts_full": str(ts),
        "level": level,
        "level_no": level_no,
        "name": name,
        "msg": msg,
        "exception": exc,
    }


def _colorize_level(level: str) -> str:
    """Add ANSI color to a log level string for terminal display."""
    colors = {
        "DEBUG": Colors.DIM,
        "INFO": Colors.GREEN,
        "SUCCESS": Colors.GREEN,
        "WARNING": Colors.YELLOW,
        "ERROR": Colors.RED,
        "CRITICAL": Colors.RED + Colors.BOLD,
    }
    color = colors.get(level, "")
    return f"{color}{level:<8}{Colors.RESET}" if color else f"{level:<8}"


def _format_log_for_human(rec: dict, max_msg_len: int = 120) -> str:
    """Format a parsed log record for human-readable terminal display."""
    ts = rec["ts"]
    level = _colorize_level(rec["level"])
    name = rec["name"]
    msg = rec["msg"]

    # Shorten module path: keep last segment for domain, full for deps
    if name.startswith(f"{PACKAGE_NAME}."):
        name_short = name.split(".")[-1]
    else:
        name_short = name

    # Truncate noisy messages (SSE chunks, raw bytes, long JSON)
    if len(msg) > max_msg_len:
        msg = msg[:max_msg_len] + "..."

    line = f"  {ts} {level} {name_short:<20} {msg}"

    # Append exception summary if present
    exc = rec.get("exception")
    if exc and isinstance(exc, dict):
        exc_type = exc.get("type", "")
        exc_value = exc.get("value", "")
        if exc_type:
            line += f"\n  {'':>9} {Colors.RED}{exc_type}: {exc_value}{Colors.RESET}"

    return line


# Level name -> minimum level_no for filtering
_LEVEL_THRESHOLDS = {
    "DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40,
}


def _read_and_filter_logs(
    log_file: Path,
    min_level: str = "DEBUG",
    domain_only: bool = False,
    tail_count: int = 40,
) -> list:
    """Read log file and return filtered, parsed records."""
    min_level_no = _LEVEL_THRESHOLDS.get(min_level.upper(), 0)
    records = []

    with open(log_file, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            rec = _parse_log_record(line)
            if rec is None:
                continue
            if rec["level_no"] < min_level_no:
                continue
            if domain_only and not rec["name"].startswith(PACKAGE_NAME):
                continue
            records.append(rec)

    # Tail
    if len(records) > tail_count:
        records = records[-tail_count:]

    return records


def run_view_logs() -> int:
    """Interactive log viewer for the setup menu.

    Provides a human-friendly submenu with filter presets designed for
    natural troubleshooting workflow:
    - Quick overview (INFO+, domain only)
    - Errors and warnings only
    - Full debug output
    - All with truncation, coloring, and noise reduction at read time.

    The underlying JSONL data is never modified (USL philosophy).
    """
    log_file = _resolve_log_file()
    if log_file is None:
        print_error("No log file found")
        return 1

    while True:
        print()
        print("  " + "-" * 44)
        print("  View Logs")
        print("  " + "-" * 44)
        print_info(f"Log file: {log_file}")
        print_info(f"Size: {log_file.stat().st_size / 1024:.0f} KB")
        print()
        print(f"    {Colors.BOLD}1{Colors.RESET}) Overview           (INFO+, server only, last 40)")
        print(f"    {Colors.BOLD}2{Colors.RESET}) Errors & Warnings  (WARNING+, all sources, last 30)")
        print(f"    {Colors.BOLD}3{Colors.RESET}) Full Debug          (DEBUG, all sources, last 50)")
        print(f"    {Colors.BOLD}4{Colors.RESET}) Server Debug        (DEBUG, server only, last 50)")
        print(f"    {Colors.BOLD}5{Colors.RESET}) Back")
        print()

        choice = input("  Enter choice (1-5): ").strip()

        if choice == "1":
            records = _read_and_filter_logs(log_file, "INFO", domain_only=True, tail_count=40)
        elif choice == "2":
            records = _read_and_filter_logs(log_file, "WARNING", domain_only=False, tail_count=30)
        elif choice == "3":
            records = _read_and_filter_logs(log_file, "DEBUG", domain_only=False, tail_count=50)
        elif choice == "4":
            records = _read_and_filter_logs(log_file, "DEBUG", domain_only=True, tail_count=50)
        elif choice == "5":
            return 0
        else:
            print(f"  {Colors.RED}Invalid choice. Please enter 1-5.{Colors.RESET}")
            continue

        # Display
        print()
        if not records:
            print_warn("No matching log entries found")
        else:
            print(f"  {Colors.DIM}--- Showing {len(records)} entries ---{Colors.RESET}")
            for rec in records:
                print(_format_log_for_human(rec))
            print(f"  {Colors.DIM}--- End of logs ---{Colors.RESET}")

        print()
        input("  Press Enter to return to log viewer...")
