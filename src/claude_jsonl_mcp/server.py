"""FastMCP server for Claude JSONL session files."""

import asyncio
import json
import os
import re
import socket
import sys
import time
from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

# Windows: Use WindowsSelectorEventLoopPolicy to prevent ProactorEventLoop
# issues. Must be set BEFORE importing fastmcp, which interacts with the
# event loop at import time and hangs with ProactorEventLoop on some versions.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import anyio
import uvicorn
from fastmcp import FastMCP
from loguru import logger
from starlette.requests import Request
from starlette.responses import JSONResponse

from .activity_tracker import SessionActivityTracker, SessionState
from .config import Settings
from .otel_receiver import GRPC_AVAILABLE, OtelReceiver
from .paths import get_claude_projects_dir
from .session_reader import MessageType, decode_project_path, get_message_content, parse_jsonl_file, encode_project_path
from .session_monitor import wait_for_activity


# Initialize settings singleton
settings = Settings()

# Module-level OtelReceiver reference for passing to activity tracker
_otel_receiver: Optional["OtelReceiver"] = None


@asynccontextmanager
async def lifespan(app):
    """FastMCP lifespan context manager for OTel receiver lifecycle.

    Starts the OtelReceiver on server startup if enabled, stops it on shutdown.
    """
    global _otel_receiver
    receiver = None

    # Startup: start OTel receiver if enabled
    if settings.otel.enabled:
        if not GRPC_AVAILABLE:
            logger.warning(
                "OTel receiver enabled in config but dependencies not installed. "
                "Install with: pip install -e '.[otel]'"
            )
        else:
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
                receiver = None
                _otel_receiver = None

    try:
        # Yield control with receiver reference
        yield {"otel_receiver": receiver}
    finally:
        # Shutdown: stop OTel receiver if running
        if receiver is not None:
            try:
                await receiver.stop()
                _otel_receiver = None
                logger.info("OTel receiver stopped")
            except Exception as e:
                logger.error(f"Error stopping OTel receiver: {e}", exc_info=True)
        # Always drain log queue at shutdown (even on cancellation)
        from .logging_setup import drain_logs
        drain_logs()


mcp = FastMCP("claude-jsonl-mcp", lifespan=lifespan)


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
def get_last_tool_call(session_file: str) -> dict:
    """Get the last tool call and its result from a session JSONL file.

    Args:
        session_file: Path to the session JSONL file

    Returns:
        Dictionary with tool call information:
        - tool_name: Name of the tool that was called
        - input_summary: Truncated summary of tool input parameters
        - has_result: Boolean indicating if tool_result was found
        - success: Boolean from is_error field in tool_result (inverted)
        - result_preview: Truncated preview of tool result content

    Examples:
        >>> get_last_tool_call("sessions/session-123.jsonl")
        {
            "tool_name": "Bash",
            "input_summary": '{"command": "ls -la"}',
            "has_result": True,
            "success": True,
            "result_preview": "total 48..."
        }
    """
    file_path = Path(session_file)
    messages = parse_jsonl_file(file_path)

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
            "result_preview": None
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
            "result_preview": None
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
        "result_preview": result_preview
    }


