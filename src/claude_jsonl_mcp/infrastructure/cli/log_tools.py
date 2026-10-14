# [TEMPLATE:FILE id=01KR6N6EVXRNN5C698ZSZ9YB2A]
"""Log query CLI tools for AI-agent-assisted debugging.

Provides structured queries against the unified JSONL log file produced
by the Unified Structured Logging (USL) architecture. Designed for AI agents to minimize
token cost by querying only the data they need.

Usage (as CLI subcommand):
    APP_NAME logs --level WARNING --tail 50
    APP_NAME logs --request-id abc123
    APP_NAME logs --module httpx --level DEBUG --tail 100
    APP_NAME logs --after "2026-04-09T10:30:00" --before "2026-04-09T10:31:00"
    APP_NAME logs --count-by-module --last 5m
    APP_NAME logs --count-by-level --last 5m
    APP_NAME reveal-buffer export --last 10m        (redacted; --reveal prints raw values)
    APP_NAME reveal-buffer rescan                   (what the current rules catch that
                                                     the redaction at write time missed)

Usage (standalone):
    python -m PACKAGE_NAME.infrastructure.cli.log_tools --level WARNING --tail 50

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from ...template_values import APP_NAME



def _get_default_log_path() -> Path:
    """Get the default log file path using platform paths."""
    try:
        from ..paths import get_logs_dir
        return get_logs_dir() / "mcp_server.log"
    except Exception:
        # Fallback: try common locations (works before package is installed)
        import os
        if sys.platform == "win32":
            base = Path(os.environ.get("LOCALAPPDATA", "")) / APP_NAME / "logs"
        elif sys.platform == "darwin":
            base = Path.home() / "Library" / "Logs" / APP_NAME
        else:
            base = Path.home() / ".local" / "state" / APP_NAME / "logs"
        for name in ("mcp_server.log", "server.log", "daemon.log"):
            candidate = base / name
            if candidate.exists():
                return candidate
        return base / "server.log"


def _parse_timestamp(ts_str: str) -> Optional[datetime]:
    """Parse ISO timestamp from JSONL record."""
    try:
        if isinstance(ts_str, (int, float)):
            return datetime.fromtimestamp(ts_str, tz=timezone.utc)
        ts_str = ts_str.replace("Z", "+00:00")
        return datetime.fromisoformat(ts_str)
    except (ValueError, TypeError):
        return None


def _parse_duration(duration_str: str) -> timedelta:
    """Parse a duration string like '5m', '1h', '30s' into timedelta."""
    unit = duration_str[-1].lower()
    value = int(duration_str[:-1])
    if unit == "s":
        return timedelta(seconds=value)
    elif unit == "m":
        return timedelta(minutes=value)
    elif unit == "h":
        return timedelta(hours=value)
    elif unit == "d":
        return timedelta(days=value)
    else:
        raise ValueError(f"Unknown duration unit: {unit}. Use s/m/h/d.")


def _parse_record(line: str) -> Optional[dict[str, Any]]:
    """Parse a JSONL log line into a normalized dict.

    Loguru's serialize=True format wraps the record in a
    {"text": ..., "record": {...}} envelope.
    """
    try:
        data = json.loads(line)
    except json.JSONDecodeError:
        return None

    record = data.get("record", data)

    time_val = record.get("time", {})
    if isinstance(time_val, dict):
        ts = time_val.get("repr") or time_val.get("timestamp")
    else:
        ts = time_val

    level_val = record.get("level", {})
    if isinstance(level_val, dict):
        level_name = level_val.get("name", "UNKNOWN")
        level_no = level_val.get("no", 0)
    else:
        level_name = str(level_val)
        level_no = 0

    module = record.get("name", "unknown")
    message = record.get("message", "")
    extra = record.get("extra", {})

    return {
        "timestamp": ts,
        "level": level_name,
        "level_no": level_no,
        "module": module,
        "function": record.get("function", ""),
        "line": record.get("line", 0),
        "message": message,
        "request_id": extra.get("request_id", ""),
        "extra": extra,
        "exception": record.get("exception"),
    }


_LEVEL_MAP = {
    "TRACE": 5, "DEBUG": 10, "INFO": 20, "SUCCESS": 25,
    "WARNING": 30, "ERROR": 40, "CRITICAL": 50,
}


def query_logs(
    log_file: Path,
    level: Optional[str] = None,
    module: Optional[str] = None,
    request_id: Optional[str] = None,
    after: Optional[datetime] = None,
    before: Optional[datetime] = None,
    around: Optional[datetime] = None,
    window: Optional[timedelta] = None,
    tail: Optional[int] = None,
    count_by_module: bool = False,
    count_by_level: bool = False,
    last: Optional[timedelta] = None,
    output_format: str = "text",
) -> list[dict[str, Any]] | dict[str, int]:
    """Query the unified JSONL log file with filters.

    Returns filtered records as a list of dicts, or aggregation counts.
    """
    if not log_file.exists():
        return [] if not (count_by_module or count_by_level) else {}

    if around is not None:
        if window is None:
            window = timedelta(seconds=5)
        after = around - window
        before = around + window

    if last is not None:
        after = datetime.now(timezone.utc) - last

    min_level_no = _LEVEL_MAP.get((level or "").upper(), 0)

    records: list[dict[str, Any]] = []
    module_counts: Counter[str] = Counter()
    level_counts: Counter[str] = Counter()

    with open(log_file, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue

            rec = _parse_record(line)
            if rec is None:
                continue

            if min_level_no > 0 and rec["level_no"] < min_level_no:
                continue
            if module and not rec["module"].startswith(module):
                continue
            if request_id and rec["request_id"] != request_id:
                continue

            if after or before:
                ts = _parse_timestamp(rec["timestamp"]) if rec["timestamp"] else None
                if ts:
                    if after and ts < after:
                        continue
                    if before and ts > before:
                        continue

            if count_by_module:
                module_counts[rec["module"]] += 1
                continue
            if count_by_level:
                level_counts[rec["level"]] += 1
                continue

            records.append(rec)

    if count_by_module:
        return dict(module_counts.most_common())
    if count_by_level:
        return dict(level_counts.most_common())

    if tail is not None and len(records) > tail:
        records = records[-tail:]

    return records


def format_record_text(rec: dict[str, Any]) -> str:
    """Format a record as a human-readable text line."""
    ts = rec.get("timestamp", "")
    if isinstance(ts, dict):
        ts = ts.get("repr", "")
    level = rec.get("level", "?")
    module = rec.get("module", "?")
    msg = rec.get("message", "")
    rid = rec.get("request_id", "")

    parts = [f"{ts} | {level:<8} | {module}"]
    if rid:
        parts.append(f"[{rid}]")
    parts.append(f"- {msg}")

    line = " ".join(parts)

    exc = rec.get("exception")
    if exc:
        if isinstance(exc, dict):
            exc_type = exc.get("type", "")
            exc_value = exc.get("value", "")
            line += f"\n  {exc_type}: {exc_value}"
        else:
            line += f"\n  {exc}"

    return line


# =============================================================================
# The reveal buffer: export (redacted unless --reveal) and re-scan
# =============================================================================


def _open_reveal_buffer(err):
    """``(log_redaction, buffer, redactor)``; buffer None when it is off, redactor None on error."""
    from ...observability import log_redaction as lr

    buffer = lr.get_reveal_buffer()
    if buffer is None:
        print(f"reveal buffer disabled -- {lr.reveal_buffer_status}", file=err)
        return lr, None, None
    try:
        return lr, buffer, lr.get_redactor()
    except lr.RedactionUnavailable as exc:
        print(f"[ERROR] {exc}", file=err)
        return lr, buffer, None


def _reveal_since(buffer, last: Optional[str]) -> Optional[float]:
    return buffer.now() - _parse_duration(last).total_seconds() if last else None


def reveal_buffer_export(reveal: bool = False, last: Optional[str] = None, out=None, err=None) -> int:
    """Print the retained entries, one JSON object per line, REDACTED by the current rules.

    ``reveal`` prints them raw -- the explicit positive action; nothing else does. Exit 0,
    also when the buffer is off (``reveal buffer disabled`` on stderr, nothing on stdout);
    2 when redaction cannot run, so a redacted export cannot be produced.
    """
    out, err = out or sys.stdout, err or sys.stderr
    lr, buffer, redactor = _open_reveal_buffer(err)
    if buffer is None:
        return 0
    if redactor is None:
        return 2
    for entry in lr.export_reveal_buffer(buffer, redactor, reveal=reveal,
                                         since=_reveal_since(buffer, last)):
        print(json.dumps(entry, default=str), file=out)
    if buffer.unreadable:
        print(f"[WARN] {buffer.unreadable} line(s) in the buffer would not decode", file=err)
    return 0


def reveal_buffer_rescan(last: Optional[str] = None, json_output: bool = False, out=None,
                         err=None) -> int:
    """Re-scan the retained raw text with the current rules; report rule, field, length.

    Exit 1 when the current rules catch something the redaction at write time missed (the
    durable log holds it unredacted), 0 otherwise -- also when the buffer is off -- and 2
    when redaction cannot run.
    """
    out, err = out or sys.stdout, err or sys.stderr
    lr, buffer, redactor = _open_reveal_buffer(err)
    if buffer is None:
        return 0
    if redactor is None:
        return 2
    report = lr.rescan_reveal_buffer(buffer, redactor, since=_reveal_since(buffer, last))
    if json_output:
        print(json.dumps(report, indent=2, default=str), file=out)
    else:
        print(f"re-scanned {report['scanned']} retained entries "
              f"({report['dropped']} oversize marker(s), {report['unreadable']} unreadable)",
              file=out)
        for label, items in (("CAUGHT NOW", report["newly_caught"]),
                             ("NO LONGER CAUGHT", report["no_longer_caught"])):
            for item in items:
                when = (datetime.fromtimestamp(item["t"], tz=timezone.utc).isoformat()
                        if isinstance(item["t"], (int, float)) else "?")
                print(f"  {label:<16} {when}  field={item['field']}  rule={item['rule']}  "
                      f"len={item['length']}", file=out)
        if report["newly_caught"]:
            print("[WARN] the durable log holds each CAUGHT NOW value unredacted: rotate "
                  "those credentials", file=out)
        else:
            print("[OK] the current rules catch nothing the redaction at write time missed",
                  file=out)
    return 1 if report["newly_caught"] else 0


def main(argv: Optional[list[str]] = None) -> int:
    """CLI entry point for log query tool."""
    parser = argparse.ArgumentParser(
        description="Query unified JSONL log files (USL architecture)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s --level WARNING --tail 50
  %(prog)s --request-id abc123def456
  %(prog)s --module httpx --level DEBUG --tail 100
  %(prog)s --around "2026-04-09T10:30:00" --window 5s
  %(prog)s --count-by-module --last 5m
  %(prog)s --count-by-level --last 1h
""",
    )

    parser.add_argument("--file", "-f", type=Path, default=None,
                        help="Log file path (default: auto-detect)")
    parser.add_argument("--level", "-l", default=None,
                        help="Minimum log level (DEBUG, INFO, WARNING, ERROR)")
    parser.add_argument("--module", "-m", default=None,
                        help="Filter by module name prefix")
    parser.add_argument("--request-id", "-r", default=None,
                        help="Filter by request ID (causal chain)")
    parser.add_argument("--after", default=None,
                        help="Show logs after ISO timestamp")
    parser.add_argument("--before", default=None,
                        help="Show logs before ISO timestamp")
    parser.add_argument("--around", default=None,
                        help="Show logs around ISO timestamp (use with --window)")
    parser.add_argument("--window", default=None,
                        help="Time window for --around (e.g., 5s, 2m, 1h)")
    parser.add_argument("--last", default=None,
                        help="Show logs from last duration (e.g., 5m, 1h, 30s)")
    parser.add_argument("--tail", "-n", type=int, default=None,
                        help="Show last N matching records")
    parser.add_argument("--count-by-module", action="store_true",
                        help="Count records per module")
    parser.add_argument("--count-by-level", action="store_true",
                        help="Count records per level")
    parser.add_argument("--json", action="store_true",
                        help="Output as JSON")

    args = parser.parse_args(argv)

    log_file = args.file or _get_default_log_path()
    if not log_file.exists():
        print(f"Log file not found: {log_file}", file=sys.stderr)
        return 1

    after_dt = datetime.fromisoformat(args.after) if args.after else None
    before_dt = datetime.fromisoformat(args.before) if args.before else None
    around_dt = datetime.fromisoformat(args.around) if args.around else None
    window_td = _parse_duration(args.window) if args.window else None
    last_td = _parse_duration(args.last) if args.last else None

    result = query_logs(
        log_file=log_file,
        level=args.level,
        module=args.module,
        request_id=args.request_id,
        after=after_dt,
        before=before_dt,
        around=around_dt,
        window=window_td,
        tail=args.tail,
        count_by_module=args.count_by_module,
        count_by_level=args.count_by_level,
        last=last_td,
    )

    if args.count_by_module or args.count_by_level:
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            for key, count in result.items():
                print(f"  {key}: {count}")
        return 0

    if args.json:
        print(json.dumps(result, indent=2, default=str))
    else:
        for rec in result:
            print(format_record_text(rec))

    return 0


if __name__ == "__main__":
    sys.exit(main())
