"""claude-jsonl-mcp MCP tools over Claude Code session JSONL files.

Domain module: every @mcp.tool() here registers on the daemon-service server snippet's
FastMCP instance (mcp/server.py imports this module at its `domain_tool_imports`
anchor). The OTel receiver's start/stop are called from that snippet's lifespan
regions (start_otel_receiver / stop_otel_receiver below).
"""

import asyncio
import base64
import hashlib
import json
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from loguru import logger

from .activity_tracker import SessionActivityTracker
from .app_settings import get_app_settings
from .otel_receiver import GRPC_AVAILABLE, OtelReceiver
from dataclasses import asdict

from .pagination import (
    DEFAULT_PAGE_LIMIT_BYTES,
    FileState,
    PageInfo,
    _iter_lines_with_offsets,
    _maybe_truncate_content,
    read_page,
)
from .infrastructure.paths import get_claude_projects_dir
from .session_reader import (
    MessageType,
    attachment_text_fields,
    attachment_type,
    decode_project_path,
    dict_to_parsed_message,
    encode_project_path,
    get_attachment,
    get_message_content,
    human_queued_command_text,
    parse_jsonl_file,
)
from .session_monitor import wait_for_activity
from .mcp.server import mcp
from .observability.logging_setup import new_request_context


# Domain settings (snippet Settings + the `otel` section)
settings = get_app_settings()

# Module-level OtelReceiver reference for passing to activity tracker
_otel_receiver: Optional["OtelReceiver"] = None


async def start_otel_receiver() -> None:
    """Start the OTel receiver when enabled (called from the server lifespan_startup region)."""
    global _otel_receiver
    if not settings.otel.enabled:
        return
    if not GRPC_AVAILABLE:
        logger.warning(
            "OTel receiver enabled in config but dependencies not installed. "
            "Install with: pip install -e '.[otel]'"
        )
        return
    try:
        receiver = OtelReceiver(
            host=settings.otel.receiver_host,
            port=settings.otel.receiver_port,
        )
        await receiver.start()
        _otel_receiver = receiver
        logger.info(
            f"OTel receiver started on {settings.otel.receiver_host}:{settings.otel.receiver_port}"
        )
    except Exception as e:
        logger.error(f"Failed to start OTel receiver: {e}", exc_info=True)
        _otel_receiver = None


async def stop_otel_receiver() -> None:
    """Stop the OTel receiver if running (called from the server lifespan_shutdown region)."""
    global _otel_receiver
    if _otel_receiver is None:
        return
    try:
        await _otel_receiver.stop()
        logger.info("OTel receiver stopped")
    except Exception as e:
        logger.error(f"Error stopping OTel receiver: {e}", exc_info=True)
    finally:
        _otel_receiver = None


def format_relative_time(dt: datetime) -> str:
    """Format datetime as relative time (e.g., '2s ago', '5m ago').

    Args:
        dt: The datetime to format (must be timezone-aware)

    Returns:
        Formatted relative time string

    Examples:
        - 2 seconds ago -> "2s ago"
        - 45 seconds ago -> "45s ago"
        - 5 minutes ago -> "5m ago"
        - 2 hours ago -> "2h ago"
        - 3 days ago -> "3d ago"
        - Future timestamp -> "just now" (clock skew protection)
    """
    now = datetime.now(timezone.utc)
    diff = now - dt
    seconds = diff.total_seconds()

    if seconds < 0:
        return "just now"  # Future timestamp (clock skew)
    elif seconds < 60:
        return f"{int(seconds)}s ago"
    elif seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    elif seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    else:
        return f"{int(seconds // 86400)}d ago"


def find_session_file(session_id: str) -> Optional[Path]:
    """Locate JSONL file by session_id.

    Scans ~/.claude/projects/*/{session_id}.jsonl for matching session files.

    Args:
        session_id: The session UUID to search for

    Returns:
        Path to the session file if found, None otherwise
    """
    claude_dir = get_claude_projects_dir()

    if not claude_dir.exists():
        return None

    # Scan all project directories for matching session file
    for project_dir in claude_dir.iterdir():
        if project_dir.is_dir():
            session_file = project_dir / f"{session_id}.jsonl"
            if session_file.exists():
                return session_file

    return None


def _get_single_session_status(session_id: str, detail: str = "status") -> dict:
    """Get status for a single session. Used by get_session_status for both
    single and batch modes.

    Args:
        session_id: The session UUID to query
        detail: Verbosity tier - "status" (minimal), "standard" (debugging),
                "full" (all metadata including liveness block)

    Returns:
        Dictionary with session status fields (varies by detail tier)

    Raises:
        ValueError: If session_id not found or file cannot be parsed
    """
    # Locate session file
    logger.debug(f"Looking up session file for session_id: {session_id}")
    file_path = find_session_file(session_id)
    if file_path is None:
        logger.warning(f"Session file not found for session_id: {session_id}")
        raise ValueError(f"Session file not found for session_id: {session_id}")

    # Parse session file
    try:
        logger.debug(f"Parsing session file: {file_path}")
        messages = parse_jsonl_file(file_path)
        logger.debug(f"Parsed {len(messages)} messages from session")
    except Exception as e:
        logger.error(f"Failed to parse session file {file_path}: {e}")
        raise ValueError(f"Failed to parse session file: {e}")

    # Handle empty session
    if not messages:
        result = {
            "session_id": session_id,
            "status": "unknown",
            "last_activity": "never",
            "file_state": asdict(FileState.from_path(file_path)),
        }
        if detail in ("standard", "full"):
            result["message_count"] = 0
            result["last_tool"] = None
            result["status_detail"] = "No meaningful messages found"
        if detail == "full":
            result["file_path"] = str(file_path)
        return result

    # Count total messages
    message_count = len(messages)

    # Get last message timestamp
    last_message = messages[-1]
    last_activity_time = last_message.timestamp
    last_activity = format_relative_time(last_activity_time)

    # Find last tool used (scan backwards for first TOOL_USE message)
    last_tool = None
    for msg in reversed(messages):
        if msg.type == MessageType.TOOL_USE and msg.tool_name:
            last_tool = msg.tool_name
            break

    # Use activity tracker to resolve session status (with OTel integration)
    tracker = SessionActivityTracker(
        settings.server.idle_threshold_seconds,
        otel_receiver=_otel_receiver,
    )
    state = tracker.resolve(session_id, messages)

    # Compute seconds since activity for liveness block
    now = datetime.now(timezone.utc)
    if state.last_jsonl_ts is not None:
        seconds_since_activity = (now - state.last_jsonl_ts).total_seconds()
    else:
        seconds_since_activity = None

    # Generate human-readable status detail
    if state.status == 'tool_running':
        status_detail = f"Tool execution in progress ({len(state.pending_tool_ids)} pending)"
    elif state.status == 'streaming':
        status_detail = "API streaming response"
    elif state.status == 'retrying':
        status_detail = f"API retrying (attempt {state.otel_retry_count or 'unknown'})"
    elif state.status == 'thinking':
        status_detail = "Processing user input or tool result"
    elif state.status == 'active':
        status_detail = f"Session active, last activity {last_activity}"
    elif state.status == 'idle':
        status_detail = f"Session idle, last activity {last_activity}"
    else:  # unknown
        status_detail = "No meaningful messages found"

    # Build response based on detail tier
    result = {
        "session_id": session_id,
        "status": state.status,
        "last_activity": last_activity,
        "file_state": asdict(FileState.from_path(file_path)),
    }

    if detail in ("standard", "full"):
        result["message_count"] = message_count
        result["last_tool"] = last_tool
        result["status_detail"] = status_detail

    if detail == "full":
        result["file_path"] = str(file_path)
        result["liveness"] = {
            "layer1_status": state.layer1_status,
            "layer3_status": state.layer3_status,
            "pending_tool_ids": state.pending_tool_ids,
            "idle_threshold_seconds": settings.server.idle_threshold_seconds,
            "seconds_since_activity": seconds_since_activity,
            "otel_ttft_ms": state.otel_ttft_ms,
            "otel_retry_count": state.otel_retry_count,
            "otel_api_in_flight": state.otel_api_in_flight,
        }

    return result


@mcp.tool()
def get_session_status(
    session_id: str = "",
    session_ids: Optional[list[str]] = None,
    detail: str = "status",
) -> dict:
    """Get quick status overview of a Claude Code session.

    Parses the session JSONL file and returns key metadata including
    activity status, message count, and last tool used. Uses message-type
    heuristics to determine session state.

    Args:
        session_id: The session UUID to query
        session_ids: Optional list of session UUIDs for batch querying (max 20).
                    When provided, returns results for all sessions in one call.
        detail: Response verbosity tier (default: "status"):
                - "status": Minimal - session_id, status, last_activity only (~80% smaller)
                - "standard": Debugging - adds message_count, last_tool, status_detail
                - "full": All metadata - adds file_path and full liveness block

    Returns:
        Single mode (session_id provided):
            Dictionary containing fields based on detail tier.

        Batch mode (session_ids provided):
            Dictionary containing:
            - results: Dict keyed by session_id with per-session status dicts
            - summary: Counts by status (active, idle, thinking, tool_running, unknown, error)
            - total: Number of sessions queried

    Raises:
        ValueError: If session_id not found or file cannot be parsed
    """
    new_request_context()
    if detail not in ("status", "standard", "full"):
        raise ValueError(f"Invalid detail: {detail}. Must be 'status', 'standard', or 'full'")

    # Batch mode
    if session_ids is not None:
        if len(session_ids) > 20:
            raise ValueError(f"Maximum 20 session_ids allowed, got {len(session_ids)}")

        results = {}
        summary = {"active": 0, "idle": 0, "unknown": 0, "thinking": 0, "tool_running": 0, "streaming": 0, "retrying": 0, "error": 0}

        for sid in session_ids:
            try:
                result = _get_single_session_status(sid, detail=detail)
                results[sid] = result
                status = result.get("status", "unknown")
                if status in summary:
                    summary[status] += 1
                else:
                    summary["unknown"] += 1
            except Exception as e:
                results[sid] = {"error": str(e)}
                summary["error"] += 1

        return {
            "results": results,
            "summary": summary,
            "total": len(session_ids),
        }

    # Single mode (original behavior)
    if not session_id:
        raise ValueError("Either session_id or session_ids must be provided")

    return _get_single_session_status(session_id, detail=detail)


def truncate_input(input_dict: dict, max_length: int = 200) -> str:
    """Truncate tool input to a summary string.

    Args:
        input_dict: The tool input dictionary
        max_length: Maximum length of the summary (default: 200)

    Returns:
        Truncated summary of the input

    Examples:
        >>> truncate_input({"command": "ls -la", "timeout": 5000})
        '{"command": "ls -la", "timeout": 5000}'
        >>> truncate_input({"very": "long" * 100}, max_length=50)
        '{"very": "longlonglonglong... (truncated)'
    """
    json_str = json.dumps(input_dict, ensure_ascii=False)
    if len(json_str) <= max_length:
        return json_str
    return json_str[:max_length] + "... (truncated)"


def truncate_result(result_content, max_length: int = 500) -> str:
    """Truncate tool result to a preview string.

    Args:
        result_content: The tool result content (str, list, or dict)
        max_length: Maximum length of the preview (default: 500)

    Returns:
        Truncated preview of the result

    Examples:
        >>> truncate_result("Success")
        'Success'
        >>> truncate_result(["text", {"type": "text", "text": "output"}])
        'text output'
        >>> truncate_result("x" * 600, max_length=500)
        'xxx...xxx... (truncated)'
    """
    if isinstance(result_content, list):
        text_parts = []
        for item in result_content:
            if isinstance(item, dict):
                if item.get('type') == 'text':
                    text_parts.append(item.get('text', ''))
                elif item.get('type') == 'image':
                    text_parts.append('[image data]')
            elif isinstance(item, str):
                text_parts.append(item)
        result_str = ' '.join(text_parts)
    elif isinstance(result_content, dict):
        result_str = json.dumps(result_content, ensure_ascii=False)
    else:
        result_str = str(result_content)

    if len(result_str) <= max_length:
        return result_str
    return result_str[:max_length] + "... (truncated)"


@mcp.tool()
def get_last_tool_call(
    session_id: str,
    project_path: Optional[str] = None,
) -> dict:
    """Get the last tool call and its result from a Claude Code session.

    Args:
        session_id: Session UUID to query.
        project_path: Optional project path to narrow the lookup.

    Returns:
        Dictionary with tool call information:
        - tool_name: Name of the tool that was called
        - input_summary: Truncated summary of tool input parameters
        - has_result: Boolean indicating if tool_result was found
        - success: Boolean from is_error field in tool_result (inverted)
        - result_preview: Truncated preview of tool result content
        - file_state: {size_bytes, mtime} for cheap freshness polling

    Raises:
        ValueError: If the session cannot be located.
    """
    new_request_context()
    file_path = get_session_file_path(session_id, project_path)
    if file_path is None:
        file_path = find_session_file(session_id)
    if file_path is None:
        raise ValueError(f"Session file not found for session_id: {session_id}")
    messages = parse_jsonl_file(file_path)
    file_state = asdict(FileState.from_path(file_path))

    # Find the last TOOL_USE message by iterating in reverse
    last_tool_use = None
    last_tool_use_idx = -1

    for idx in range(len(messages) - 1, -1, -1):
        msg = messages[idx]
        if msg.type == MessageType.TOOL_USE:
            last_tool_use = msg
            last_tool_use_idx = idx
            break

    # No tool use found
    if last_tool_use is None:
        return {
            "tool_name": None,
            "input_summary": None,
            "has_result": False,
            "success": None,
            "result_preview": None,
            "file_state": file_state,
        }

    # Extract tool information from the tool_use message
    tool_name = last_tool_use.tool_name
    tool_id = last_tool_use.tool_id

    # Extract input from the content
    input_dict = {}
    content = get_message_content(last_tool_use.content)
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get('type') == 'tool_use':
                input_dict = item.get('input', {})
                break

    input_summary = truncate_input(input_dict)

    # Search for matching TOOL_RESULT message
    matching_result = None
    for idx in range(last_tool_use_idx + 1, len(messages)):
        msg = messages[idx]
        if msg.type == MessageType.TOOL_RESULT and msg.tool_id == tool_id:
            matching_result = msg
            break

    # No result found yet (tool call may be pending)
    if matching_result is None:
        return {
            "tool_name": tool_name,
            "input_summary": input_summary,
            "has_result": False,
            "success": None,
            "result_preview": None,
            "file_state": file_state,
        }

    # Extract result information
    is_error = False
    result_content = None

    content = get_message_content(matching_result.content)
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get('type') == 'tool_result':
                is_error = item.get('is_error', False)
                result_content = item.get('content', '')
                break

    result_preview = truncate_result(result_content) if result_content is not None else None

    return {
        "tool_name": tool_name,
        "input_summary": input_summary,
        "has_result": True,
        "success": not is_error,
        "result_preview": result_preview,
        "file_state": file_state,
    }


def _is_human_prompt(data: dict) -> bool:
    """True when a record can be a session's first human prompt.

    A user record (MessageType.USER: user-type, not a tool result) that
    _prompt_kind labels `human`, so slash-command echoes, isMeta records and
    harness notifications never count. Two rules narrow the label: a
    queued_command attachment arrives mid-turn and is never a session's first
    prompt, and a record with no text (an image-only prompt) has nothing to
    match.
    """
    if dict_to_parsed_message(data).type != MessageType.USER:
        return False
    if not _user_record_text(data).strip():
        return False
    return _prompt_kind(data) == "human"


def _user_record_text(data: dict) -> str:
    """A user record's text blocks joined with spaces ('' when it has none)."""
    content = get_message_content(data)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            b.get("text", "") for b in content
            if isinstance(b, dict) and b.get("type") == "text"
        )
    return ""