@mcp.tool()
def list_sessions(days: int = 7, project_filter: Optional[str] = None, max_sessions: int = 50) -> dict:
    """List Claude Code sessions from ~/.claude/projects/ directory.

    Scans all project directories for JSONL session files and returns
    lightweight metadata grouped by project. This is a fast directory
    listing - it only stats files, never reads their contents.

    Args:
        days: Lookback period in days (default: 7). Only include sessions
              modified within the last N days.
        project_filter: Optional substring to filter project paths (case-insensitive).
                       If provided, only returns sessions from projects whose
                       decoded path contains this substring.
        max_sessions: Maximum sessions to return per project (default: 50).
                     Most recent sessions are kept. Use 0 for unlimited.

    Returns:
        Dictionary with:
        - total_projects: Number of projects with matching sessions
        - total_sessions: Total number of matching sessions
        - projects: Dict keyed by decoded project path, each containing:
            - encoded_dir: The encoded directory name (for constructing file paths)
            - sessions: List of dicts with session_id, last_modified, size_kb

    Examples:
        >>> list_sessions()  # All sessions from last 7 days
        >>> list_sessions(days=30)  # Last 30 days
        >>> list_sessions(project_filter="my-project")  # Filter by project name
        >>> list_sessions(days=1, project_filter="work")  # Combined filters

    Note:
        Returns empty result if ~/.claude/projects/ doesn't exist.
        Sessions within each project are sorted by last_modified (newest first).
    """
    claude_dir = get_claude_projects_dir()

    # Return empty result if directory doesn't exist
    if not claude_dir.exists():
        return {"total_projects": 0, "total_sessions": 0, "projects": {}}

    # Calculate cutoff timestamp for date filtering
    cutoff_time = datetime.now(timezone.utc) - timedelta(days=days)

    projects = {}
    total_sessions = 0

    # Scan all project directories
    for project_dir in claude_dir.iterdir():
        if not project_dir.is_dir():
            continue

        # Decode project path from directory name
        encoded_path = project_dir.name
        decoded_path = decode_project_path(encoded_path)

        # Apply project filter (case-insensitive substring match)
        if project_filter is not None:
            if project_filter.lower() not in decoded_path.lower():
                continue

        project_sessions = []

        # Find all JSONL files in this project directory (skip dotfiles like .heartbeat.jsonl)
        for session_file in project_dir.glob("*.jsonl"):
            if session_file.name.startswith('.'):
                continue
            # Get file stats (mtime + size only, no content reading)
            try:
                stat = session_file.stat()
                last_modified = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
                size_kb = round(stat.st_size / 1024, 1)
            except OSError:
                continue

            # Apply date filter
            if last_modified < cutoff_time:
                continue

            project_sessions.append({
                "session_id": session_file.stem,
                "last_modified": last_modified.isoformat(),
                "size_kb": size_kb,
            })

        if project_sessions:
            # Sort by last_modified (newest first)
            project_sessions.sort(key=lambda s: s["last_modified"], reverse=True)
            # Apply per-project limit
            if max_sessions > 0 and len(project_sessions) > max_sessions:
                project_sessions = project_sessions[:max_sessions]
            projects[decoded_path] = {
                "encoded_dir": encoded_path,
                "sessions": project_sessions,
            }
            total_sessions += len(project_sessions)

    return {
        "total_projects": len(projects),
        "total_sessions": total_sessions,
        "projects": projects,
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


@mcp.tool()
def query_session(
    project_path: str,
    session_id: str,
    message_types: Optional[list[str]] = None,
    last_n: int = 10,
    since_timestamp: Optional[str] = None,
    format: str = "summary"
) -> dict:
    """Query messages from a Claude Code session JSONL file.

    Args:
        project_path: Absolute path to the project directory
        session_id: Session identifier (e.g., '20250131_103045')
        message_types: List of message types to filter (user, assistant, tool_use,
                      tool_result, queue-operation, system, file-history-snapshot).
                      If None/empty, returns all types.
        last_n: Maximum number of messages to return (default 10)
        since_timestamp: ISO8601 timestamp to filter messages after this time
        format: Output format - 'summary' (default, token-efficient),
               'compact' (essential fields), or 'full' (complete data)

    Returns:
        Dictionary with query results based on format parameter

    Raises:
        ValueError: If project_path or session_id is invalid
        FileNotFoundError: If session file doesn't exist
    """
    # Validate inputs
    if not project_path:
        raise ValueError("project_path cannot be empty")
    if not session_id:
        raise ValueError("session_id cannot be empty")

    # Find JSONL file using standard Claude session path pattern
    encoded_path = encode_project_path(project_path)
    home_dir = Path.home()
    session_file = home_dir / ".claude" / "projects" / encoded_path / f"{session_id}.jsonl"

    if not session_file.exists():
        raise FileNotFoundError(f"Session file not found: {session_file}")

    # Parse JSONL file
    messages = parse_jsonl_file(session_file)

    # Filter by message types if specified
    if message_types:
        type_values = set(message_types)
        messages = [m for m in messages if m.type.value in type_values]

    # Filter by timestamp if specified
    if since_timestamp:
        try:
            cutoff = datetime.fromisoformat(since_timestamp.replace('Z', '+00:00'))
            messages = [m for m in messages if m.timestamp >= cutoff]
        except (ValueError, AttributeError) as e:
            raise ValueError(f"Invalid since_timestamp format: {e}")

    # Apply last_n limit
    if len(messages) > last_n:
        messages = messages[-last_n:]

    # Format output based on format parameter
    if format == "summary":
        return {
            "total_messages": len(messages),
            "messages": [
                {
                    "type": msg.type.value,
                    "tool": msg.tool_name if msg.tool_name else None,
                    "ago": format_relative_time(msg.timestamp),
                    "preview": _generate_message_preview(msg),
                    "success": (
                        _get_tool_result_success(msg)
                        if msg.type == MessageType.TOOL_RESULT
                        else None
                    )
                }
                for msg in messages
            ]
        }
    elif format == "compact":
        return {
            "total_messages": len(messages),
            "messages": [
                {
                    "type": msg.type.value,
                    "timestamp": msg.timestamp.isoformat(),
                    "session_id": msg.session_id,
                    "tool_name": msg.tool_name,
                    "tool_id": msg.tool_id
                }
                for msg in messages
            ]
        }
    elif format == "full":
        return {
            "total_messages": len(messages),
            "messages": [
                {
                    "type": msg.type.value,
                    "timestamp": msg.timestamp.isoformat(),
                    "session_id": msg.session_id,
                    "tool_name": msg.tool_name,
                    "tool_id": msg.tool_id,
                    "content": msg.content
                }
                for msg in messages
            ]
        }
    else:
        raise ValueError(f"Invalid format: {format}. Must be 'summary', 'compact', or 'full'")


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

    level_checks = [
        (1, "JSONL file exists", lambda f: check_level_1(f)),
        (2, "queue-operation present", lambda f: check_level_2(f)),
        (3, "sessionId matches", lambda f: check_level_3(f, session_id)),
        (4, "user message delivered", lambda f: check_level_4(f)),
        (5, "assistant message present", lambda f: check_level_5(f))
    ]

    while True:
        elapsed = time.time() - start_time
        if elapsed >= timeout_seconds:
            break

        session_file = get_session_file_path(session_id, project_path)

        current_checks = []
        current_level_passed = 0

        for check_level, description, check_func in level_checks[:level]:
            try:
                if session_file is None:
                    passed = False
                else:
                    passed = check_func(session_file)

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
    session_path: str,
    timeout_seconds: Optional[float] = None,
    min_messages: int = 1,
    poll_interval: Optional[float] = None
) -> dict:
    """Wait for activity in a Claude Code session file.

    Blocks until new messages appear in the session JSONL file or timeout is reached.
    Useful for orchestration scenarios where you need to wait for a subagent to respond.

    Args:
        session_path: Path to the JSONL session file
        timeout_seconds: Maximum time to wait in seconds (default: from settings.server.default_timeout_seconds)
        min_messages: Minimum number of new messages to wait for (default: 1)
        poll_interval: Seconds between polls (default: from settings.server.poll_interval)

    Returns:
        Dictionary with:
        - waited_seconds: Time spent waiting
        - status: 'active' if new messages detected, 'timeout' if timeout reached
        - new_messages: Number of new messages detected
        - last_tool: Name of last tool used (or None)

    Example:
        >>> await wait_for_activity_tool("~/.claude/projects/abc/session.jsonl")
        {
            "waited_seconds": 2.3,
            "status": "active",
            "new_messages": 5,
            "last_tool": "Bash"
        }

    Raises:
        FileNotFoundError: If session file doesn't exist
    """
    # Use settings defaults if not provided
    if timeout_seconds is None:
        timeout_seconds = settings.server.default_timeout_seconds
    if poll_interval is None:
        poll_interval = settings.server.poll_interval

    return await wait_for_activity(
        session_path=session_path,
        timeout_seconds=timeout_seconds,
        min_messages=min_messages,
        poll_interval=poll_interval
    )


