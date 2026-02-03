"""FastMCP server for Claude JSONL session files."""

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastmcp import FastMCP
from loguru import logger

from .config import Settings
from .session_reader import MessageType, decode_project_path, parse_jsonl_file, encode_project_path
from .session_monitor import wait_for_activity


# Initialize settings singleton
settings = Settings()


mcp = FastMCP("claude-jsonl-mcp")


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
    claude_dir = Path(os.path.expanduser("~/.claude/projects"))

    if not claude_dir.exists():
        return None

    # Scan all project directories for matching session file
    for project_dir in claude_dir.iterdir():
        if project_dir.is_dir():
            session_file = project_dir / f"{session_id}.jsonl"
            if session_file.exists():
                return session_file

    return None


@mcp.tool()
def get_session_status(session_id: str) -> dict:
    """Get quick status overview of a Claude Code session.

    Parses the session JSONL file and returns key metadata including
    activity status, message count, and last tool used.

    Args:
        session_id: The session UUID to query

    Returns:
        Dictionary containing:
        - session_id: The session UUID
        - status: "active" (< 30s ago), "idle" (> 30s), or "unknown"
        - message_count: Total messages in session
        - last_activity: Relative time string (e.g., "2s ago")
        - last_tool: Name of last tool used, or None
        - file_path: Path to the JSONL file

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
        return {
            "session_id": session_id,
            "status": "unknown",
            "message_count": 0,
            "last_activity": "never",
            "last_tool": None,
            "file_path": str(file_path)
        }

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

    # Determine status based on activity recency
    now = datetime.now(timezone.utc)
    time_since_activity = (now - last_activity_time).total_seconds()

    if time_since_activity < 30:
        status = "active"
    else:
        status = "idle"

    return {
        "session_id": session_id,
        "status": status,
        "message_count": message_count,
        "last_activity": last_activity,
        "last_tool": last_tool,
        "file_path": str(file_path)
    }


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
    content = last_tool_use.content.get('content', [])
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

    content = matching_result.content.get('content', [])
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
def list_sessions(days: int = 7, project_filter: Optional[str] = None) -> list[dict]:
    """List Claude Code sessions from ~/.claude/projects/ directory.

    Scans all project directories for JSONL session files and returns
    metadata for each session. Supports filtering by modification date
    and project path.

    Args:
        days: Lookback period in days (default: 7). Only include sessions
              modified within the last N days.
        project_filter: Optional substring to filter project paths (case-insensitive).
                       If provided, only returns sessions from projects whose
                       decoded path contains this substring.

    Returns:
        List of session metadata dictionaries, each containing:
        - session_id: The session UUID (extracted from filename)
        - project_path: Decoded human-readable project path
        - file_path: Full absolute path to the JSONL file
        - last_modified: ISO timestamp of file's last modification
        - message_count: Number of messages in the session (0 if file is empty)

    Examples:
        >>> list_sessions()  # All sessions from last 7 days
        >>> list_sessions(days=30)  # Last 30 days
        >>> list_sessions(project_filter="my-project")  # Filter by project name
        >>> list_sessions(days=1, project_filter="work")  # Combined filters

    Note:
        Returns empty list if ~/.claude/projects/ doesn't exist.
        Sessions are sorted by last_modified (newest first).
    """
    claude_dir = Path(os.path.expanduser("~/.claude/projects"))

    # Return empty list if directory doesn't exist
    if not claude_dir.exists():
        return []

    # Calculate cutoff timestamp for date filtering
    cutoff_time = datetime.now(timezone.utc) - timedelta(days=days)

    sessions = []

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

        # Find all JSONL files in this project directory
        for session_file in project_dir.glob("*.jsonl"):
            # Get file modification time
            try:
                mtime = session_file.stat().st_mtime
                last_modified = datetime.fromtimestamp(mtime, tz=timezone.utc)
            except OSError:
                # Skip files we can't stat
                continue

            # Apply date filter
            if last_modified < cutoff_time:
                continue

            # Extract session_id from filename (remove .jsonl extension)
            session_id = session_file.stem

            # Count messages (optional optimization: can be slow for large files)
            message_count = 0
            try:
                with open(session_file, 'r', encoding='utf-8') as f:
                    for line in f:
                        if line.strip():
                            message_count += 1
            except (OSError, UnicodeDecodeError):
                # If we can't read the file, just report 0 messages
                message_count = 0

            sessions.append({
                "session_id": session_id,
                "project_path": decoded_path,
                "file_path": str(session_file.absolute()),
                "last_modified": last_modified.isoformat(),
                "message_count": message_count
            })

    # Sort by last_modified (newest first)
    sessions.sort(key=lambda s: s["last_modified"], reverse=True)

    return sessions


def _generate_message_preview(message, max_chars=100):
    """Generate truncated preview of message content.

    Args:
        message: The parsed message to preview
        max_chars: Maximum characters in preview (default 100)

    Returns:
        Truncated text preview with '...' if truncated
    """
    content = message.content.get('content', [])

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
                        msg.content.get('content', [{}])[0].get('is_error', True) == False
                        if msg.type == MessageType.TOOL_RESULT and msg.content.get('content')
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


@mcp.tool()
def validate_dispatch(
    session_id: str,
    level: int = 5,
    timeout_seconds: Optional[float] = None,
    poll_interval: Optional[float] = None,
    project_path: Optional[str] = None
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

    Returns:
        Dictionary with validation results:
        - valid: True if target level achieved, False otherwise
        - level_passed: Highest level successfully validated (0-5)
        - waited_seconds: Actual time waited
        - checks: List of check results for each level attempted

    Examples:
        >>> validate_dispatch("abc-123", level=3, timeout_seconds=10)
        {
            "valid": True,
            "level_passed": 3,
            "waited_seconds": 2.5,
            "checks": [
                {"level": 1, "passed": True, "description": "JSONL file exists"},
                {"level": 2, "passed": True, "description": "queue-operation present"},
                {"level": 3, "passed": True, "description": "sessionId matches"}
            ]
        }

    Raises:
        ValueError: If level is not in range 1-5
    """
    # Use settings defaults if not provided
    if timeout_seconds is None:
        timeout_seconds = settings.server.default_timeout_seconds
    if poll_interval is None:
        poll_interval = settings.server.poll_interval

    # Validate level parameter
    if level < 1 or level > 5:
        raise ValueError(f"level must be between 1 and 5, got {level}")

    # Track timing
    start_time = time.time()
    level_passed = 0
    checks = []

    # Define check functions for each level
    level_checks = [
        (1, "JSONL file exists", lambda f: check_level_1(f)),
        (2, "queue-operation present", lambda f: check_level_2(f)),
        (3, "sessionId matches", lambda f: check_level_3(f, session_id)),
        (4, "user message delivered", lambda f: check_level_4(f)),
        (5, "assistant message present", lambda f: check_level_5(f))
    ]

    # Poll until timeout or target level achieved
    while True:
        elapsed = time.time() - start_time

        # Check if timeout exceeded
        if elapsed >= timeout_seconds:
            break

        # Locate session file
        session_file = get_session_file_path(session_id, project_path)

        # Run checks progressively
        current_checks = []
        current_level_passed = 0

        for check_level, description, check_func in level_checks[:level]:
            try:
                if session_file is None:
                    # File not found, only level 1 and beyond fail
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
                    # Stop checking at first failure
                    break
            except Exception as e:
                current_checks.append({
                    "level": check_level,
                    "passed": False,
                    "description": f"{description} (error: {str(e)})"
                })
                break

        # Update level_passed and checks
        level_passed = current_level_passed
        checks = current_checks

        # If target level achieved, return early
        if level_passed >= level:
            break

        # Sleep before next poll (unless we've already timed out)
        if elapsed + poll_interval < timeout_seconds:
            time.sleep(poll_interval)
        else:
            # Don't sleep if we'd exceed timeout
            break

    # Calculate final wait time
    waited_seconds = time.time() - start_time

    return {
        "valid": level_passed >= level,
        "level_passed": level_passed,
        "waited_seconds": round(waited_seconds, 2),
        "checks": checks
    }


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


def main():
    """Run the MCP server using SSE transport.

    This function is the entry point for the claude-jsonl-mcp server.
    It starts the FastMCP server with SSE (Server-Sent Events) transport,
    which allows the daemon to manage the server lifecycle.

    The server exposes 6 MCP tools:
    - query_session: Query messages from session files
    - get_session_status: Get quick status overview
    - wait_for_activity_tool: Wait for new session activity
    - get_last_tool_call: Get last tool call and result
    - validate_dispatch: Validate subagent dispatch
    - list_sessions: List recent sessions

    Configuration:
        Host and port are loaded from config.json:
        - daemon.host: Host to bind to (default: 127.0.0.1)
        - daemon.port: Port to bind to (default: 8422)

    Usage:
        $ claude-jsonl-mcp
        $ python -m claude_jsonl_mcp
    """
    from .config import Settings

    # Load settings
    settings = Settings()
    host = settings.daemon.host
    port = settings.daemon.port

    logger.info(f"Starting MCP server on {host}:{port} (SSE transport)")
    mcp.run(
        transport="sse",
        host=host,
        port=port
    )


if __name__ == "__main__":
    main()