# get_user_prompts' `kind` labels (issue #5). Labels come only from markers
# the harness writes -- a user record's leading tag, isMeta, origin.kind and
# the attachment type -- never from the wording.
PROMPT_KINDS = ("human", "slash_command", "harness_notification", "queued")
_SLASH_COMMAND_PREFIXES = (
    "<command-name>",
    "<command-message>",
    "<command-args>",
    "<local-command-",
)
_HARNESS_PREFIXES = ("<task-notification>", "<system-reminder>")


def _prompt_kind(data: dict) -> Optional[str]:
    """Label a record for get_user_prompts, or None when it is not a prompt.

    A prompt is a user record that is not a tool result, or a
    `queued_command` attachment (a message that arrived while a turn was
    running). Labels:
      human                -- a typed prompt, including a human queued_command
                              (session_reader.human_queued_command_text)
      slash_command        -- <command-name>/<command-message>/<command-args>/
                              <local-command-*> records
      harness_notification -- <task-notification>/<system-reminder> records,
                              and isMeta or non-human-origin user records
      queued               -- any other queued_command
    Unlike _is_human_prompt (list_sessions' first prompt), an empty-text user
    record (an image-only prompt) is labelled human: a label never hides one.
    """
    if attachment_type(data) == "queued_command":
        return "human" if human_queued_command_text(data) is not None else "queued"
    if dict_to_parsed_message(data).type != MessageType.USER:
        return None
    text = _user_record_text(data).lstrip()
    if text.startswith(_SLASH_COMMAND_PREFIXES):
        return "slash_command"
    if text.startswith(_HARNESS_PREFIXES):
        return "harness_notification"
    origin = data.get("origin")
    if data.get("isMeta") or (
        isinstance(origin, dict) and origin.get("kind") not in (None, "human")
    ):
        return "harness_notification"
    return "human"


def _parse_iso_utc(value: str, name: str) -> datetime:
    """Parse an ISO-8601 timestamp argument; a naive value is taken as UTC."""
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        raise ValueError(f"Invalid {name}: {value!r}. Expected an ISO-8601 timestamp")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _record_time(data: dict) -> Optional[datetime]:
    """A record's own timestamp, or None when it carries none."""
    m = dict_to_parsed_message(data)
    return None if m.timestamp_missing else m.timestamp


def _last_record_time(session_file: Path, size: int) -> Optional[datetime]:
    """Timestamp of the last timestamped record, read from the file's tail.

    Reads a growing window back from EOF (64 KiB, doubling) and stops at the
    first complete line that carries a timestamp, so a session costs one
    small read unless its last records are huge.
    """
    window = 65536
    with open(session_file, "rb") as f:
        while True:
            start = max(0, size - window)
            f.seek(start)
            lines = f.read(size - start).split(b"\n")
            if start > 0:
                lines = lines[1:]  # first piece may be a partial line
            for line in reversed(lines):
                if not line.strip():
                    continue
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if isinstance(data, dict):
                    ts = _record_time(data)
                    if ts is not None:
                        return ts
            if start == 0:
                return None
            window *= 2


def _session_head(
    session_file: Path,
    size: int,
    want_first_ts: bool,
    want_cwd: bool,
    want_prompt: bool,
) -> dict:
    """Scan a session forward only as far as the requested fields need.

    Returns any of: first_timestamp (datetime), cwd (str), first_prompt
    (searchable text) and first_prompt_cursor (byte offset of that record).
    Stops at the first record that completes the set.
    """
    found: dict = {}
    for off, _end, line in _iter_lines_with_offsets(session_file, 0, size):
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        if want_first_ts and "first_timestamp" not in found:
            ts = _record_time(data)
            if ts is not None:
                found["first_timestamp"] = ts
        if want_cwd and "cwd" not in found and isinstance(data.get("cwd"), str):
            found["cwd"] = data["cwd"]
        if want_prompt and "first_prompt" not in found and _is_human_prompt(data):
            found["first_prompt"] = _extract_searchable_text(dict_to_parsed_message(data))
            found["first_prompt_cursor"] = off
        if ((not want_first_ts or "first_timestamp" in found)
                and (not want_cwd or "cwd" in found)
                and (not want_prompt or "first_prompt" in found)):
            break
    return found


def _norm_path_text(value: str) -> str:
    """Case- and separator-insensitive form for path substring matching."""
    return value.replace("\\", "/").lower()


@mcp.tool()
def list_sessions(
    days: int = 7,
    project_filter: Optional[str] = None,
    limit: int = 50,
    cursor: Optional[int] = None,
    cwd: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
    first_prompt: Optional[str] = None,
) -> dict:
    """List Claude Code sessions from ~/.claude/projects/ (paginated).

    Scans project directories for JSONL session files and returns a flat,
    paginated list. Each entry carries `project_path` and `encoded_dir`
    so clients that want per-project grouping can regroup on their side.

    Cursor semantics: integer index into the sorted session list.
    This tool is live-only (no snapshot mode): new sessions appearing
    between calls may shift indices, so agents should treat the cursor
    as "skip N items" for the current listing.

    Filters are optional and ANDed. `cwd`, `since`, `until` and
    `first_prompt` read only the records they need from each candidate
    (the head up to the first match, or the tail), never a whole page of
    content; rows carry numbers and locators, never prompt text.

    Args:
        days: Lookback period in days (default: 7). Only include sessions
            modified within the last N days. Ignored when `since` or
            `until` is given (the explicit window replaces it).
        project_filter: Optional substring to filter project paths
            (case-insensitive).
        limit: Max sessions per page (default 50).
        cursor: Integer index to resume from. None = start.
        cwd: Optional substring of the working directory the session
            recorded (its first `cwd` field); case-insensitive, `\\` and
            `/` match each other. Exact where `project_filter` relies on
            the lossy directory-name decode.
        since: Optional ISO-8601 timestamp (naive = UTC). Keep sessions
            whose LAST record is at or after it.
        until: Optional ISO-8601 timestamp (naive = UTC). Keep sessions
            whose FIRST record is at or before it. With `since`, this
            keeps every session active inside the window.
        first_prompt: Optional substring (case-insensitive) of the first
            prompt the human typed: the first record get_user_prompts
            labels `human`. Tool results, isMeta records, slash-command
            echoes (/clear, skill commands), harness notifications and
            mid-turn queued messages are skipped. A session with no such
            prompt never matches.

    Returns:
        Dict with:
        - sessions: List of {session_id, project_path, encoded_dir,
          last_modified, size_bytes, size_kb}, sorted by last_modified
          desc then session_id asc. Rows also carry `cwd` when `cwd` is
          given, `first_timestamp` and `last_timestamp` when `since` or
          `until` is given, and `first_prompt_cursor` (byte offset for
          query_session) when `first_prompt` is given.
        - page_info: {cursor_start, cursor_end, next_cursor, has_more,
          mode: "live", page_items, page_hash}

    Note:
        Returns empty result if ~/.claude/projects/ doesn't exist.
    """
    new_request_context()
    claude_dir = get_claude_projects_dir()
    start_idx = 0 if cursor is None else max(0, int(cursor))

    def _empty_response() -> dict:
        return {
            "sessions": [],
            "page_info": {
                "cursor_start": start_idx,
                "cursor_end": start_idx,
                "next_cursor": None,
                "has_more": False,
                "mode": "live",
                "page_items": 0,
                "page_hash": "sha1:" + hashlib.sha1(b"").hexdigest(),
            },
        }

    since_dt = _parse_iso_utc(since, "since") if since is not None else None
    until_dt = _parse_iso_utc(until, "until") if until is not None else None
    cwd_needle = _norm_path_text(cwd) if cwd is not None else None
    prompt_needle = first_prompt.lower() if first_prompt is not None else None
    want_window = since_dt is not None or until_dt is not None

    if not claude_dir.exists():
        return _empty_response()

    cutoff_time = (
        None if want_window
        else datetime.now(timezone.utc) - timedelta(days=days)
    )

    # Collect ALL matching sessions (flat list), then sort + slice.
    all_sessions: list[dict] = []
    for project_dir in claude_dir.iterdir():
        if not project_dir.is_dir():
            continue
        encoded_path = project_dir.name
        decoded_path = decode_project_path(encoded_path)

        if project_filter is not None and project_filter.lower() not in decoded_path.lower():
            continue

        for session_file in project_dir.glob("*.jsonl"):
            if session_file.name.startswith('.'):
                continue
            try:
                stat = session_file.stat()
                last_modified = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
                size_kb = round(stat.st_size / 1024, 1)
            except OSError:
                continue
            if cutoff_time is not None and last_modified < cutoff_time:
                continue
            extra: dict = {}
            try:
                if want_window:
                    last_ts = _last_record_time(session_file, stat.st_size)
                    if last_ts is None:
                        continue
                    if since_dt is not None and last_ts < since_dt:
                        continue
                if want_window or cwd_needle is not None or prompt_needle is not None:
                    head = _session_head(
                        session_file,
                        stat.st_size,
                        want_first_ts=want_window,
                        want_cwd=cwd_needle is not None,
                        want_prompt=prompt_needle is not None,
                    )
                    if want_window:
                        first_ts = head.get("first_timestamp")
                        if first_ts is None:
                            continue
                        if until_dt is not None and first_ts > until_dt:
                            continue
                        extra["first_timestamp"] = first_ts.isoformat()
                        extra["last_timestamp"] = last_ts.isoformat()
                    if cwd_needle is not None:
                        rec_cwd = head.get("cwd")
                        if rec_cwd is None or cwd_needle not in _norm_path_text(rec_cwd):
                            continue
                        extra["cwd"] = rec_cwd
                    if prompt_needle is not None:
                        if ("first_prompt" not in head
                                or prompt_needle not in head["first_prompt"].lower()):
                            continue
                        extra["first_prompt_cursor"] = head["first_prompt_cursor"]
            except OSError:
                continue
            all_sessions.append({
                "session_id": session_file.stem,
                "project_path": decoded_path,
                "encoded_dir": encoded_path,
                "last_modified": last_modified.isoformat(),
                "size_bytes": stat.st_size,
                "size_kb": size_kb,
                **extra,
            })

    # Stable sort: newest first, tiebreak on session_id.
    all_sessions.sort(key=lambda s: (s["last_modified"], s["session_id"]), reverse=True)

    total = len(all_sessions)
    end_idx = min(start_idx + limit, total)
    page = all_sessions[start_idx:end_idx]

    # Hash the page payload for retry idempotency / dedup.
    page_bytes = json.dumps(page, sort_keys=True).encode("utf-8")
    page_hash = "sha1:" + hashlib.sha1(page_bytes).hexdigest()

    has_more = end_idx < total
    next_cursor = end_idx if has_more else None

    return {
        "sessions": page,
        "page_info": {
            "cursor_start": start_idx,
            "cursor_end": end_idx,
            "next_cursor": next_cursor,
            "has_more": has_more,
            "mode": "live",
            "page_items": len(page),
            "page_hash": page_hash,
        },
    }


def _get_tool_result_success(message) -> Optional[bool]:
    """Check if a tool_result message indicates success.

    Args:
        message: A ParsedMessage of type TOOL_RESULT

    Returns:
        True if no error, False if error, None if cannot determine
    """
    content = get_message_content(message.content)
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get('type') == 'tool_result':
                return not item.get('is_error', False)
    return None


def _generate_message_preview(message, max_chars=100):
    """Generate truncated preview of message content.

    Args:
        message: The parsed message to preview
        max_chars: Maximum characters in preview (default 100)

    Returns:
        Truncated text preview with '...' if truncated
    """
    content = get_message_content(message.content)

    # Extract text from content blocks
    text_parts = []
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict):
                if item.get('type') == 'text':
                    text_parts.append(item.get('text', ''))
                elif item.get('type') == 'tool_use':
                    tool_input = item.get('input', {})
                    if tool_input:
                        text_parts.append(str(tool_input))
                elif item.get('type') == 'tool_result':
                    tool_content = item.get('content', '')
                    if isinstance(tool_content, str):
                        text_parts.append(tool_content)
                    elif isinstance(tool_content, list):
                        for c in tool_content:
                            if isinstance(c, dict) and c.get('type') == 'text':
                                text_parts.append(c.get('text', ''))
    elif isinstance(content, str):
        text_parts.append(content)

    full_text = ' '.join(text_parts).strip()

    if len(full_text) <= max_chars:
        return full_text
    else:
        return full_text[:max_chars] + '...'


def _extract_searchable_text(message) -> str:
    """Extract all searchable text from a message without truncation.

    Args:
        message: The parsed message to extract text from

    Returns:
        All text content concatenated with spaces
    """
    if message.type == MessageType.ATTACHMENT:
        return ' '.join(value for _, value in attachment_text_fields(message.content))

    content = get_message_content(message.content)
    text_parts = []

    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict):
                if item.get('type') == 'text':
                    text_parts.append(item.get('text', ''))
                elif item.get('type') == 'tool_use':
                    tool_name = item.get('name', '')
                    tool_input = item.get('input', {})
                    text_parts.append(tool_name)
                    if tool_input:
                        text_parts.append(json.dumps(tool_input, ensure_ascii=False))
                elif item.get('type') == 'tool_result':
                    tool_content = item.get('content', '')
                    if isinstance(tool_content, str):
                        text_parts.append(tool_content)
                    elif isinstance(tool_content, list):
                        for c in tool_content:
                            if isinstance(c, dict) and c.get('type') == 'text':
                                text_parts.append(c.get('text', ''))
                            elif isinstance(c, str):
                                text_parts.append(c)
            elif isinstance(item, str):
                text_parts.append(item)
    elif isinstance(content, str):
        text_parts.append(content)

    return ' '.join(text_parts)


def _ago(message) -> Optional[str]:
    """Relative-time string, honest about missing timestamps.

    Records without a parseable timestamp carry a now() fallback for sort
    stability; rendering that as "0s ago" misleads (observed live: months-old
    records displaying as just-written). Return None instead.
    """
    if getattr(message, "timestamp_missing", False):
        return None
    return format_relative_time(message.timestamp)


def _ts(message) -> Optional[str]:
    """ISO timestamp, or None when the record had no parseable timestamp."""
    if getattr(message, "timestamp_missing", False):
        return None
    return message.timestamp.isoformat()


def _render_attachment(message) -> str:
    """Render an attachment record (hook result, reminder, queued command)
    for the text tier: a `[attachment:<type> exitCode=N]` header, then one
    `field: value` line per text field (see attachment_text_fields)."""
    data = message.content
    header = f"[attachment:{attachment_type(data) or '?'}"
    exit_code = (get_attachment(data) or {}).get('exitCode')
    if isinstance(exit_code, int):
        header += f" exitCode={exit_code}"
    lines = [header + "]"]
    for field, value in attachment_text_fields(data):
        if field != 'type':
            lines.append(f"{field}: {value}")
    return '\n'.join(lines)