@mcp.tool()
def search_session(
    session_id: str,
    query: str,
    message_types: Optional[list[str]] = None,
    context_messages: int = 0,
    max_results: int = 20,
    format: str = "summary",
    regex: bool = False,
    project_path: Optional[str] = None,
) -> dict:
    """Search message content within a session by substring or regex.

    Returns matching messages with optional surrounding context.

    Args:
        session_id: Session UUID to search
        query: Search string (case-insensitive substring by default)
        message_types: Filter to specific message types before searching
        context_messages: Number of messages before/after each match to include
        max_results: Cap on returned matches (default: 20)
        format: Output format: "summary", "compact", "full" (default: "summary")
        regex: If True, treat query as a Python re pattern (default: False)
        project_path: Optional project path to locate session file

    Returns:
        Dictionary with total_matches, total_session_messages, query, and messages list

    Raises:
        ValueError: If session_id not found or regex is invalid
    """
    session_file = get_session_file_path(session_id, project_path)
    if session_file is None:
        session_file = find_session_file(session_id)
    if session_file is None:
        raise ValueError(f"Session file not found for session_id: {session_id}")

    messages = parse_jsonl_file(session_file)

    # Filter by message types if specified
    if message_types:
        type_values = set(message_types)
        filtered = [(i, m) for i, m in enumerate(messages) if m.type.value in type_values]
    else:
        filtered = list(enumerate(messages))

    # Compile regex or prepare lowercase query
    pattern = None
    query_lower = query.lower()
    if regex:
        try:
            pattern = re.compile(query, re.IGNORECASE)
        except re.error as e:
            raise ValueError(f"Invalid regex pattern: {e}")

    # Find matches
    match_indices = []
    for orig_idx, msg in filtered:
        text = _extract_searchable_text(msg)
        if pattern is not None:
            if pattern.search(text):
                match_indices.append(orig_idx)
        else:
            if query_lower in text.lower():
                match_indices.append(orig_idx)

        if len(match_indices) >= max_results:
            break

    # Build result set with context
    if context_messages > 0:
        include_indices = set()
        for idx in match_indices:
            start = max(0, idx - context_messages)
            end = min(len(messages), idx + context_messages + 1)
            for i in range(start, end):
                include_indices.add(i)
        # Sort and build output
        sorted_indices = sorted(include_indices)
    else:
        sorted_indices = match_indices

    match_set = set(match_indices)

    # Format output
    result_messages = []
    for idx in sorted_indices:
        msg = messages[idx]
        if format == "summary":
            entry = {
                "index": idx,
                "is_match": idx in match_set,
                "type": msg.type.value,
                "tool": msg.tool_name if msg.tool_name else None,
                "ago": format_relative_time(msg.timestamp),
                "preview": _generate_message_preview(msg),
            }
        elif format == "compact":
            entry = {
                "index": idx,
                "is_match": idx in match_set,
                "type": msg.type.value,
                "timestamp": msg.timestamp.isoformat(),
                "session_id": msg.session_id,
                "tool_name": msg.tool_name,
                "tool_id": msg.tool_id,
            }
        elif format == "full":
            entry = {
                "index": idx,
                "is_match": idx in match_set,
                "type": msg.type.value,
                "timestamp": msg.timestamp.isoformat(),
                "session_id": msg.session_id,
                "tool_name": msg.tool_name,
                "tool_id": msg.tool_id,
                "content": msg.content,
            }
        else:
            raise ValueError(f"Invalid format: {format}. Must be 'summary', 'compact', or 'full'")
        result_messages.append(entry)

    return {
        "total_matches": len(match_indices),
        "total_session_messages": len(messages),
        "query": query,
        "messages": result_messages,
    }