def _extract_text_blocks(message, include_thinking: bool = False) -> str:
    """Render a message's content as readable text, whole, envelope-free.

    This is the `format="text"` extractor: full prose and tool activity
    WITHOUT the raw-record noise (usage envelopes, thinking signature
    blobs, parent UUIDs). Block rendering:
        text        -> the text verbatim
        thinking    -> skipped unless include_thinking (signature never)
        tool_use    -> [tool_use:Name] {input json}
        tool_result -> [tool_result] / [tool_result:error] + text content
        image       -> [image]
    Blocks join with newlines. A human queued_command (a message the owner
    typed mid-turn) renders as its prompt text; other attachment records
    render through _render_attachment.
    """
    if message.type == MessageType.ATTACHMENT:
        prompt = human_queued_command_text(message.content)
        if prompt is not None:
            return prompt
        return _render_attachment(message)

    content = get_message_content(message.content)
    if isinstance(content, str):
        return content

    parts = []
    if isinstance(content, list):
        for item in content:
            if isinstance(item, str):
                parts.append(item)
                continue
            if not isinstance(item, dict):
                continue
            btype = item.get('type')
            if btype == 'text':
                text = item.get('text', '')
                if text:
                    parts.append(text)
            elif btype == 'thinking':
                if include_thinking:
                    thinking = item.get('thinking', '')
                    if thinking:
                        parts.append(f"[thinking]\n{thinking}")
            elif btype == 'tool_use':
                name = item.get('name', '?')
                tool_input = item.get('input', {})
                parts.append(
                    f"[tool_use:{name}] "
                    f"{json.dumps(tool_input, ensure_ascii=False)}"
                )
            elif btype == 'tool_result':
                tag = '[tool_result:error]' if item.get('is_error') else '[tool_result]'
                tool_content = item.get('content', '')
                if isinstance(tool_content, str):
                    parts.append(f"{tag} {tool_content}")
                elif isinstance(tool_content, list):
                    inner = []
                    for c in tool_content:
                        if isinstance(c, dict) and c.get('type') == 'text':
                            inner.append(c.get('text', ''))
                        elif isinstance(c, dict) and c.get('type') == 'image':
                            inner.append('[image]')
                        elif isinstance(c, str):
                            inner.append(c)
                    parts.append(f"{tag} {' '.join(inner)}")
                else:
                    parts.append(f"{tag} {tool_content}")
            elif btype == 'image':
                parts.append('[image]')

    return '\n'.join(parts)


def _capped_text(text: str, max_chars: Optional[int]) -> tuple[str, bool, int]:
    """Cap text at max_chars. Returns (text, was_truncated, full_chars)."""
    full_chars = len(text)
    if max_chars is None or full_chars <= max_chars:
        return text, False, full_chars
    return text[:max_chars], True, full_chars


def _preview_meta(message, max_chars: int = 100) -> tuple[str, bool, int]:
    """Preview + self-describing truncation meta.

    Returns (preview, was_truncated, full_chars) so callers can attach
    `preview_truncated` / `full_chars` fields when (and only when) content
    was actually cut. A bare "..." tail is indistinguishable from prose;
    the explicit fields are what tell an agent to escalate to
    format="text" / "full" instead of concluding the data isn't there.
    """
    if message.type == MessageType.ATTACHMENT:
        full_text = _extract_searchable_text(message).strip()
        if len(full_text) <= max_chars:
            return full_text, False, len(full_text)
        return full_text[:max_chars] + '...', True, len(full_text)

    content = get_message_content(message.content)
    text_parts = []
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict):
                if item.get('type') == 'text':
                    text_parts.append(item.get('text', ''))
                elif item.get('type') == 'tool_use':
                    tool_input = item.get('input', {})
                    if tool_input:
                        text_parts.append(str(tool_input))
                elif item.get('type') == 'tool_result':
                    tool_content = item.get('content', '')
                    if isinstance(tool_content, str):
                        text_parts.append(tool_content)
                    elif isinstance(tool_content, list):
                        for c in tool_content:
                            if isinstance(c, dict) and c.get('type') == 'text':
                                text_parts.append(c.get('text', ''))
    elif isinstance(content, str):
        text_parts.append(content)

    full_text = ' '.join(text_parts).strip()
    if len(full_text) <= max_chars:
        return full_text, False, len(full_text)
    return full_text[:max_chars] + '...', True, len(full_text)


def _match_window(
    text: str, query_lower: str, pattern, window: int = 200
) -> tuple[str, Optional[int]]:
    """Center a preview on the FIRST match and count occurrences.

    A head-of-message preview can miss the hit entirely (the match may sit
    at char 40,000 of a large tool_result), which forces a drill-down per
    row just to see WHY it matched. Returns (preview_centered_on_match,
    match_count). Falls back to a head preview when the match cannot be
    located (should not happen for rows the filter accepted).

    An empty query matches no text, so its match_count is None, not the
    len(text) + 1 that counting "" (or findall of an empty regex) gives.
    """
    if not query_lower:
        head = text[:window]
        return (head + '...' if len(text) > window else head), None
    if pattern is not None:
        matches = pattern.findall(text)
        match_count = len(matches)
        m = pattern.search(text)
        pos = m.start() if m else -1
    else:
        lowered = text.lower()
        match_count = lowered.count(query_lower)
        pos = lowered.find(query_lower)

    if pos < 0:
        head = text[:window]
        return (head + '...' if len(text) > window else head), match_count

    lead = window // 3
    start = max(0, pos - lead)
    end = min(len(text), start + window)
    snippet = text[start:end]
    prefix = '...' if start > 0 else ''
    suffix = '...' if end < len(text) else ''
    return f"{prefix}{snippet}{suffix}", match_count


def _record_matches_types(data: dict, msg, type_values: Optional[set]) -> bool:
    """Facet-aware message_types matching.

    The derived type collapses mixed records: an assistant record that
    contains BOTH prose and a tool_use classifies as tool_use only, so
    message_types=["assistant"] silently drops assistant prose that shares
    a record with a tool call (and symmetrically for user/tool_result).
    Match against the record's FACETS instead: the derived type, plus
    "assistant" when a raw assistant record carries a text block, plus
    "user" when a raw user record carries non-tool_result content, plus
    "attachment:<attachment type>" (e.g. "attachment:hook_success") for an
    attachment record.
    """
    if type_values is None:
        return True
    if msg.type.value in type_values:
        return True

    raw_type = data.get('type')
    if raw_type == 'attachment':
        return f"attachment:{attachment_type(data)}" in type_values
    if raw_type == 'assistant' and 'assistant' in type_values:
        content = get_message_content(data)
        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get('type') == 'text' and item.get('text'):
                    return True
    if raw_type == 'user' and 'user' in type_values:
        content = get_message_content(data)
        if isinstance(content, str) and content:
            return True
        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get('type') == 'text' and item.get('text'):
                    return True
    return False


def _content_hint(format: str, truncated_count: int) -> Optional[str]:
    """One-line, in-band escalation hint. Present ONLY when something was cut."""
    if truncated_count == 0:
        return None
    if format == "summary":
        return (
            f"{truncated_count} preview(s) truncated (full_chars given per row); "
            "use format='text' for full extracted text, or re-query one row via "
            "cursor=<row match_cursor>, limit=1, format='full'."
        )
    return (
        f"{truncated_count} message(s) capped at max_message_bytes; drill into one "
        "via cursor=<row match_cursor>, limit=1, max_message_bytes=None."
    )


@mcp.tool()
def query_session(
    session_id: str,
    project_path: Optional[str] = None,
    message_types: Optional[list[str]] = None,
    since_timestamp: Optional[str] = None,
    format: str = "summary",
    cursor: Optional[int] = None,
    limit: int = 50,
    mode: str = "snapshot",
    snapshot_at: Optional[int] = None,
    max_message_bytes: Optional[int] = 65536,
    max_response_bytes: int = 65536,
    include_thinking: bool = False,
) -> dict:
    """Query session messages (paginated). Formats: summary (previews) |
    text (FULL extracted text, no envelope noise — the archaeology tier) |
    full (raw records, capped) | compact (metadata only, no content).

    Never page through a whole session in format='full' to "read the log" —
    that is what format='text' plus filters is for; 'full' is for drilling
    into specific records (cursor=<row match_cursor>, limit=1). Responses in
    content-bearing formats are budgeted (max_response_bytes), so a single
    call can never return a multi-MB page; page_info.stop_reason says why a
    page ended ("eof" means done; anything else means stopped early).

    Cursor pagination contract (see also docs/pagination.md):
        - Cursor is an opaque byte offset; agents echo it back as-is.
        - First call: omit cursor (or pass None) and snapshot_at; the
          server pins to current EOF and returns it as page_info.snapshot_at.
        - Subsequent calls: pass cursor=page_info.next_cursor AND
          snapshot_at=page_info.snapshot_at to keep a consistent view.
        - mode="live" disables snapshot pinning; useful for tailing a
          session as it grows. Re-issue with cursor=cursor_end later
          to pick up new records.
        - has_more=False + next_cursor=None means the page reached the
          ceiling. Filter mismatches (message_types / since_timestamp)
          still advance the cursor, so an empty page with has_more=True
          is valid.
        - Every returned row carries `match_cursor` (its byte offset);
          re-query with cursor=match_cursor, limit=1 to drill into it.

    Args:
        session_id: Session identifier (e.g., '20250131_103045').
        project_path: Absolute path to the project directory. Optional —
            when omitted, the server scans ~/.claude/projects/ for the
            session (same fallback as search_session/get_user_prompts).
        message_types: Filter to these message types (user, assistant,
            tool_use, tool_result, queue-operation, system,
            file-history-snapshot, attachment). None/empty returns all types.
            Facet-aware: "assistant" also matches assistant records whose
            prose shares a record with a tool_use (and "user" likewise),
            so a prose filter cannot silently drop mixed records.
            "attachment:<type>" (e.g. "attachment:hook_non_blocking_error")
            selects one attachment kind; attachment rows carry
            `attachment_type`.
        since_timestamp: ISO8601 timestamp; only messages at-or-after.
        format: 'summary' | 'text' | 'full' | 'compact' (see first line).
        cursor: Byte offset to resume from. None = start of file.
        limit: Max messages per page (default 50).
        mode: 'snapshot' (default; pin to first-call EOF) or 'live'
            (read to current EOF on every call).
        snapshot_at: Snapshot ceiling from a prior page_info; echo back
            on subsequent calls in snapshot mode.
        max_message_bytes: Per-message content cap for format='full'
            (sentinel: {"_truncated": True, "_preview": str,
            "_original_bytes": N}) and per-message text cap for
            format='text' (fields: text_truncated, full_chars). Default
            64 KB. Pass None to disable for a single-record drill-down.
        max_response_bytes: Total-page payload budget for content-bearing
            formats (text/full). The page ends early once accumulated
            content crosses it (page_info.stop_reason="response_budget");
            at least one message is always returned. Default 64 KB. Raise
            it deliberately if you truly need bigger pages.
        include_thinking: format='text' only — include thinking-block
            CONTENT (signatures are never included). Default False.

    Returns:
        Dict with `messages` array and `page_info` envelope; a `hint` key
        appears only when content was truncated, naming the escalation path.

    Raises:
        ValueError: If session_id / mode / format invalid.
        FileNotFoundError: If session file doesn't exist.
    """
    new_request_context()
    if not session_id:
        raise ValueError("session_id cannot be empty")
    if format not in ("summary", "compact", "full", "text"):
        raise ValueError(
            f"Invalid format: {format}. Must be 'summary', 'text', 'full', or 'compact'"
        )
    if mode not in ("snapshot", "live"):
        raise ValueError(f"Invalid mode: {mode}. Must be 'snapshot' or 'live'")

    session_file = get_session_file_path(session_id, project_path)
    if session_file is None:
        session_file = find_session_file(session_id)
    if session_file is None:
        raise FileNotFoundError(f"Session file not found for session_id: {session_id}")

    # Compose filter predicate over the raw JSONL dict.
    type_values = set(message_types) if message_types else None
    cutoff: Optional[datetime] = None
    if since_timestamp:
        try:
            cutoff = datetime.fromisoformat(since_timestamp.replace('Z', '+00:00'))
        except (ValueError, AttributeError) as e:
            raise ValueError(f"Invalid since_timestamp format: {e}")

    def _filter(data: dict) -> bool:
        msg = dict_to_parsed_message(data)
        if not _record_matches_types(data, msg, type_values):
            return False
        if cutoff is not None and msg.timestamp < cutoff:
            return False
        return True

    content_bearing = format in ("full", "text")
    page = read_page(
        session_file,
        cursor=cursor,
        limit=limit,
        mode=mode,  # type: ignore[arg-type]
        snapshot_at=snapshot_at,
        filter_fn=_filter,
        max_message_bytes=max_message_bytes,
        apply_message_cap=(format == "full"),
        response_byte_budget=(max_response_bytes if content_bearing else None),
    )

    parsed = [dict_to_parsed_message(d) for d in page.messages]
    truncated_count = 0

    if format == "summary":
        msgs = []
        for m, off in zip(parsed, page.offsets):
            preview, was_cut, full_chars = _preview_meta(m)
            row = {
                "match_cursor": off,
                "type": m.type.value,
                "tool": m.tool_name if m.tool_name else None,
                "timestamp": _ts(m),
                "ago": _ago(m),
                "preview": preview,
                "success": (
                    _get_tool_result_success(m)
                    if m.type == MessageType.TOOL_RESULT
                    else None
                ),
            }
            if was_cut:
                row["preview_truncated"] = True
                row["full_chars"] = full_chars
                truncated_count += 1
            msgs.append(row)
    elif format == "text":
        msgs = []
        for m, off in zip(parsed, page.offsets):
            text = _extract_text_blocks(m, include_thinking=include_thinking)
            text, was_cut, full_chars = _capped_text(text, max_message_bytes)
            row = {
                "match_cursor": off,
                "type": m.type.value,
                "tool": m.tool_name if m.tool_name else None,
                "timestamp": _ts(m),
                "ago": _ago(m),
                "text": text,
                "success": (
                    _get_tool_result_success(m)
                    if m.type == MessageType.TOOL_RESULT
                    else None
                ),
            }
            if was_cut:
                row["text_truncated"] = True
                row["full_chars"] = full_chars
                truncated_count += 1
            msgs.append(row)
    elif format == "compact":
        msgs = [
            {
                "match_cursor": off,
                "type": m.type.value,
                "timestamp": _ts(m),
                "session_id": m.session_id,
                "tool_name": m.tool_name,
                "tool_id": m.tool_id,
            }
            for m, off in zip(parsed, page.offsets)
        ]
    else:  # full
        msgs = []
        for m, off in zip(parsed, page.offsets):
            content = m.content
            if isinstance(content.get("content"), dict) and content["content"].get("_truncated"):
                truncated_count += 1
            msgs.append({
                "match_cursor": off,
                "type": m.type.value,
                "timestamp": _ts(m),
                "session_id": m.session_id,
                "tool_name": m.tool_name,
                "tool_id": m.tool_id,
                "content": content,
            })

    for row, m in zip(msgs, parsed):
        if m.type == MessageType.ATTACHMENT:
            row["attachment_type"] = attachment_type(m.content)

    result = {
        "messages": msgs,
        "page_info": page.page_info.to_dict(),
    }
    hint = _content_hint(format, truncated_count)
    if hint:
        result["hint"] = hint
    return result


def get_session_file_path(session_id: str, project_path: Optional[str] = None) -> Optional[Path]:
    """Get the path to the JSONL session file.

    Args:
        session_id: The session UUID to locate
        project_path: Optional project path to narrow search

    Returns:
        Path to session file if found, None otherwise
    """
    if project_path:
        # Use specific project path
        encoded_path = encode_project_path(project_path)
        home_dir = Path.home()
        session_file = home_dir / ".claude" / "projects" / encoded_path / f"{session_id}.jsonl"
        if session_file.exists():
            return session_file
        return None
    else:
        # Use find_session_file to scan all projects
        return find_session_file(session_id)


def check_level_1(session_file: Path) -> bool:
    """Level 1: Check that JSONL file exists at expected path.

    Args:
        session_file: Path to the session JSONL file

    Returns:
        True if file exists, False otherwise
    """
    return session_file.exists()


def check_level_2(session_file: Path) -> bool:
    """Level 2: Check that queue-operation entry is present in file.

    Args:
        session_file: Path to the session JSONL file

    Returns:
        True if queue-operation message found, False otherwise
    """
    try:
        messages = parse_jsonl_file(session_file)
        for msg in messages:
            if msg.type == MessageType.QUEUE_OPERATION:
                return True
        return False
    except Exception:
        return False


def check_level_3(session_file: Path, session_id: str) -> bool:
    """Level 3: Check that sessionId matches in messages.

    Args:
        session_file: Path to the session JSONL file
        session_id: Expected session ID to match

    Returns:
        True if matching sessionId found in messages, False otherwise
    """
    try:
        messages = parse_jsonl_file(session_file)
        for msg in messages:
            if msg.session_id == session_id:
                return True
        return False
    except Exception:
        return False


def check_level_4(session_file: Path) -> bool:
    """Level 4: Check that user message (prompt) was delivered.

    Args:
        session_file: Path to the session JSONL file

    Returns:
        True if USER message found, False otherwise
    """
    try:
        messages = parse_jsonl_file(session_file)
        for msg in messages:
            if msg.type == MessageType.USER:
                return True
        return False
    except Exception:
        return False


def check_level_5(session_file: Path) -> bool:
    """Level 5: Check that assistant message is present (API responding).

    Args:
        session_file: Path to the session JSONL file

    Returns:
        True if ASSISTANT message found, False otherwise
    """
    try:
        messages = parse_jsonl_file(session_file)
        for msg in messages:
            if msg.type == MessageType.ASSISTANT:
                return True
        return False
    except Exception:
        return False


def _validate_single_dispatch(
    session_id: str,
    level: int,
    timeout_seconds: float,
    poll_interval: float,
    project_path: Optional[str] = None,
    detail: str = "status",
) -> dict:
    """Validate a single subagent dispatch. Used by validate_dispatch for both
    single and batch modes.

    Args:
        session_id: Session UUID to validate
        level: Target validation level (1-5)
        timeout_seconds: Maximum wait time in seconds
        poll_interval: Seconds between polls
        project_path: Optional project path to narrow search
        detail: Verbosity tier - "status" (minimal), "standard"/"full" (includes checks)

    Returns:
        Dictionary with valid, level_passed, waited_seconds (and checks if detail != "status")
    """
    start_time = time.time()
    level_passed = 0
    checks = []

    def _levels_from_single_parse(f: Optional[Path]) -> dict[int, bool]:
        """Evaluate all five levels from ONE file parse.

        The per-level check_level_* helpers each re-parse the whole file;
        calling them per poll cycle meant up to 4 full parses per interval
        on a growing file. One parse serves every level.
        """
        levels = {1: False, 2: False, 3: False, 4: False, 5: False}
        if f is None or not f.exists():
            return levels
        levels[1] = True
        try:
            messages = parse_jsonl_file(f)
        except Exception:
            return levels
        for msg in messages:
            if msg.type == MessageType.QUEUE_OPERATION:
                levels[2] = True
            if msg.session_id == session_id:
                levels[3] = True
            if msg.type == MessageType.USER:
                levels[4] = True
            if msg.type == MessageType.ASSISTANT:
                levels[5] = True
        return levels

    level_descriptions = [
        (1, "JSONL file exists"),
        (2, "queue-operation present"),
        (3, "sessionId matches"),
        (4, "user message delivered"),
        (5, "assistant message present"),
    ]

    while True:
        elapsed = time.time() - start_time
        if elapsed >= timeout_seconds:
            break

        session_file = get_session_file_path(session_id, project_path)
        level_results = _levels_from_single_parse(session_file)

        current_checks = []
        current_level_passed = 0

        for check_level, description in level_descriptions[:level]:
            try:
                passed = level_results[check_level]

                current_checks.append({
                    "level": check_level,
                    "passed": passed,
                    "description": description
                })

                if passed:
                    current_level_passed = check_level
                else:
                    break
            except Exception as e:
                current_checks.append({
                    "level": check_level,
                    "passed": False,
                    "description": f"{description} (error: {str(e)})"
                })
                break

        level_passed = current_level_passed
        checks = current_checks

        if level_passed >= level:
            break

        if elapsed + poll_interval < timeout_seconds:
            time.sleep(poll_interval)
        else:
            break

    waited_seconds = time.time() - start_time

    result = {
        "valid": level_passed >= level,
        "level_passed": level_passed,
        "waited_seconds": round(waited_seconds, 2),
    }

    # File state lets agents poll cheaply: same mtime+size -> nothing
    # changed since last call -> skip re-validation.
    final_session_file = get_session_file_path(session_id, project_path)
    if final_session_file is not None and final_session_file.exists():
        result["file_state"] = asdict(FileState.from_path(final_session_file))

    if detail in ("standard", "full"):
        result["checks"] = checks

    return result


@mcp.tool()
def validate_dispatch(
    session_id: str = "",
    level: int = 5,
    timeout_seconds: Optional[float] = None,
    poll_interval: Optional[float] = None,
    project_path: Optional[str] = None,
    session_ids: Optional[list[str]] = None,
    detail: str = "status",
) -> dict:
    """Validate subagent dispatch with configurable check levels.

    Blocks up to timeout_seconds, polling the JSONL session file to verify
    each validation level progressively. Returns as soon as target level is
    achieved or timeout is reached.

    Validation Levels:
    - Level 1: JSONL file exists at expected path
    - Level 2: queue-operation entry present in file
    - Level 3: sessionId matches in messages
    - Level 4: user message (prompt) delivered
    - Level 5: assistant message present (API responding)

    Composing with query_session:
        `file_state.size_bytes` IS a valid cursor. On successful
        validation, pass it to query_session(mode="live") to fetch the
        just-delivered messages:
            v = validate_dispatch(session_id=..., level=5)
            if v["valid"]:
                new = query_session(project_path=..., session_id=...,
                    cursor=v["file_state"]["size_bytes"], mode="live")

    Args:
        session_id: Session UUID to validate
        level: Target validation level (1-5, default: 5)
        timeout_seconds: Maximum wait time in seconds (default: from settings.server.default_timeout_seconds)
        poll_interval: Seconds between polls (default: from settings.server.poll_interval)
        project_path: Optional project path to narrow search
        session_ids: Optional list of session UUIDs for batch validation (max 20).
                    When provided, validates all sessions within the shared timeout.
        detail: Response verbosity tier (default: "status"):
                - "status": Minimal - valid, level_passed, waited_seconds only (~89% smaller)
                - "standard": Adds checks list with per-level results
                - "full": Same as standard (reserved for future diagnostic metadata)

    Returns:
        Single mode (session_id provided):
            Dictionary with validation results (fields vary by detail tier).

        Batch mode (session_ids provided):
            Dictionary with:
            - results: Dict keyed by session_id with per-session validation dicts
            - all_valid: True if all sessions reached target level
            - waited_seconds: Total time waited
            - total: Number of sessions validated

    Raises:
        ValueError: If level is not in range 1-5 or detail is invalid
    """
    new_request_context()
    # Use settings defaults if not provided
    if timeout_seconds is None:
        timeout_seconds = settings.server.default_timeout_seconds
    if poll_interval is None:
        poll_interval = settings.server.poll_interval

    # Validate parameters
    if level < 1 or level > 5:
        raise ValueError(f"level must be between 1 and 5, got {level}")
    if detail not in ("status", "standard", "full"):
        raise ValueError(f"Invalid detail: {detail}. Must be 'status', 'standard', or 'full'")

    # Batch mode
    if session_ids is not None:
        if len(session_ids) > 20:
            raise ValueError(f"Maximum 20 session_ids allowed, got {len(session_ids)}")

        start_time = time.time()
        results = {}
        # Track which sessions still need validation
        pending = set(session_ids)

        while pending:
            elapsed = time.time() - start_time
            if elapsed >= timeout_seconds:
                break

            remaining_time = timeout_seconds - elapsed
            # Give each pending session a single poll cycle
            per_session_timeout = min(poll_interval, remaining_time / max(len(pending), 1))

            newly_done = []
            for sid in list(pending):
                try:
                    result = _validate_single_dispatch(
                        session_id=sid,
                        level=level,
                        timeout_seconds=per_session_timeout,
                        poll_interval=poll_interval,
                        project_path=project_path,
                        detail=detail,
                    )
                    results[sid] = result
                    if result["valid"]:
                        newly_done.append(sid)
                except Exception as e:
                    results[sid] = {"valid": False, "level_passed": 0, "error": str(e)}
                    newly_done.append(sid)  # Don't retry errors

            for sid in newly_done:
                pending.discard(sid)

            if pending:
                # Sleep before next cycle if time remains
                elapsed = time.time() - start_time
                if elapsed + poll_interval < timeout_seconds:
                    time.sleep(poll_interval)
                else:
                    # Final check for remaining sessions
                    for sid in list(pending):
                        try:
                            result = _validate_single_dispatch(
                                session_id=sid,
                                level=level,
                                timeout_seconds=0,
                                poll_interval=poll_interval,
                                project_path=project_path,
                                detail=detail,
                            )
                            results[sid] = result
                        except Exception as e:
                            results[sid] = {"valid": False, "level_passed": 0, "error": str(e)}
                    break

        waited_seconds = time.time() - start_time
        all_valid = all(r.get("valid", False) for r in results.values())

        return {
            "results": results,
            "all_valid": all_valid,
            "waited_seconds": round(waited_seconds, 2),
            "total": len(session_ids),
        }

    # Single mode (original behavior)
    if not session_id:
        raise ValueError("Either session_id or session_ids must be provided")

    return _validate_single_dispatch(
        session_id=session_id,
        level=level,
        timeout_seconds=timeout_seconds,
        poll_interval=poll_interval,
        project_path=project_path,
        detail=detail,
    )


@mcp.tool()
async def wait_for_activity_tool(
    session_id: str,
    project_path: Optional[str] = None,
    timeout_seconds: Optional[float] = None,
    min_messages: int = 1,
    poll_interval: Optional[float] = None,
    since_cursor: Optional[int] = None,
) -> dict:
    """Wait for activity in a Claude Code session.

    Blocks until new messages appear (file size grows past `since_cursor`,
    or by `min_messages`) or timeout is reached. Designed to compose with
    query_session: response carries `cursor` (the new EOF) so the next
    call can be `query_session(cursor=cursor, mode="live")` to fetch the
    just-appended records.

    Args:
        session_id: Session UUID to watch.
        project_path: Optional project path to narrow the lookup.
        timeout_seconds: Max wait (default: settings.server.default_timeout_seconds).
        min_messages: Minimum new messages to wait for (default: 1).
        poll_interval: Seconds between polls.
        since_cursor: Optional EOF byte offset from a prior page_info /
            file_state; when given, the wait completes as soon as the file
            grows PAST this offset (cheap stat() polling, no re-parse) and
            `min_messages` is ignored. Otherwise, the wait completes after
            `min_messages` appear from the moment the call started.

    Returns:
        Dict with:
            waited_seconds, status ('active'|'timeout'), new_messages,
            last_tool, cursor (current EOF), file_state.

    Raises:
        ValueError: If the session cannot be located.
    """
    new_request_context()
    if timeout_seconds is None:
        timeout_seconds = settings.server.default_timeout_seconds
    if poll_interval is None:
        poll_interval = settings.server.poll_interval

    p = get_session_file_path(session_id, project_path)
    if p is None:
        p = find_session_file(session_id)
    if p is None:
        raise ValueError(f"Session file not found for session_id: {session_id}")

    if since_cursor is not None:
        # Size-based wait: complete when the file grows past the offset.
        # stat() per poll -- no full-file re-parse per cycle.
        start = time.monotonic()
        status = "timeout"
        while True:
            elapsed = time.monotonic() - start
            if p.exists() and p.stat().st_size > since_cursor:
                status = "active"
                break
            if elapsed >= timeout_seconds:
                break
            await asyncio.sleep(poll_interval)

        # Count the records that arrived past the offset (one bounded read).
        new_messages = 0
        if status == "active":
            grown = read_page(p, cursor=since_cursor, mode="live", limit=1000)
            new_messages = grown.page_info.page_messages

        result: dict = {
            "waited_seconds": round(time.monotonic() - start, 2),
            "status": status,
            "new_messages": new_messages,
            "last_tool": None,
            "since_cursor": since_cursor,
        }
    else:
        result = await wait_for_activity(
            session_path=str(p),
            timeout_seconds=timeout_seconds,
            min_messages=min_messages,
            poll_interval=poll_interval,
        )

    # Augment with cursor + file_state so the response composes cleanly
    # with query_session / search_session / get_user_prompts.
    if p.exists():
        result["cursor"] = p.stat().st_size
        result["file_state"] = asdict(FileState.from_path(p))
    else:
        result["cursor"] = None
        result["file_state"] = None

    return result


def _make_search_matcher(query: str, regex: bool, message_types: Optional[list[str]]):
    """The one definition of a search match, shared by search_session and
    search_sessions so a cross-session count equals the sum of per-session
    counts.

    Returns (match_type, query_lower, pattern): match_type(data) gives the
    record's message type when it matches, else None; query_lower and
    pattern feed _match_window.

    Raises:
        ValueError: If regex is True and the pattern does not compile.
    """
    type_values = set(message_types) if message_types else None
    pattern = None
    if regex:
        try:
            pattern = re.compile(query, re.IGNORECASE)
        except re.error as e:
            raise ValueError(f"Invalid regex pattern: {e}")
    query_lower = query.lower()

    def match_type(data: dict) -> Optional[str]:
        msg = dict_to_parsed_message(data)
        if not _record_matches_types(data, msg, type_values):
            return None
        text = _extract_searchable_text(msg)
        if pattern is not None:
            hit = bool(pattern.search(text))
        else:
            hit = query_lower in text.lower()
        return msg.type.value if hit else None

    return match_type, query_lower, pattern


# Tool-call filters (issue #7). A tool call is a tool_use block paired by
# tool_use_id with the tool_result record that answers it. The outcome
# comes from that result record: the harness stamps `toolDenialKind` on
# the result of a call that never ran (measured 2026-10-14, CLI
# 2.1.278-2.1.296: "user-rejected", "permission-rule" for a PreToolUse
# hook or permission rule, "interrupted"); older records carry only the
# result text. "pending" = no tool_result before the end of the searched
# window (still running, or the session ended first); "unknown" = none
# within TOOL_RESULT_LOOKAHEAD_BYTES.
TOOL_CALL_OUTCOMES = ("ok", "error", "rejected", "interrupted", "pending", "unknown")
TOOL_CALL_GROUP_BY = ("tool_name", "outcome", "session")
# Bytes read past a tool_use to find its tool_result. Measured 2026-10-14
# over 21,042 pairs in 7 days of transcripts: largest gap 146 KB.
TOOL_RESULT_LOOKAHEAD_BYTES = 1024 * 1024
# count_only group_by returns at most this many groups; the rest are summed.
MAX_COUNT_GROUPS = 50
_GROUP_KEY_CHARS = 128
# Response bytes search_sessions holds back for the `groups` fields.
_GROUPS_RESERVE = MAX_COUNT_GROUPS * (_GROUP_KEY_CHARS + 24) + 128
# The input field tool_input matches for these tools; other tools match
# their whole input as JSON.
_TOOL_INPUT_FIELDS = {
    "Bash": "command",
    "PowerShell": "command",
    "Edit": "file_path",
    "MultiEdit": "file_path",
    "Write": "file_path",
    "Read": "file_path",
    "NotebookEdit": "notebook_path",
}
_REJECTED_TEXT = "The user doesn't want to proceed with this tool use"
_HOOK_DENIED_RE = re.compile(r"PreToolUse:\S+ hook error")


def _tool_input_text(name: Optional[str], tool_input: dict) -> str:
    """The text tool_input matches: Bash `command`, Edit/Write `file_path`, ..."""
    field = _TOOL_INPUT_FIELDS.get(name or "")
    if field is not None and isinstance(tool_input.get(field), str):
        return tool_input[field]
    return json.dumps(tool_input, ensure_ascii=False)