def _get_single_session_summary(session_id: str, project_path: Optional[str] = None) -> dict:
    """Get summary for a single session. Used by get_session_summary for both
    single and batch modes.

    Args:
        session_id: Session UUID to summarize
        project_path: Optional project path to locate session file

    Returns:
        Dictionary with session summary

    Raises:
        ValueError: If session_id not found
    """
    session_file = get_session_file_path(session_id, project_path)
    if session_file is None:
        session_file = find_session_file(session_id)
    if session_file is None:
        raise ValueError(f"Session file not found for session_id: {session_id}")

    messages = parse_jsonl_file(session_file)

    if not messages:
        return {
            "session_id": session_id,
            "duration": {"start": None, "end": None, "seconds": 0},
            "message_counts": {
                "user": 0, "assistant": 0, "tool_use": 0,
                "tool_result": 0, "system": 0, "progress": 0, "other": 0,
            },
            "user_prompts": [],
            "tools_used": {},
            "files_modified": [],
            "files_read": [],
            "errors": [],
        }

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

    return {
        "session_id": session_id,
        "duration": {
            "start": start_ts.isoformat(),
            "end": end_ts.isoformat(),
            "seconds": round(duration_seconds, 2),
        },
        "message_counts": {
            "user": message_counts["user"],
            "assistant": message_counts["assistant"],
            "tool_use": message_counts["tool_use"],
            "tool_result": message_counts["tool_result"],
            "system": message_counts["system"],
            "progress": message_counts["progress"],
            "other": message_counts["other"],
        },
        "user_prompts": user_prompts,
        "tools_used": dict(tools_used),
        "files_modified": sorted(files_modified),
        "files_read": sorted(files_read),
        "errors": errors,
    }