def _tool_call_outcome(record: dict, block: dict) -> tuple[str, Optional[str]]:
    """(outcome, toolDenialKind) of a tool_result block and its record."""
    denial = record.get("toolDenialKind")
    if denial == "interrupted":
        return "interrupted", denial
    if isinstance(denial, str) and denial:
        return "rejected", denial
    result = record.get("toolUseResult")
    if isinstance(result, dict) and result.get("interrupted") is True:
        return "interrupted", None
    text = truncate_result(block.get("content", ""), 200)
    if result == "User rejected tool use" or text.startswith(_REJECTED_TEXT):
        return "rejected", None
    if text.startswith("[Request interrupted by user"):
        return "interrupted", None
    if block.get("is_error"):
        if _HOOK_DENIED_RE.match(text):
            return "rejected", None
        return "error", None
    return "ok", None


def _pair_tool_result(path: Path, start: int, ceiling: int, use: dict) -> dict:
    """Find the tool_result answering one tool_use, reading forward from
    `start` (the end of the tool_use line) up to `ceiling` and at most
    TOOL_RESULT_LOOKAHEAD_BYTES. The look-ahead is independent of where a
    page stops, so a page that ends between a use and its result still
    reports the outcome.
    """
    tool_use_id = use.get("tool_use_id")
    end = min(ceiling, start + TOOL_RESULT_LOOKAHEAD_BYTES)
    if isinstance(tool_use_id, str) and tool_use_id:
        needle = tool_use_id.encode("utf-8")
        for line_start, _line_end, line in _iter_lines_with_offsets(path, start, end):
            if needle not in line or b"tool_result" not in line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if not isinstance(record, dict) or record.get("type") != "user":
                continue
            content = get_message_content(record)
            if not isinstance(content, list):
                continue
            for block in content:
                if (isinstance(block, dict) and block.get("type") == "tool_result"
                        and block.get("tool_use_id") == tool_use_id):
                    outcome, denial = _tool_call_outcome(record, block)
                    result_msg = dict_to_parsed_message(record)
                    duration = None
                    if not (use["use_missing_ts"] or result_msg.timestamp_missing):
                        duration = round(
                            (result_msg.timestamp - use["use_ts"]).total_seconds(), 3
                        )
                    return {
                        "outcome": outcome,
                        "denial_kind": denial,
                        "result_cursor": line_start,
                        "duration_s": duration,
                        "result_content": block.get("content", ""),
                    }
        unpaired = "pending" if end >= ceiling else "unknown"
    else:
        unpaired = "unknown"
    return {"outcome": unpaired, "denial_kind": None, "result_cursor": None,
            "duration_s": None, "result_content": None}


def _make_tool_call_filter(
    tool_name, tool_input: Optional[str], outcome, regex: bool,
    group_by: Optional[str], match_type, query: str,
    message_types: Optional[list[str]],
):
    """The tool-call filters search_session and search_sessions share.

    Returns None when no tool-call filter is asked for (the searches then
    match records exactly as before). Otherwise returns calls(data, path,
    line_end, ceiling) -> the record's tool calls that pass every filter:
    tool_name (exact, or any of a list), tool_input (substring, or regex
    when `regex`, over _tool_input_text), the search's own query and
    message_types over the tool_use record, then outcome from the paired
    tool_result. Each call is a dict: tool, tool_use_id, input, use_ts,
    use_missing_ts, outcome, denial_kind, result_cursor, duration_s,
    result_content.

    Raises:
        ValueError: On an unknown outcome or group_by, or a bad regex.
    """
    if group_by is not None and group_by not in TOOL_CALL_GROUP_BY:
        raise ValueError(
            f"Invalid group_by: {group_by}. Must be one of {', '.join(TOOL_CALL_GROUP_BY)}"
        )
    names = [tool_name] if isinstance(tool_name, str) else list(tool_name or [])
    outcomes = [outcome] if isinstance(outcome, str) else list(outcome or [])
    if not (names or tool_input is not None or outcomes
            or group_by in ("tool_name", "outcome")):
        return None
    bad = [o for o in outcomes if o not in TOOL_CALL_OUTCOMES]
    if bad:
        raise ValueError(
            f"Invalid outcome: {bad[0]}. Must be one of {', '.join(TOOL_CALL_OUTCOMES)}"
        )
    name_set = set(names) or None
    outcome_set = set(outcomes) or None
    input_pattern = None
    input_lower = None
    if tool_input is not None:
        if regex:
            try:
                input_pattern = re.compile(tool_input, re.IGNORECASE)
            except re.error as e:
                raise ValueError(f"Invalid tool_input regex: {e}")
        else:
            input_lower = tool_input.lower()
    record_check = match_type if (query or message_types) else None

    def calls(data: dict, path: Path, line_end: int, ceiling: int) -> list[dict]:
        if data.get("type") != "assistant":
            return []
        content = get_message_content(data)
        if not isinstance(content, list):
            return []
        found = []
        msg = None
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "tool_use":
                continue
            name = block.get("name")
            if name_set is not None and name not in name_set:
                continue
            block_input = block.get("input")
            if not isinstance(block_input, dict):
                block_input = {}
            if input_pattern is not None or input_lower is not None:
                text = _tool_input_text(name, block_input)
                if input_pattern is not None:
                    if not input_pattern.search(text):
                        continue
                elif input_lower not in text.lower():
                    continue
            if msg is None:
                if record_check is not None and record_check(data) is None:
                    return []
                msg = dict_to_parsed_message(data)
            call = {
                "tool": name,
                "tool_use_id": block.get("id"),
                "input": block_input,
                "use_ts": msg.timestamp,
                "use_missing_ts": msg.timestamp_missing,
            }
            call.update(_pair_tool_result(path, line_end, ceiling, call))
            if outcome_set is not None and call["outcome"] not in outcome_set:
                continue
            found.append(call)
        return found

    return calls


def _tool_call_fields(call: dict, previews: bool) -> dict:
    """The pairing fields a tool-call hit carries: locators and numbers,
    plus truncated input/result previews (truncate_input/truncate_result
    limits) when `previews`."""
    fields = {
        "tool_use_id": call["tool_use_id"],
        "outcome": call["outcome"],
        "result_cursor": call["result_cursor"],
        "duration_s": call["duration_s"],
    }
    if call["denial_kind"]:
        fields["denial_kind"] = call["denial_kind"]
    if previews:
        fields["input_preview"] = truncate_input(call["input"])
        content = call["result_content"]
        fields["result_preview"] = None if content is None else truncate_result(content)
    return fields


def _group_key(call: Optional[dict], group_by: str, session_id: str) -> str:
    if group_by == "session" or call is None:
        return session_id
    if group_by == "tool_name":
        return str(call["tool"])[:_GROUP_KEY_CHARS]
    return call["outcome"]


def _capped_groups(groups: Counter) -> dict:
    """count_only group_by fields: at most MAX_COUNT_GROUPS groups (largest
    first), the rest summed in groups_other."""
    ranked = sorted(groups.items(), key=lambda kv: (-kv[1], kv[0]))
    out = {"groups": dict(ranked[:MAX_COUNT_GROUPS])}
    rest = ranked[MAX_COUNT_GROUPS:]
    if rest:
        out["groups_other"] = {"groups": len(rest), "count": sum(n for _, n in rest)}
    return out


def _search_entry(
    m, match_cursor: int, format: str, query_lower: str, pattern,
    max_message_bytes: Optional[int],
) -> tuple[dict, bool]:
    """One search_session match in `format`. Returns (entry, content_was_cut)."""
    was_cut = False
    if format == "summary":
        searchable = _extract_searchable_text(m)
        preview, match_count = _match_window(searchable, query_lower, pattern)
        entry = {
            "match_cursor": match_cursor,
            "type": m.type.value,
            "tool": m.tool_name if m.tool_name else None,
            "timestamp": _ts(m),
            "ago": _ago(m),
            "preview": preview,
            "match_count": match_count,
        }
        if match_count is None:
            del entry["match_count"]
        if len(searchable) > len(preview):
            entry["full_chars"] = len(searchable)
    elif format == "text":
        text = _extract_text_blocks(m)
        text, text_cut, full_chars = _capped_text(text, max_message_bytes)
        entry = {
            "match_cursor": match_cursor,
            "type": m.type.value,
            "tool": m.tool_name if m.tool_name else None,
            "timestamp": _ts(m),
            "ago": _ago(m),
            "text": text,
        }
        if text_cut:
            entry["text_truncated"] = True
            entry["full_chars"] = full_chars
            was_cut = True
    elif format == "compact":
        entry = {
            "match_cursor": match_cursor,
            "type": m.type.value,
            "timestamp": _ts(m),
            "session_id": m.session_id,
            "tool_name": m.tool_name,
            "tool_id": m.tool_id,
        }
    else:  # full
        if isinstance(m.content.get("content"), dict) and m.content["content"].get("_truncated"):
            was_cut = True
        entry = {
            "match_cursor": match_cursor,
            "type": m.type.value,
            "timestamp": _ts(m),
            "session_id": m.session_id,
            "tool_name": m.tool_name,
            "tool_id": m.tool_id,
            "content": m.content,
        }
    if m.type == MessageType.ATTACHMENT:
        entry["attachment_type"] = attachment_type(m.content)
    return entry, was_cut


def _tool_call_page(
    session_file: Path,
    tool_calls,
    *,
    cursor: Optional[int],
    limit: int,
    mode: str,
    snapshot_at: Optional[int],
    format: str,
    query_lower: str,
    pattern,
    max_message_bytes: Optional[int],
    max_response_bytes: int,
) -> tuple[list, int, dict]:
    """One search_session content page of tool calls.

    read_page's pagination contract (byte cursor, snapshot ceiling, the
    DEFAULT_PAGE_LIMIT_BYTES scan cap once a hit is held, stop_reason),
    with every format held under max_response_bytes: a record's hits are
    kept or left whole, and the page stops BEFORE a record that would
    cross the budget (at least one record is always returned). Returns
    (matches, truncated_count, page_info dict).
    """
    start = 0 if cursor is None else max(0, int(cursor))
    file_size = session_file.stat().st_size
    if mode == "snapshot":
        echoed = snapshot_at if snapshot_at is not None else file_size
        ceiling = min(echoed, file_size)
    else:
        echoed = None
        ceiling = file_size

    matches: list[dict] = []
    truncated_count = 0
    records = 0
    used = 0
    consumed = 0
    last_end = start
    stop_reason = "eof"
    hasher = hashlib.sha1()
    for line_start, line_end, line in _iter_lines_with_offsets(session_file, start, ceiling):
        if matches and consumed + len(line) > DEFAULT_PAGE_LIMIT_BYTES:
            stop_reason = "scan_cap"
            break
        last_end = line_end
        consumed += len(line)
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        calls = tool_calls(data, session_file, line_end, ceiling)
        if not calls:
            continue
        if format == "full":
            data = _maybe_truncate_content(data, max_message_bytes)
        m = dict_to_parsed_message(data)
        entries = []
        cut = 0
        for call in calls:
            entry, was_cut = _search_entry(
                m, line_start, format, query_lower, pattern, max_message_bytes
            )
            if format == "summary" and not query_lower:
                # No query: input_preview below carries the input.
                for key in ("preview", "match_count", "full_chars"):
                    entry.pop(key, None)
            entry.update(_tool_call_fields(call, previews=(format == "summary")))
            entries.append(entry)
            cut += was_cut
        cost = sum(len(json.dumps(e, default=str)) + 2 for e in entries)
        if matches and used + cost + _WALK_ENVELOPE_RESERVE > max_response_bytes:
            stop_reason = "response_budget"
            last_end = line_start
            consumed -= len(line)
            break
        matches.extend(entries)
        truncated_count += cut
        used += cost
        records += 1
        hasher.update(line)
        if len(matches) >= limit:
            stop_reason = "limit"
            break

    has_more = last_end < ceiling
    if not has_more:
        stop_reason = "eof"
    page_info = PageInfo(
        cursor_start=start,
        cursor_end=last_end,
        next_cursor=last_end if has_more else None,
        has_more=has_more,
        mode=mode,  # type: ignore[arg-type]
        snapshot_at=echoed,
        page_bytes=consumed,
        page_messages=records,
        page_hash="sha1:" + hasher.hexdigest(),
        file_state=FileState.from_path(session_file),
        stop_reason=stop_reason,
    ).to_dict()
    return matches, truncated_count, page_info


@mcp.tool()
def search_session(
    session_id: str,
    query: str = "",
    message_types: Optional[list[str]] = None,
    limit: int = 20,
    format: str = "summary",
    regex: bool = False,
    project_path: Optional[str] = None,
    cursor: Optional[int] = None,
    mode: str = "snapshot",
    snapshot_at: Optional[int] = None,
    max_message_bytes: Optional[int] = 65536,
    max_response_bytes: int = 65536,
    count_only: bool = False,
    max_seconds: float = 10.0,
    tool_name: Optional[str | list[str]] = None,
    tool_input: Optional[str] = None,
    outcome: Optional[str | list[str]] = None,
    group_by: Optional[str] = None,
) -> dict:
    """Search message content within a session (paginated). Formats:
    summary (preview CENTERED ON THE MATCH + match_count) | text (full
    extracted text of each matching record) | full (raw records, capped) |
    compact (metadata only).

    Pagination contract identical to query_session: opaque byte-offset
    cursor, snapshot/live modes, page_info envelope (stop_reason says why
    a page ended).

    Every page reports coverage: `scanned_bytes` (the file offset the scan
    reached), `total_bytes` (the end of the searched window: the snapshot
    ceiling, or the file size in live mode) and `complete` (the scan
    reached the end). An empty page carries a `note`: "no matches" only
    when the whole window was scanned; otherwise it names the scanned part
    and the cursor to resume from. A page that stopped early is NOT an
    answer about the rest of the file.

    count_only=True returns NO content: {total_matches, by_type,
    scanned_bytes, total_bytes, complete, page_info}. total_matches counts
    matching records; by_type keys are the message types the content
    formats report. The scan runs until EOF or `max_seconds`
    (stop_reason="time_budget"); resume with cursor=page_info.next_cursor
    and snapshot_at=page_info.snapshot_at, then ADD the counts across calls.

    Each returned match carries `match_cursor` -- the byte offset where
    that record lives in the file. Use it with query_session(cursor=...,
    limit=1) to fetch the record whole or its surrounding context.

    Tool-call filters (tool_name, tool_input, outcome, or group_by
    tool_name|outcome) make each hit ONE tool call: the tool_use record
    (match_cursor) paired by tool_use_id with its tool_result
    (result_cursor), carrying tool_use_id, outcome, duration_s and, when
    the harness recorded one, denial_kind. format="summary" adds
    input_preview and result_preview (truncate_input/truncate_result
    limits) and keeps preview/match_count only when a query is given;
    other formats add locators only. The paired result is looked
    for up to 1 MiB past the tool_use, past the page's end but never past
    the snapshot ceiling. outcome is ok | error | rejected (a user or a
    PreToolUse hook/permission rule refused it) | interrupted | pending
    (no result before the window end) | unknown (none within 1 MiB).
    Every format stays under max_response_bytes in this mode.
    count_only with group_by=tool_name|outcome|session adds `groups`
    ({key: count}, at most 50; the rest summed in `groups_other`).

    Args:
        session_id: Session UUID to search.
        query: Search string (case-insensitive substring by default).
            "" matches every record (or every tool call).
        message_types: Filter to specific message types before searching
            (facet-aware; see query_session).
        limit: Max matches per page (default 20).
        format: "summary" | "text" | "full" | "compact" (see first line).
        regex: If True, treat query as a Python re pattern.
        project_path: Optional project path to locate session file.
        cursor: Byte offset to resume scanning from. None = start of file.
        mode: 'snapshot' (default) or 'live'.
        snapshot_at: Snapshot ceiling from a prior page_info; echo back.
        max_message_bytes: Per-record content cap for format='full' /
            per-record text cap for format='text'. Default 64 KB; None
            disables (single-record drill-down escape hatch).
        max_response_bytes: Total-page payload budget for content-bearing
            formats (text/full); see query_session. Default 64 KB.
        count_only: If True, count matches instead of returning them
            (format, limit and the byte caps do not apply).
        max_seconds: Time budget for one count_only call (default 10,
            clamped to 0-60). Ignored for content pages.
        tool_name: Only tool calls of this tool, or of any in a list
            (exact names: "Bash", "Edit", "mcp__server__tool").
        tool_input: Only tool calls whose input matches: case-insensitive
            substring, or a pattern when `regex`. Matched against Bash /
            PowerShell `command`, Edit / Write / Read `file_path`,
            NotebookEdit `notebook_path`, else the whole input as JSON.
        outcome: Only tool calls with this outcome, or any in a list.
        group_by: With count_only: "tool_name" | "outcome" | "session".

    Returns:
        Dict with `matches` array, `page_info` envelope and the coverage
        fields; a `hint` key appears only when content was truncated.

    Raises:
        ValueError: If session not found, regex invalid, or
            mode/format/outcome/group_by invalid.
    """
    new_request_context()
    if format not in ("summary", "compact", "full", "text"):
        raise ValueError(
            f"Invalid format: {format}. Must be 'summary', 'text', 'full', or 'compact'"
        )
    if mode not in ("snapshot", "live"):
        raise ValueError(f"Invalid mode: {mode}. Must be 'snapshot' or 'live'")
    if group_by is not None and not count_only:
        raise ValueError("group_by needs count_only=True")

    session_file = get_session_file_path(session_id, project_path)
    if session_file is None:
        session_file = find_session_file(session_id)
    if session_file is None:
        raise ValueError(f"Session file not found for session_id: {session_id}")

    # Filter combines type predicate AND content match. read_page treats
    # non-matches as "advance cursor, don't yield" -- giving us a search
    # that paginates over MATCHES while linearly scanning the file.
    _match_type, query_lower, pattern = _make_search_matcher(query, regex, message_types)
    tool_calls = _make_tool_call_filter(
        tool_name, tool_input, outcome, regex, group_by, _match_type, query, message_types
    )

    def _filter(data: dict) -> bool:
        return _match_type(data) is not None

    if count_only:
        return _count_search_matches(
            session_file,
            query,
            _match_type,
            cursor=cursor,
            mode=mode,
            snapshot_at=snapshot_at,
            max_seconds=max_seconds,
            tool_calls=tool_calls,
            group_by=group_by,
            session_id=session_id,
        )

    if tool_calls is not None:
        result_matches, truncated_count, page_info = _tool_call_page(
            session_file,
            tool_calls,
            cursor=cursor,
            limit=limit,
            mode=mode,
            snapshot_at=snapshot_at,
            format=format,
            query_lower=query_lower,
            pattern=pattern,
            max_message_bytes=max_message_bytes,
            max_response_bytes=max_response_bytes,
        )
    else:
        content_bearing = format in ("full", "text")
        page = read_page(
            session_file,
            cursor=cursor,
            limit=limit,
            mode=mode,  # type: ignore[arg-type]
            snapshot_at=snapshot_at,
            filter_fn=_filter,
            max_message_bytes=max_message_bytes,
            apply_message_cap=(format == "full"),
            response_byte_budget=(max_response_bytes if content_bearing else None),
        )

        truncated_count = 0
        result_matches = []
        for data, match_cursor in zip(page.messages, page.offsets):
            entry, was_cut = _search_entry(
                dict_to_parsed_message(data), match_cursor, format,
                query_lower, pattern, max_message_bytes,
            )
            truncated_count += was_cut
            result_matches.append(entry)
        page_info = page.page_info.to_dict()

    result = {
        "query": query,
        "matches": result_matches,
        "page_info": page_info,
    }
    coverage = _search_coverage(page_info)
    result.update(coverage)
    note = _coverage_note(len(result_matches), page_info, coverage)
    if note:
        result["note"] = note
    hint = _content_hint(format, truncated_count)
    if hint:
        result["hint"] = hint
    return result