@mcp.tool()
def get_session_summary(
    session_id: str = "",
    project_path: Optional[str] = None,
    session_ids: Optional[list[str]] = None,
) -> dict:
    """Return a structured overview of an entire session in one call.

    Provides aggregated metadata including message counts, tools used,
    files read/modified, errors, and user prompts.

    Args:
        session_id: Session UUID to summarize
        project_path: Optional project path to locate session file
        session_ids: Optional list of session UUIDs for batch querying (max 20).
                    When provided, returns summaries for all sessions in one call.

    Returns:
        Single mode (session_id provided):
            Dictionary with duration, message_counts, user_prompts, tools_used,
            files_modified, files_read, and errors

        Batch mode (session_ids provided):
            Dictionary with:
            - results: Dict keyed by session_id with per-session summary dicts
            - total: Number of sessions queried

    Raises:
        ValueError: If session_id not found
    """
    # Batch mode
    if session_ids is not None:
        if len(session_ids) > 20:
            raise ValueError(f"Maximum 20 session_ids allowed, got {len(session_ids)}")

        results = {}
        for sid in session_ids:
            try:
                results[sid] = _get_single_session_summary(sid, project_path=project_path)
            except Exception as e:
                results[sid] = {"error": str(e)}

        return {
            "results": results,
            "total": len(session_ids),
        }

    # Single mode
    if not session_id:
        raise ValueError("Either session_id or session_ids must be provided")

    return _get_single_session_summary(session_id, project_path=project_path)


@mcp.tool()
def get_user_prompts(
    session_id: str,
    project_path: Optional[str] = None,
    max_chars: int = 500,
) -> dict:
    """Return just the user messages (the human's requests) in order.

    This tells the narrative arc of a session - what the user asked for,
    step by step.

    Args:
        session_id: Session UUID to query
        project_path: Optional project path to locate session file
        max_chars: Maximum characters per prompt text (default: 500)

    Returns:
        Dictionary with session_id, total_prompts, and prompts list

    Raises:
        ValueError: If session_id not found
    """
    session_file = get_session_file_path(session_id, project_path)
    if session_file is None:
        session_file = find_session_file(session_id)
    if session_file is None:
        raise ValueError(f"Session file not found for session_id: {session_id}")

    messages = parse_jsonl_file(session_file)

    prompts = []
    for idx, msg in enumerate(messages):
        if msg.type == MessageType.USER:
            prompts.append({
                "index": idx,
                "timestamp": msg.timestamp.isoformat(),
                "ago": format_relative_time(msg.timestamp),
                "text": _generate_message_preview(msg, max_chars=max_chars),
            })

    return {
        "session_id": session_id,
        "total_prompts": len(prompts),
        "prompts": prompts,
    }


def _write_port_status(port: int, logs_dir) -> None:
    """Write the actual bound port to a status file for client discovery.

    When a dynamic port fallback occurs, clients need to know which port
    the server actually bound to. This writes a simple JSON status file
    alongside the logs.
    """
    import json as _json
    from pathlib import Path

    status_file = Path(logs_dir) / "server_status.json"
    try:
        status_file.write_text(
            _json.dumps({"port": port, "status": "starting"}, indent=2),
            encoding="utf-8",
        )
    except OSError:
        pass  # Non-critical; log already records the port


# Module-level server start time, set at the beginning of main().
_server_start_time: float = 0.0


async def _health_handler(request: Request) -> JSONResponse:
    """Handle GET /health requests, returning server health status."""
    from . import __version__
    from .paths import get_data_dir

    health_data = {
        "status": "ok",
        "version": __version__,
        "uptime_seconds": round(time.time() - _server_start_time, 2),
        "circuit_breaker": None,
    }

    # Read circuit breaker state if available
    cb_path = get_data_dir() / "circuit_breaker_state.json"
    if cb_path.exists():
        try:
            cb_data = json.loads(cb_path.read_text(encoding="utf-8"))
            health_data["circuit_breaker"] = cb_data
            health_data["status"] = "degraded"
        except (json.JSONDecodeError, OSError):
            pass

    return JSONResponse(health_data)