# Hard ceiling on one count_only call, whatever max_seconds asks for.
MAX_COUNT_SECONDS = 60.0


def _search_coverage(page_info: dict) -> dict:
    """Coverage fields for a search page: how much of the window was read.

    scanned_bytes = the file offset the scan reached (cursor_end);
    total_bytes = the end of the searched window (snapshot ceiling, or the
    file size in live mode); complete = the scan reached that end.
    """
    complete = not page_info["has_more"]
    file_size = page_info["file_state"]["size_bytes"]
    if page_info["snapshot_at"] is not None:
        total = min(page_info["snapshot_at"], file_size)
    elif complete:
        # Live mode: the ceiling was the size when the scan began.
        total = page_info["cursor_end"]
    else:
        total = file_size
    scanned = min(page_info["cursor_end"], total)
    if complete:
        scanned = total
    return {"scanned_bytes": scanned, "total_bytes": total, "complete": complete}


def _coverage_note(
    n_matches: int, page_info: dict, coverage: dict, counting: bool = False
) -> Optional[str]:
    """State what an empty page (or a partial count) does and does not cover."""
    if coverage["complete"]:
        if n_matches:
            return None
        if page_info["cursor_start"] == 0:
            return "no matches"
        return f"no matches from cursor {page_info['cursor_start']} to the end"
    scanned_part = (
        f"bytes {page_info['cursor_start']}-{coverage['scanned_bytes']} "
        f"of {coverage['total_bytes']}"
    )
    if n_matches:
        if not counting:
            return None
        return (
            f"partial: {scanned_part} scanned; resume with "
            f"cursor={page_info['next_cursor']} and add the counts"
        )
    return (
        f"no matches in the scanned part ({scanned_part}); resume with "
        f"cursor={page_info['next_cursor']}"
    )


def _count_search_matches(
    session_file: Path,
    query: str,
    match_type,
    *,
    cursor: Optional[int],
    mode: str,
    snapshot_at: Optional[int],
    max_seconds: float,
    tool_calls=None,
    group_by: Optional[str] = None,
    session_id: str = "",
) -> dict:
    """count_only scan for search_session: numbers and locators, no content.

    Scans from `cursor` toward the window end, counting records that
    `match_type` accepts (or, with `tool_calls`, the tool calls it
    returns), until EOF or the time budget runs out. At least one line is
    scanned per call, so resuming always makes progress. `group_by` adds
    capped `groups` counts.
    """
    start = 0 if cursor is None else max(0, int(cursor))
    file_size = session_file.stat().st_size
    if mode == "snapshot":
        echoed = snapshot_at if snapshot_at is not None else file_size
        ceiling = min(echoed, file_size)
    else:
        echoed = None
        ceiling = file_size

    budget = min(max(float(max_seconds), 0.0), MAX_COUNT_SECONDS)
    deadline = time.monotonic() + budget
    by_type: Counter = Counter()
    groups: Counter = Counter()
    last_end = start
    scanned = 0
    stop_reason = "eof"
    for line_start, line_end, line_bytes in _iter_lines_with_offsets(
        session_file, start, ceiling
    ):
        if scanned and time.monotonic() >= deadline:
            stop_reason = "time_budget"
            break
        last_end = line_end
        scanned += len(line_bytes)
        try:
            data = json.loads(line_bytes)
        except json.JSONDecodeError:
            continue
        if tool_calls is not None:
            if not isinstance(data, dict):
                continue
            for call in tool_calls(data, session_file, line_end, ceiling):
                by_type[MessageType.TOOL_USE.value] += 1
                if group_by:
                    groups[_group_key(call, group_by, session_id)] += 1
            continue
        mtype = match_type(data)
        if mtype is not None:
            by_type[mtype] += 1
            if group_by:
                groups[_group_key(None, group_by, session_id)] += 1

    has_more = last_end < ceiling
    if not has_more:
        stop_reason = "eof"
    page_info = PageInfo(
        cursor_start=start,
        cursor_end=last_end,
        next_cursor=last_end if has_more else None,
        has_more=has_more,
        mode=mode,  # type: ignore[arg-type]
        snapshot_at=echoed,
        page_bytes=scanned,
        page_messages=0,
        page_hash="sha1:" + hashlib.sha1(b"").hexdigest(),
        file_state=FileState.from_path(session_file),
        stop_reason=stop_reason,
    ).to_dict()
    total_matches = sum(by_type.values())
    result = {
        "query": query,
        "total_matches": total_matches,
        "by_type": dict(sorted(by_type.items())),
    }
    if group_by:
        result["group_by"] = group_by
        result.update(_capped_groups(groups))
    coverage = _search_coverage(page_info)
    result.update(coverage)
    result["page_info"] = page_info
    note = _coverage_note(total_matches, page_info, coverage, counting=True)
    if note:
        result["note"] = note
    return result


# search_sessions walk cursor: "ss1.<state>.<done>", both parts base64url
# without padding. <state> is JSON: a = walk start (epoch seconds; anchors
# the days window for every page), f = fingerprint of the search arguments,
# s/e = session id and encoded dir of the session the page stopped inside
# (null when it stopped between sessions), o/c = byte offset and snapshot
# ceiling inside it, b = bytes of the sessions already finished. <done> =
# a 4-byte key per finished session, so a session that moves in
# list_sessions order while the walk runs is still scanned exactly once.
_WALK_CURSOR_VERSION = "ss1"
_WALK_KEY_BYTES = 4
MAX_SEARCH_REGEX_CHARS = 512
DEFAULT_WALK_SCAN_BYTES = 256 * 1024 * 1024
# Response bytes held back for the envelope (coverage, page_info, note).
_WALK_ENVELOPE_RESERVE = 2048


def _walk_key(encoded_dir: str, session_id: str) -> bytes:
    digest = hashlib.sha1(f"{encoded_dir}/{session_id}".encode("utf-8")).digest()
    return digest[:_WALK_KEY_BYTES]


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _encode_walk_cursor(state: dict, done: set) -> str:
    head = _b64e(json.dumps(state, separators=(",", ":")).encode("utf-8"))
    return f"{_WALK_CURSOR_VERSION}.{head}.{_b64e(b''.join(sorted(done)))}"


def _decode_walk_cursor(cursor: str) -> tuple[dict, set]:
    """Parse a search_sessions cursor into (state, done keys)."""
    try:
        version, head, body = cursor.split(".")
        if version != _WALK_CURSOR_VERSION:
            raise ValueError(version)
        state = json.loads(_b64d(head))
        raw = _b64d(body)
        if not isinstance(state, dict) or len(raw) % _WALK_KEY_BYTES:
            raise ValueError("shape")
        if not isinstance(state["a"], (int, float)) or not isinstance(state["f"], str):
            raise ValueError("a/f")
        for key in ("o", "b"):
            if not isinstance(state[key], int) or state[key] < 0:
                raise ValueError(key)
        for key in ("s", "e"):
            if state[key] is not None and not isinstance(state[key], str):
                raise ValueError(key)
        if state["c"] is not None and not isinstance(state["c"], int):
            raise ValueError("c")
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ValueError(
            "Invalid cursor for search_sessions: pass page_info.next_cursor "
            "from a previous search_sessions page unchanged"
        )
    done = {raw[i:i + _WALK_KEY_BYTES] for i in range(0, len(raw), _WALK_KEY_BYTES)}
    return state, done