def _main_inner() -> None:
    """Server startup logic (called by server_entry.py's crash wrapper).

    Separated from main() so server_entry.py can wrap just this call
    without a duplicate entry point. All startup, logging configuration,
    port pre-flight, and uvicorn launch live here.
    """
    global _server_start_time
    _server_start_time = time.time()

    from .config import Settings
    from .paths import ensure_logs_dir

    # Load settings
    settings = Settings()
    host = settings.daemon.host
    port = settings.daemon.port
    transport = settings.daemon.transport

    # Configure file-based logging so output is captured even when
    # stderr is not visible (e.g., running as a Windows service worker).
    logs_dir = ensure_logs_dir()
    from .logging_setup import setup_logging
    setup_logging(
        package_name="claude_jsonl_mcp",
        log_dir=logs_dir,
        log_file=logs_dir / "mcp_server.log",
        service_mode=True,
    )
    logger.info(f"Server file logging configured: {logs_dir / 'mcp_server.log'}")
    logger.info(f"Server starting (PID: {os.getpid()})")

    # Security warning: non-localhost binding is accessible from the network.
    if host not in ("127.0.0.1", "localhost", "::1"):
        logger.warning(
            f"Security warning: server configured to bind to {host}, "
            "which is accessible from the network. "
            "Consider using 127.0.0.1 for local-only access."
        )

    # Pre-flight port check: uvicorn catches OSError internally and does a
    # graceful shutdown, so the error never propagates to our code. We must
    # detect port conflicts before binding.
    _sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        _sock.bind((host, port))
    except OSError as e:
        _sock.close()
        logger.warning(f"Port {port} already in use on {host}: {e}")

        # Dynamic port fallback: scan for next available port
        original_port = port
        for candidate in range(port + 1, port + 101):
            _probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                _probe.bind((host, candidate))
                _probe.close()
                port = candidate
                logger.info(
                    f"Configured port {original_port} unavailable, "
                    f"using fallback port {port}"
                )
                break
            except OSError:
                _probe.close()
                continue
        else:
            logger.error(
                f"No available port in range {original_port + 1}-{original_port + 100}"
            )
            sys.exit(48)  # Conventional EADDRINUSE exit code
    else:
        # Port is free - release it so the server can bind it
        _sock.close()

    # Write actual port to status file for client discovery
    _write_port_status(port, logs_dir)

    logger.info(f"Starting MCP server on {host}:{port} ({transport} transport)")

    # Build the Starlette app and attach /health before starting uvicorn.
    app = mcp.http_app(transport=transport)
    app.add_route("/health", _health_handler)

    async def _serve() -> None:
        config = uvicorn.Config(
            app,
            host=host,
            port=port,
            log_level="info",
            lifespan="on",
            timeout_graceful_shutdown=0,
        )
        server = uvicorn.Server(config)
        async with mcp._lifespan_manager():
            await server.serve()

    anyio.run(_serve)


def main() -> None:
    """Run the MCP server using configured transport.

    This function is the entry point for the claude-jsonl-mcp server.
    It starts the FastMCP server with the configured transport type
    (default: SSE - Server-Sent Events), which allows the daemon to
    manage the server lifecycle.

    For service/daemon context, prefer ``server_entry.main()`` which adds
    crash protection around import errors that would otherwise be silent.

    The server exposes 9 MCP tools:
    - query_session: Query messages from session files
    - get_session_status: Get quick status overview (batch: session_ids param)
    - wait_for_activity_tool: Wait for new session activity
    - get_last_tool_call: Get last tool call and result
    - validate_dispatch: Validate subagent dispatch (batch: session_ids param)
    - list_sessions: List recent sessions
    - search_session: Search message content by substring or regex
    - get_session_summary: Get structured session overview (batch: session_ids param)
    - get_user_prompts: Get user messages in order

    Batch support: get_session_status, validate_dispatch, and get_session_summary
    accept an optional session_ids parameter (list[str], max 20) to query multiple
    sessions in a single MCP call, reducing N round-trips to 1.

    Configuration:
        Host, port and transport are loaded from config.json:
        - daemon.host: Host to bind to (default: 127.0.0.1)
        - daemon.port: Port to bind to (default: 8422)
        - daemon.transport: Transport type (default: sse)

    Usage:
        $ claude-jsonl-mcp
        $ python -m claude_jsonl_mcp
    """
    _main_inner()


if __name__ == "__main__":
    main()