def _walk_sessions(
    as_of: float,
    days: int,
    project_filter: Optional[str],
    cwd: Optional[str],
    since: Optional[str],
    until: Optional[str],
) -> list[dict]:
    """The sessions a search_sessions walk covers, in list_sessions order.

    Selection is list_sessions' own (project_filter, cwd, since, until).
    The `days` window is anchored at the walk's start (as_of), not at each
    call, so a resumed walk keeps the cutoff it began with.
    """
    lister = getattr(list_sessions, "fn", list_sessions)
    explicit = since is not None or until is not None
    span = days
    if not explicit:
        span = days + int(max(0.0, time.time() - as_of) // 86400) + 1
    rows = lister(
        days=span, project_filter=project_filter, limit=10**9,
        cwd=cwd, since=since, until=until,
    )["sessions"]
    if explicit:
        return rows
    cutoff = as_of - days * 86400
    return [r for r in rows if datetime.fromisoformat(r["last_modified"]).timestamp() >= cutoff]


@mcp.tool()
def search_sessions(
    query: str = "",
    regex: bool = False,
    days: int = 7,
    project_filter: Optional[str] = None,
    message_types: Optional[list[str]] = None,
    limit: int = 50,
    cursor: Optional[str] = None,
    cwd: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
    count_only: bool = False,
    max_seconds: float = 10.0,
    max_scan_bytes: int = DEFAULT_WALK_SCAN_BYTES,
    max_response_bytes: int = 65536,
    tool_name: Optional[str | list[str]] = None,
    tool_input: Optional[str] = None,
    outcome: Optional[str | list[str]] = None,
    group_by: Optional[str] = None,
) -> dict:
    """Search many sessions in one call, grouped by session (paginated).

    Walks the sessions list_sessions selects (same filters, same order:
    last_modified desc, session_id asc) and matches records with the same
    rule as search_session, so a count here equals the sum of
    search_session counts over the same sessions.

    Content pages return `sessions`: [{session_id, project_path,
    encoded_dir, last_modified, matches: [{match_cursor, type, tool,
    timestamp, preview, match_count}]}]. A preview is centered on the
    match; fetch the whole record with query_session(session_id,
    cursor=match_cursor, limit=1).

    count_only=True returns NO content: {total_matches, by_type, sessions:
    [{session_id, project_path, encoded_dir, total_matches, by_type}]}.
    At most `limit` session rows; the rest are summed in `other`. A row
    marked `partial` covers only part of that session; ADD the counts
    across pages.

    Every page reports coverage: sessions_scanned / sessions_in_window,
    scanned_bytes / total_bytes and `complete`. "no matches" is stated only
    when the walk is complete. A page stops at `limit` matches,
    max_response_bytes, max_scan_bytes or max_seconds (page_info.stop_reason:
    limit | response_budget | scan_cap | time_budget | eof); resume with
    cursor=page_info.next_cursor. The cursor names the session the page
    stopped in and the byte offset inside it; sessions already finished are
    never rescanned, and each session is read up to its size when the walk
    reached it.

    Tool-call filters (tool_name, tool_input, outcome, or group_by
    tool_name|outcome) take the same values as in search_session and make
    each match ONE tool call: the tool_use record (match_cursor) paired
    with its tool_result (result_cursor), carrying tool_use_id, outcome,
    duration_s, input_preview, result_preview and, when the harness
    recorded one, denial_kind (preview and match_count only when a query
    is given). count_only with group_by=tool_name|outcome|
    session adds `groups` ({key: count} over this page, at most 50; the
    rest summed in `groups_other`); ADD them across pages.

    Args:
        query: Search string (case-insensitive substring by default).
            "" matches every record (or every tool call).
        regex: If True, treat query and tool_input as Python re patterns
            (max 512 chars each).
        days: Lookback in days, anchored at the walk's first page (default 7).
            Ignored when `since` or `until` is given.
        project_filter: Substring of the project path (see list_sessions).
        message_types: Filter to message types before matching (facet-aware,
            as search_session).
        limit: Max matches per content page, or max session rows per count
            page (default 50).
        cursor: page_info.next_cursor of the previous page. None = start.
        cwd: Substring of the session's recorded cwd (see list_sessions).
        since: ISO-8601; sessions whose last record is at or after it.
        until: ISO-8601; sessions whose first record is at or before it.
        count_only: Count matches per session instead of returning them.
        max_seconds: Time budget for one call (default 10, clamped to 0-60).
        max_scan_bytes: Raw bytes one call may read (default 256 MiB).
        max_response_bytes: Payload budget for one page (default 64 KB).
        tool_name: Only tool calls of this tool, or of any in a list.
        tool_input: Only tool calls whose input matches (see search_session).
        outcome: Only tool calls with this outcome, or any in a list:
            ok | error | rejected | interrupted | pending | unknown.
        group_by: With count_only: "tool_name" | "outcome" | "session".

    Raises:
        ValueError: If the regex is invalid or too long, the cursor is
            malformed or belongs to a different search, or outcome/group_by
            is invalid.
    """
    new_request_context()
    if regex and len(query) > MAX_SEARCH_REGEX_CHARS:
        raise ValueError(
            f"Regex pattern too long: {len(query)} chars (max {MAX_SEARCH_REGEX_CHARS})"
        )
    if regex and tool_input is not None and len(tool_input) > MAX_SEARCH_REGEX_CHARS:
        raise ValueError(
            f"tool_input pattern too long: {len(tool_input)} chars "
            f"(max {MAX_SEARCH_REGEX_CHARS})"
        )
    if group_by is not None and not count_only:
        raise ValueError("group_by needs count_only=True")
    match_type, query_lower, pattern = _make_search_matcher(query, regex, message_types)
    tool_calls = _make_tool_call_filter(
        tool_name, tool_input, outcome, regex, group_by, match_type, query, message_types
    )
    search_args = [query, regex, sorted(message_types or []), days, project_filter, cwd,
                   since, until]
    if tool_calls is not None or group_by is not None:
        names = [tool_name] if isinstance(tool_name, str) else sorted(tool_name or [])
        outcomes = [outcome] if isinstance(outcome, str) else sorted(outcome or [])
        search_args.append([names, tool_input, outcomes, group_by])
    fingerprint = hashlib.sha1(json.dumps(search_args).encode("utf-8")).hexdigest()[:12]

    if cursor:
        state, done = _decode_walk_cursor(cursor)
        if state["f"] != fingerprint:
            raise ValueError(
                "cursor belongs to a different search_sessions search; resume "
                "with the same query, filters and days, or start without a cursor"
            )
    else:
        state = {"a": round(time.time(), 3), "f": fingerprint,
                 "s": None, "e": None, "o": 0, "c": None, "b": 0}
        done = set()
    as_of = state["a"]

    rows = _walk_sessions(as_of, days, project_filter, cwd, since, until)
    current = None
    if state["s"] is not None:
        for r in rows:
            if r["session_id"] == state["s"] and r["encoded_dir"] == state["e"]:
                current = r
                break
    pending = [] if current is None else [current]
    pending += [
        r for r in rows
        if r is not current and _walk_key(r["encoded_dir"], r["session_id"]) not in done
    ]
    in_window = len(done) + len(pending)

    budget = min(max(float(max_seconds), 0.0), MAX_COUNT_SECONDS)
    deadline = time.monotonic() + budget
    scan_budget = max(1, int(max_scan_bytes))
    limit = max(1, int(limit))
    # The cursor grows with the walk; hold back room for it and the envelope.
    reserve = _WALK_ENVELOPE_RESERVE + 6 * in_window + len(query.encode("utf-8"))
    if group_by:
        reserve += _GROUPS_RESERVE
    projects = get_claude_projects_dir()

    groups: list[dict] = []
    call_groups: Counter = Counter()
    other = {"sessions": 0, "total_matches": 0}
    by_type: Counter = Counter()
    page_matches = 0
    used = 0
    scanned = 0
    lines = 0
    done_bytes = state["b"]
    stop_reason = "eof"
    stopped = False
    pause = None  # (row, offset, ceiling) when the page stops inside a session
    next_index = len(pending)

    for index, row in enumerate(pending):
        key = _walk_key(row["encoded_dir"], row["session_id"])
        path = projects / row["encoded_dir"] / f"{row['session_id']}.jsonl"
        try:
            size = path.stat().st_size
        except OSError:
            done.add(key)
            continue
        if row is current:
            start = state["o"]
            ceiling = size if state["c"] is None else min(state["c"], size)
        else:
            start, ceiling = 0, size
        pos = start
        group = None
        session_counts: Counter = Counter()
        try:
            for line_start, line_end, line in _iter_lines_with_offsets(path, start, ceiling):
                if lines:
                    if time.monotonic() >= deadline:
                        stop_reason = "time_budget"
                    elif scanned + len(line) > scan_budget:
                        stop_reason = "scan_cap"
                    if stop_reason != "eof":
                        stopped = True
                        pos = line_start
                        break
                lines += 1
                scanned += len(line)
                pos = line_end
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(data, dict):
                    continue
                if tool_calls is not None:
                    calls = tool_calls(data, path, line_end, ceiling)
                    if not calls:
                        continue
                    mtype = MessageType.TOOL_USE.value
                else:
                    mtype = match_type(data)
                    if mtype is None:
                        continue
                    calls = [None]
                if count_only:
                    session_counts[mtype] += len(calls)
                    if group_by:
                        for call in calls:
                            call_groups[_group_key(call, group_by, row["session_id"])] += 1
                    continue
                m = dict_to_parsed_message(data)
                preview, match_count = _match_window(
                    _extract_searchable_text(m), query_lower, pattern
                )
                entries = []
                for call in calls:
                    entry = {
                        "match_cursor": line_start,
                        "type": m.type.value,
                        "tool": m.tool_name if m.tool_name else None,
                        "timestamp": _ts(m),
                        "preview": preview,
                        "match_count": match_count,
                    }
                    if match_count is None:
                        del entry["match_count"]
                    if m.type == MessageType.ATTACHMENT:
                        entry["attachment_type"] = attachment_type(m.content)
                    if call is not None:
                        if not query:
                            entry.pop("preview", None)
                            entry.pop("match_count", None)
                        entry.update(_tool_call_fields(call, previews=True))
                    entries.append(entry)
                cost = sum(len(json.dumps(e)) + 2 for e in entries)
                header = None
                if group is None:
                    header = {
                        "session_id": row["session_id"],
                        "project_path": row["project_path"],
                        "encoded_dir": row["encoded_dir"],
                        "last_modified": row["last_modified"],
                        "matches": [],
                    }
                    cost += len(json.dumps(header)) + 2
                if page_matches and used + cost + reserve > max_response_bytes:
                    stop_reason = "response_budget"
                    stopped = True
                    pos = line_start
                    break
                if header is not None:
                    group = header
                    groups.append(group)
                group["matches"].extend(entries)
                used += cost
                page_matches += len(entries)
                if page_matches >= limit:
                    stop_reason = "limit"
                    stopped = True
                    break
        except OSError:
            pos = ceiling

        if session_counts:
            total = sum(session_counts.values())
            by_type.update(session_counts)
            count_row = {
                "session_id": row["session_id"],
                "project_path": row["project_path"],
                "encoded_dir": row["encoded_dir"],
                "total_matches": total,
                "by_type": dict(sorted(session_counts.items())),
            }
            if start > 0 or (stopped and pos < ceiling):
                count_row["partial"] = True
            cost = len(json.dumps(count_row)) + 2
            if len(groups) < limit and used + cost + reserve <= max_response_bytes:
                groups.append(count_row)
                used += cost
            else:
                other["sessions"] += 1
                other["total_matches"] += total

        if pos >= ceiling:
            done.add(key)
            done_bytes += ceiling
        else:
            pause = (row, pos, ceiling)
        if stopped:
            next_index = index + 1
            break

    remaining = pending[next_index:]
    has_more = pause is not None or bool(remaining)
    if not has_more:
        stop_reason = "eof"
    scanned_bytes = done_bytes + (pause[1] if pause else 0)
    total_bytes = (done_bytes + (pause[2] if pause else 0)
                   + sum(r["size_bytes"] for r in remaining))

    next_cursor = None
    if has_more:
        nstate = dict(state)
        nstate.update(s=None, e=None, o=0, c=None, b=done_bytes)
        if pause is not None:
            prow, poff, pceil = pause
            nstate.update(s=prow["session_id"], e=prow["encoded_dir"], o=poff, c=pceil)
        next_cursor = _encode_walk_cursor(nstate, done)

    result: dict = {"query": query}
    if count_only:
        n_found = sum(by_type.values())
        result["total_matches"] = n_found
        result["by_type"] = dict(sorted(by_type.items()))
        result["sessions"] = groups
        if other["sessions"]:
            result["other"] = other
        if group_by:
            result["group_by"] = group_by
            result.update(_capped_groups(call_groups))
    else:
        n_found = page_matches
        result["sessions"] = groups
        result["match_count"] = page_matches
    result.update({
        "sessions_scanned": len(done),
        "sessions_in_window": in_window,
        "scanned_bytes": scanned_bytes,
        "total_bytes": total_bytes,
        "complete": not has_more,
    })
    result["page_info"] = {
        "next_cursor": next_cursor,
        "has_more": has_more,
        "stop_reason": stop_reason,
        "as_of": datetime.fromtimestamp(as_of, tz=timezone.utc).isoformat(),
        "page_bytes": scanned,
        "page_matches": n_found,
    }
    part = (f"{len(done)} of {in_window} sessions, "
            f"{scanned_bytes} of {total_bytes} bytes")
    note = None
    if not has_more:
        if in_window == 0:
            note = "no sessions in the window"
        elif n_found == 0:
            note = "no matches in the rest of the walk" if cursor else "no matches"
    elif n_found == 0:
        note = (f"no matches in the scanned part ({part}); resume with "
                f"cursor=page_info.next_cursor")
    elif count_only:
        note = (f"partial: {part} scanned; resume with "
                f"cursor=page_info.next_cursor and add the counts")
    if note:
        result["note"] = note
    return result


# session_timeline rows are copied from harness-written records, keyed on
# the shapes measured in real transcripts (CLI 2.1.296-2.1.299):
#   compaction    {"type": "system", "subtype": "compact_boundary",
#                  "compactMetadata": {"trigger", "preTokens", "postTokens", ...}}
#   clear/resume  {"type": "attachment", "attachment": {"hookEvent": "SessionStart",
#                  "hookName": "SessionStart:clear" | "SessionStart:resume",
#                  "toolUseID": ...}}
# SessionStart:startup is a session's birth, not a boundary, and
# SessionStart:compact is the same event as its compact_boundary record,
# so neither becomes a row.
_TIMELINE_HOOK_KINDS = {
    "SessionStart:clear": "clear",
    "SessionStart:resume": "resume",
}
_TIMELINE_COMPACT_FIELDS = ("trigger", "preTokens", "postTokens")
_TIMELINE_USAGE_FIELDS = (
    "input_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "output_tokens",
)
# Held back from max_response_bytes for the envelope, so the whole
# response -- not only the rows -- stays under the budget.
_TIMELINE_ENVELOPE_RESERVE = 1024
# A line carrying none of these markers cannot be a row, so it is never
# json-decoded (a boundaries-only page scans the whole file).
_TIMELINE_BOUNDARY_MARKERS = (b'"compact_boundary"', b'"SessionStart')
_TIMELINE_USAGE_MARKER = b'"assistant"'


def _timeline_row(
    data: dict, offset: int, include_usage: bool
) -> Optional[tuple[dict, Optional[tuple[str, Optional[str]]]]]:
    """Return (row, dedupe_key) when a record is a timeline row, else None.

    dedupe_key is (family, id): records sharing one id are one row. One
    assistant message is written as several records (one per content
    block) that repeat the same usage; one SessionStart event writes one
    attachment per configured hook command, sharing a toolUseID.
    """
    rtype = data.get("type")
    if rtype == "system" and data.get("subtype") == "compact_boundary":
        row = {"kind": "compaction", "timestamp": data.get("timestamp"), "offset": offset}
        meta = data.get("compactMetadata")
        if isinstance(meta, dict):
            for key in _TIMELINE_COMPACT_FIELDS:
                if key in meta:
                    row[key] = meta[key]
        return row, None
    if rtype == "attachment":
        att = data.get("attachment")
        if isinstance(att, dict) and att.get("hookEvent") == "SessionStart":
            kind = _TIMELINE_HOOK_KINDS.get(att.get("hookName"))
            if kind:
                row = {
                    "kind": kind,
                    "timestamp": data.get("timestamp"),
                    "offset": offset,
                    "hook_name": att.get("hookName"),
                }
                return row, ("hook", att.get("toolUseID"))
        return None
    if include_usage and rtype == "assistant":
        msg = data.get("message")
        if isinstance(msg, dict) and isinstance(msg.get("usage"), dict):
            usage = msg["usage"]
            row = {
                "kind": "usage",
                "timestamp": data.get("timestamp"),
                "offset": offset,
                "message_id": msg.get("id"),
                "model": msg.get("model"),
            }
            for key in _TIMELINE_USAGE_FIELDS:
                if key in usage:
                    row[key] = usage[key]
            return row, ("usage", msg.get("id"))
    return None


def _scan_timeline(
    path: Path,
    *,
    cursor: Optional[int],
    limit: int,
    mode: str,
    snapshot_at: Optional[int],
    include_usage: bool,
    row_budget: int,
) -> tuple[list[dict], PageInfo]:
    """Scan one page of timeline rows with read_page's envelope semantics.

    Unlike read_page there is no raw-bytes scan cap: rows are small and
    sparse, so a page runs to the snapshot ceiling unless `limit` or
    `row_budget` ends it. A page ends BEFORE the row that does not fit,
    so next_cursor always lands on a new row (never mid-message).
    """
    start_offset = 0 if cursor is None else max(0, int(cursor))
    current_size = path.stat().st_size
    if mode == "snapshot":
        echoed_snapshot = snapshot_at if snapshot_at is not None else current_size
        ceiling = min(echoed_snapshot, current_size)
    else:
        echoed_snapshot = None
        ceiling = current_size

    markers = _TIMELINE_BOUNDARY_MARKERS
    if include_usage:
        markers = markers + (_TIMELINE_USAGE_MARKER,)

    rows: list[dict] = []
    hasher = hashlib.sha1()
    last_key: dict[str, str] = {}
    scanned = 0
    row_bytes = 0
    last_line_end = start_offset
    stop_reason = "eof"

    for line_start, line_end, line in _iter_lines_with_offsets(path, start_offset, ceiling):
        hit = None
        if any(m in line for m in markers):
            try:
                hit = _timeline_row(json.loads(line), line_start, include_usage)
            except json.JSONDecodeError:
                hit = None
        if hit is not None:
            row, key = hit
            if key is not None and key[1] is not None and last_key.get(key[0]) == key[1]:
                hit = None
        if hit is None:
            scanned += len(line)
            last_line_end = line_end
            continue
        charge = len(json.dumps(row)) + 2
        if rows and len(rows) >= limit:
            stop_reason = "limit"
            break
        if rows and row_bytes + charge > row_budget:
            stop_reason = "response_budget"
            break
        rows.append(row)
        row_bytes += charge
        hasher.update(line)
        scanned += len(line)
        last_line_end = line_end
        if key is not None and key[1] is not None:
            last_key[key[0]] = key[1]

    has_more = last_line_end < ceiling
    if not has_more:
        stop_reason = "eof"
    page_info = PageInfo(
        cursor_start=start_offset,
        cursor_end=last_line_end,
        next_cursor=last_line_end if has_more else None,
        has_more=has_more,
        mode=mode,  # type: ignore[arg-type]
        snapshot_at=echoed_snapshot,
        page_bytes=scanned,
        page_messages=len(rows),
        page_hash="sha1:" + hasher.hexdigest(),
        file_state=FileState.from_path(path),
        stop_reason=stop_reason,
    )
    return rows, page_info


@mcp.tool()
def session_timeline(
    session_id: str,
    project_path: Optional[str] = None,
    include_usage: bool = False,
    cursor: Optional[int] = None,
    limit: int = 50,
    mode: str = "snapshot",
    snapshot_at: Optional[int] = None,
    max_response_bytes: int = 65536,
) -> dict:
    """List a session's boundaries: compactions, /clear and resumes (paginated).

    Each row is copied from one harness-written record -- kind, timestamp,
    offset (the record's byte offset; drill in with query_session(
    cursor=offset, limit=1)) and, for a compaction, compactMetadata's
    trigger / preTokens / postTokens. Nothing is inferred: the tool does not
    judge how a session ended.

    Kinds and their source records:
        compaction: system record, subtype "compact_boundary".
        clear / resume: the SessionStart hook attachment whose hookName is
            "SessionStart:clear" / "SessionStart:resume" (copied as
            hook_name). The harness writes it only when a SessionStart hook
            is configured; without one these boundaries are not recorded. A
            /clear is recorded in the session it STARTS, not the cleared one.
        usage (only with include_usage=True): one row per assistant message
            (message.id), copying message.usage's input_tokens,
            cache_creation_input_tokens, cache_read_input_tokens and
            output_tokens.

    Pagination contract identical to query_session (opaque byte-offset
    cursor, snapshot/live modes, page_info envelope). A page ends at
    `limit` rows or when the response would exceed max_response_bytes
    (page_info.stop_reason; "eof" means done).

    Args:
        session_id: Session UUID.
        project_path: Optional project path to locate the session file.
        include_usage: Add per-assistant-message usage rows. Default False.
        cursor: Byte offset to resume from. None = start of file.
        limit: Max rows per page (default 50).
        mode: 'snapshot' (default) or 'live'.
        snapshot_at: Snapshot ceiling from a prior page_info; echo back.
        max_response_bytes: Budget for the whole response. Minimum 2048.

    Returns:
        Dict with `session_id`, `timeline` (rows in file order) and
        `page_info`.

    Raises:
        ValueError: If session_id / mode / limit / max_response_bytes invalid.
        FileNotFoundError: If the session file doesn't exist.
    """
    if not session_id:
        raise ValueError("session_id cannot be empty")
    if mode not in ("snapshot", "live"):
        raise ValueError(f"Invalid mode: {mode}. Must be 'snapshot' or 'live'")
    if limit < 1:
        raise ValueError(f"Invalid limit: {limit}. Must be at least 1")
    if max_response_bytes < 2 * _TIMELINE_ENVELOPE_RESERVE:
        raise ValueError(
            f"Invalid max_response_bytes: {max_response_bytes}. "
            f"Must be at least {2 * _TIMELINE_ENVELOPE_RESERVE}"
        )

    session_file = get_session_file_path(session_id, project_path)
    if session_file is None:
        session_file = find_session_file(session_id)
    if session_file is None:
        raise FileNotFoundError(f"Session file not found for session_id: {session_id}")

    rows, page_info = _scan_timeline(
        session_file,
        cursor=cursor,
        limit=limit,
        mode=mode,
        snapshot_at=snapshot_at,
        include_usage=include_usage,
        row_budget=max_response_bytes - _TIMELINE_ENVELOPE_RESERVE,
    )
    return {
        "session_id": session_id,
        "timeline": rows,
        "page_info": page_info.to_dict(),
    }


VALID_SUMMARY_INCLUDES = {
    "counts",         # cheap, on by default
    "duration",       # cheap, on by default
    "tools_used",     # bounded by distinct tool count, cheap
    "user_prompts",   # potentially large -> capped
    "files_modified", # potentially large -> capped
    "files_read",     # potentially large -> capped
    "errors",         # potentially large -> capped
}
DEFAULT_SUMMARY_INCLUDES = ["counts", "duration", "tools_used"]

# In single mode, opt-in arrays cap at 50 entries by default. Batch mode
# multiplies response size by (session_count), so the default drops to
# 10 per session unless the caller explicitly overrides.
DEFAULT_ARRAY_LIMIT_SINGLE = 50
DEFAULT_ARRAY_LIMIT_BATCH = 10


def _capped(items: list, limit: int) -> dict:
    """Return a {items, total, truncated} envelope capped at `limit`."""
    return {
        "items": items[:limit],
        "total": len(items),
        "truncated": len(items) > limit,
    }


def _get_single_session_summary(
    session_id: str,
    project_path: Optional[str] = None,
    include: Optional[list[str]] = None,
    array_limit: int = 50,
) -> dict:
    """Get summary for a single session.

    Default response is cheap: counts + duration + tools_used histogram.
    Opt in to potentially-large arrays via `include`. Each included
    array is capped at `array_limit` and reports {items, total, truncated}
    so agents know to paginate via query_session / get_user_prompts if
    they need the full enumeration.

    Args:
        session_id: Session UUID to summarize.
        project_path: Optional project path to locate session file.
        include: Sections to include. Defaults to lightweight ones.
            Valid: counts, duration, tools_used, user_prompts,
            files_modified, files_read, errors.
        array_limit: Per-section item cap for opt-in arrays (default 50).

    Returns:
        Dictionary with requested sections + file_state.
    """
    if include is None:
        include = DEFAULT_SUMMARY_INCLUDES
    invalid = set(include) - VALID_SUMMARY_INCLUDES
    if invalid:
        raise ValueError(
            f"Invalid include sections: {sorted(invalid)}. "
            f"Valid: {sorted(VALID_SUMMARY_INCLUDES)}"
        )

    session_file = get_session_file_path(session_id, project_path)
    if session_file is None:
        session_file = find_session_file(session_id)
    if session_file is None:
        raise ValueError(f"Session file not found for session_id: {session_id}")

    messages = parse_jsonl_file(session_file)

    file_state = FileState.from_path(session_file)

    if not messages:
        empty: dict[str, object] = {
            "session_id": session_id,
            "file_state": asdict(file_state),
        }
        if "duration" in include:
            empty["duration"] = {"start": None, "end": None, "seconds": 0}
        if "counts" in include:
            empty["message_counts"] = {
                "user": 0, "assistant": 0, "tool_use": 0,
                "tool_result": 0, "system": 0, "progress": 0, "other": 0,
            }
        if "tools_used" in include:
            empty["tools_used"] = {}
        for section in ("user_prompts", "files_modified", "files_read", "errors"):
            if section in include:
                empty[section] = _capped([], array_limit)
        return empty

    # Single pass through all messages
    user_prompts = []
    files_modified = set()
    files_read = set()
    tools_used = Counter()
    errors = []
    message_counts = Counter()

    modify_tools = {"Edit", "Write", "NotebookEdit"}
    read_tools = {"Read"}

    for idx, msg in enumerate(messages):
        # Count by type
        mtype = msg.type
        if mtype == MessageType.USER:
            message_counts["user"] += 1
            user_prompts.append({
                "index": idx,
                "preview": _generate_message_preview(msg, max_chars=200),
                "timestamp": msg.timestamp.isoformat(),
            })
        elif mtype == MessageType.ASSISTANT:
            message_counts["assistant"] += 1
        elif mtype == MessageType.TOOL_USE:
            message_counts["tool_use"] += 1
            if msg.tool_name:
                tools_used[msg.tool_name] += 1
            # Extract file paths from tool inputs
            content = get_message_content(msg.content)
            if isinstance(content, list):
                for item in content:
                    if isinstance(item, dict) and item.get('type') == 'tool_use':
                        tool_input = item.get('input', {})
                        if isinstance(tool_input, dict):
                            fpath = tool_input.get('file_path') or tool_input.get('notebook_path')
                            if fpath and msg.tool_name:
                                if msg.tool_name in modify_tools:
                                    files_modified.add(fpath)
                                elif msg.tool_name in read_tools:
                                    files_read.add(fpath)
        elif mtype == MessageType.TOOL_RESULT:
            message_counts["tool_result"] += 1
            # Check for errors
            content = get_message_content(msg.content)
            if isinstance(content, list):
                for item in content:
                    if isinstance(item, dict) and item.get('type') == 'tool_result':
                        if item.get('is_error', False):
                            error_content = item.get('content', '')
                            if isinstance(error_content, str):
                                preview = error_content[:200]
                            elif isinstance(error_content, list):
                                parts = []
                                for c in error_content:
                                    if isinstance(c, dict) and c.get('type') == 'text':
                                        parts.append(c.get('text', ''))
                                preview = ' '.join(parts)[:200]
                            else:
                                preview = str(error_content)[:200]
                            if len(errors) < 20:
                                errors.append({
                                    "index": idx,
                                    "tool": msg.tool_id,
                                    "preview": preview,
                                })
        elif mtype == MessageType.SYSTEM:
            message_counts["system"] += 1
        elif mtype == MessageType.PROGRESS:
            message_counts["progress"] += 1
        else:
            message_counts["other"] += 1

    # Duration: use only user/assistant/tool messages for accurate timestamps
    # (progress/file-history messages may have fallback timestamps)
    meaningful_types = {
        MessageType.USER, MessageType.ASSISTANT,
        MessageType.TOOL_USE, MessageType.TOOL_RESULT,
    }
    meaningful_msgs = [m for m in messages if m.type in meaningful_types]
    if meaningful_msgs:
        start_ts = meaningful_msgs[0].timestamp
        end_ts = meaningful_msgs[-1].timestamp
    else:
        start_ts = messages[0].timestamp
        end_ts = messages[-1].timestamp
    duration_seconds = (end_ts - start_ts).total_seconds()

    out: dict[str, object] = {
        "session_id": session_id,
        "file_state": asdict(file_state),
    }
    if "duration" in include:
        out["duration"] = {
            "start": start_ts.isoformat(),
            "end": end_ts.isoformat(),
            "seconds": round(duration_seconds, 2),
        }
    if "counts" in include:
        out["message_counts"] = {
            "user": message_counts["user"],
            "assistant": message_counts["assistant"],
            "tool_use": message_counts["tool_use"],
            "tool_result": message_counts["tool_result"],
            "system": message_counts["system"],
            "progress": message_counts["progress"],
            "other": message_counts["other"],
        }
    if "tools_used" in include:
        out["tools_used"] = dict(tools_used)
    if "user_prompts" in include:
        out["user_prompts"] = _capped(user_prompts, array_limit)
    if "files_modified" in include:
        out["files_modified"] = _capped(sorted(files_modified), array_limit)
    if "files_read" in include:
        out["files_read"] = _capped(sorted(files_read), array_limit)
    if "errors" in include:
        out["errors"] = _capped(errors, array_limit)
    return out


@mcp.tool()
def get_session_summary(
    session_id: str = "",
    project_path: Optional[str] = None,
    session_ids: Optional[list[str]] = None,
    include: Optional[list[str]] = None,
    array_limit: Optional[int] = None,
) -> dict:
    """Return a structured overview of a session.

    Default response is cheap: counts + duration + tools_used histogram +
    file_state. Opt in to potentially-large arrays via `include`. Each
    included array is capped at `array_limit` and reports
    {items, total, truncated} so agents know to paginate via the
    appropriate per-item tool (get_user_prompts, query_session, ...).

    Args:
        session_id: Session UUID (single mode).
        project_path: Optional project path.
        session_ids: List of UUIDs (max 20) for batch mode.
        include: Sections to include. Defaults to ["counts", "duration",
            "tools_used"]. Optional opt-ins: "user_prompts",
            "files_modified", "files_read", "errors".
        array_limit: Per-section cap for opt-in arrays. None = auto:
            50 in single mode, 10 in batch mode (batch response size
            multiplies by session count, so the default drops to protect
            agent context). Pass an explicit integer to override.

    Returns:
        Single mode: dict with requested sections + file_state.
        Batch mode: {results: {session_id: summary}, total: N}.
    """
    new_request_context()
    # Batch mode
    if session_ids is not None:
        if len(session_ids) > 20:
            raise ValueError(f"Maximum 20 session_ids allowed, got {len(session_ids)}")

        effective_limit = (
            DEFAULT_ARRAY_LIMIT_BATCH if array_limit is None else array_limit
        )
        results = {}
        for sid in session_ids:
            try:
                results[sid] = _get_single_session_summary(
                    sid,
                    project_path=project_path,
                    include=include,
                    array_limit=effective_limit,
                )
            except Exception as e:
                results[sid] = {"error": str(e)}

        return {
            "results": results,
            "total": len(session_ids),
        }

    if not session_id:
        raise ValueError("Either session_id or session_ids must be provided")

    effective_limit = (
        DEFAULT_ARRAY_LIMIT_SINGLE if array_limit is None else array_limit
    )
    return _get_single_session_summary(
        session_id,
        project_path=project_path,
        include=include,
        array_limit=effective_limit,
    )


@mcp.tool()
def get_user_prompts(
    session_id: str,
    project_path: Optional[str] = None,
    max_chars: int = 500,
    limit: int = 50,
    cursor: Optional[int] = None,
    mode: str = "snapshot",
    snapshot_at: Optional[int] = None,
    kinds: Optional[list[str]] = None,
) -> dict:
    """Return user messages (human requests) from a session, paginated.

    Pagination contract identical to query_session: opaque byte-offset
    cursor, snapshot/live modes, page_info envelope. ``max_chars`` is
    orthogonal -- it caps the rendered preview length per prompt.

    Each prompt carries `match_cursor` (its byte offset in the file) so
    agents can re-query around it via query_session, and `kind`:
    'human' (typed by the owner), 'slash_command', 'harness_notification'
    or 'queued' (another queued command). A message that arrived while a
    turn was running (a queued_command attachment) also carries
    `source: "mid-turn"`; prompts stay in file order.

    Args:
        session_id: Session UUID.
        project_path: Optional project path to locate session file.
        max_chars: Per-prompt text-preview cap (default 500).
        limit: Max prompts per page (default 50).
        cursor: Byte offset to resume scanning. None = start of file.
        mode: 'snapshot' (default) or 'live'.
        snapshot_at: Snapshot ceiling from a prior page_info; echo back.
        kinds: Return only prompts of these kinds (e.g. ["human"]).
            None (default) returns every prompt, labelled.

    Returns:
        Dict with session_id, prompts array, and page_info envelope.
    """
    new_request_context()
    if mode not in ("snapshot", "live"):
        raise ValueError(f"Invalid mode: {mode}. Must be 'snapshot' or 'live'")
    wanted = None
    if kinds is not None:
        wanted = set(kinds)
        unknown = sorted(wanted - set(PROMPT_KINDS))
        if unknown or not wanted:
            raise ValueError(
                f"Invalid kinds: {kinds}. Each must be one of {list(PROMPT_KINDS)}"
            )

    session_file = get_session_file_path(session_id, project_path)
    if session_file is None:
        session_file = find_session_file(session_id)
    if session_file is None:
        raise ValueError(f"Session file not found for session_id: {session_id}")

    def _is_prompt(data: dict) -> bool:
        kind = _prompt_kind(data)
        return kind is not None and (wanted is None or kind in wanted)

    page = read_page(
        session_file,
        cursor=cursor,
        limit=limit,
        mode=mode,  # type: ignore[arg-type]
        snapshot_at=snapshot_at,
        filter_fn=_is_prompt,
    )

    prompts = []
    truncated_count = 0
    for data, off in zip(page.messages, page.offsets):
        m = dict_to_parsed_message(data)
        if m.type == MessageType.ATTACHMENT:
            prompt = (get_attachment(data) or {}).get("prompt")
            full_text = prompt.strip() if isinstance(prompt, str) else ""
            full_chars = len(full_text)
            was_cut = full_chars > max_chars
            text = full_text[:max_chars] + "..." if was_cut else full_text
        else:
            text, was_cut, full_chars = _preview_meta(m, max_chars=max_chars)
        row = {
            "match_cursor": off,
            "kind": _prompt_kind(data),
            "timestamp": _ts(m),
            "ago": _ago(m),
            "text": text,
        }
        if m.type == MessageType.ATTACHMENT:
            row["source"] = "mid-turn"
        if was_cut:
            row["text_truncated"] = True
            row["full_chars"] = full_chars
            truncated_count += 1
        prompts.append(row)

    result = {
        "session_id": session_id,
        "prompts": prompts,
        "page_info": page.page_info.to_dict(),
    }
    if truncated_count:
        result["hint"] = (
            f"{truncated_count} prompt(s) truncated at max_chars={max_chars} "
            "(full_chars given per row); raise max_chars or re-query one via "
            "query_session cursor=<row match_cursor>, limit=1, format='text'."
        )
    return result
