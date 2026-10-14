"""JSONL parsing utilities for Claude Code session files.

This module provides functionality to:
- Parse JSONL session files line by line
- Extract messages, tool calls, and results
- Handle malformed JSON entries gracefully
- Encode project paths to match Claude Code's format
"""

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Optional

from loguru import logger


class MessageType(Enum):
    """Enumeration of message types in Claude Code session files."""

    USER = "user"
    ASSISTANT = "assistant"
    TOOL_USE = "tool_use"
    TOOL_RESULT = "tool_result"
    QUEUE_OPERATION = "queue-operation"
    SYSTEM = "system"
    FILE_HISTORY = "file-history-snapshot"
    PROGRESS = "progress"
    ATTACHMENT = "attachment"
    UNKNOWN = "unknown"


@dataclass
class ParsedMessage:
    """Represents a parsed message from a JSONL session file."""

    type: MessageType
    timestamp: datetime
    session_id: str
    content: dict
    tool_name: Optional[str] = None
    tool_id: Optional[str] = None
    # True when the record carried no parseable timestamp and `timestamp`
    # is a now() fallback (kept for stable sorting). Renderers MUST NOT
    # present the fallback as a real time -- a months-old record would
    # display as "0s ago".
    timestamp_missing: bool = False


def encode_project_path(path: str | Path) -> str:
    """Encode a project path to match Claude Code's format.

    Claude Code encodes project paths by replacing special characters:
    - ':' -> '-'
    - '\\' -> '-'
    - '/' -> '-'

    Args:
        path: The project path to encode (string or Path object)

    Returns:
        The encoded path string

    Examples:
        >>> encode_project_path('C:\\Users\\Admin\\project')
        'C--Users-Admin-project'
        >>> encode_project_path('/home/user/project')
        '-home-user-project'
    """
    path_str = str(path)
    encoded = path_str.replace(':', '-').replace('\\', '-').replace('/', '-')
    return encoded


def decode_project_path(encoded_path: str) -> str:
    """Decode an encoded project path back to a readable path.

    Since encoding is lossy (colons, slashes, and hyphens all become '-'),
    this function uses filesystem validation to reconstruct the original
    path accurately. It walks the encoded segments greedily, checking
    which combinations correspond to real directories on disk.

    Falls back to naive replacement when filesystem validation isn't
    possible (e.g., path no longer exists or is on a different machine).

    Args:
        encoded_path: The encoded path string

    Returns:
        A reconstructed path string

    Examples:
        >>> decode_project_path('C--Users-Admin-Documents-GitHub-claude-jsonl-mcp')
        'C:/Users/Admin/Documents/GitHub/claude-jsonl-mcp'
        >>> decode_project_path('-home-user-my-project')
        '/home/user/my-project'
    """
    if not encoded_path:
        return ''

    # Split into dash-separated tokens
    tokens = encoded_path.split('-')

    # Determine path prefix and starting token index
    # Windows: first token is drive letter, second is empty (from '--')
    # Unix: first token is empty (from leading '-')
    prefix = ''
    start_idx = 0

    if (len(tokens) >= 3
            and len(tokens[0]) == 1
            and tokens[0].isalpha()
            and tokens[1] == ''):
        # Windows path: 'C--Users-...' -> tokens = ['C', '', 'Users', ...]
        prefix = f"{tokens[0]}:/"
        start_idx = 2
    elif tokens[0] == '' and len(tokens) > 1:
        # Unix absolute path: '-home-...' -> tokens = ['', 'home', ...]
        prefix = '/'
        start_idx = 1

    # Filter out empty tokens from consecutive dashes ('--' mid-path
    # represents ':' in original, but after drive letter is already handled,
    # remaining empty tokens are artifacts we can skip)
    remaining_tokens = [t for t in tokens[start_idx:] if t]
    if not remaining_tokens:
        return prefix.rstrip('/')

    # Greedy filesystem-validated reconstruction
    resolved = _resolve_tokens_via_fs(prefix, remaining_tokens)
    if resolved is not None:
        return resolved

    # Fallback: naive join (all dashes become path separators)
    return prefix + '/'.join(remaining_tokens)


def _resolve_tokens_via_fs(prefix: str, tokens: list[str]) -> Optional[str]:
    """Resolve dash-separated tokens into a real path using filesystem checks.

    Uses a greedy algorithm: at each step, try appending the next token
    to the current segment with a hyphen. If the resulting path exists,
    keep accumulating. Otherwise, commit the current segment as a path
    component and start a new one.

    Args:
        prefix: The path prefix (e.g., 'C:/' or '/')
        tokens: List of dash-separated tokens to resolve

    Returns:
        The resolved path string, or None if the base prefix doesn't exist
    """
    base = Path(prefix) if prefix else Path('.')
    if not base.exists():
        return None

    segments = []  # Resolved path segments
    current = tokens[0]  # Current segment being built

    for token in tokens[1:]:
        # Try extending current segment with a hyphen
        candidate_extended = current + '-' + token
        # Try starting a new segment
        candidate_new_seg = current

        # Build full paths for both candidates
        path_if_extended = base / '/'.join(segments + [candidate_extended])
        path_if_new_seg = base / '/'.join(segments + [candidate_new_seg, token])

        if path_if_extended.exists():
            # Hyphenated name exists on disk - keep accumulating
            current = candidate_extended
        elif path_if_new_seg.exists():
            # Splitting here leads to a valid path - commit segment
            segments.append(current)
            current = token
        else:
            # Neither exists yet. Check if we're mid-path (more tokens ahead)
            # by testing just the segments-so-far + current as a directory.
            path_current = base / '/'.join(segments + [candidate_new_seg])
            if path_current.exists():
                # The current segment is a real directory, so start new segment
                segments.append(current)
                current = token
            else:
                # Current segment doesn't exist as dir either - keep hyphenating
                # (it may be a deep path component we haven't reached yet)
                current = candidate_extended

    segments.append(current)
    result = prefix + '/'.join(segments)

    # Validate the final result exists
    if Path(result).exists():
        return result

    # If full path doesn't exist, still return it if at least the parent does
    parent = Path(result).parent
    if parent.exists():
        return result

    return None


def get_message_content(data: dict):
    """Extract the content field from a JSONL message.

    Claude Code JSONL stores content at data["message"]["content"],
    not at data["content"]. This helper handles both locations and
    returns a list of content blocks (or a string for plain user messages).

    Args:
        data: The parsed JSON message data (full JSONL line)

    Returns:
        The content value (list of dicts, a string, or empty list)
    """
    # Primary location: data["message"]["content"]
    message = data.get('message')
    if isinstance(message, dict):
        content = message.get('content')
        if content is not None:
            return content

    # Fallback: data["content"] (older format or non-standard entries)
    content = data.get('content')
    if content is not None:
        return content

    return []


# Attachment fields that carry readable text, in rendering order. `content`
# is a string (hook_success) or a list of strings (hook_additional_context).
ATTACHMENT_TEXT_FIELDS = (
    'type', 'hookName', 'hookEvent', 'command',
    'stdout', 'stderr', 'prompt', 'text', 'content',
)


def get_attachment(data: dict) -> Optional[dict]:
    """Return the `attachment` object of a `type: "attachment"` record, else None."""
    if data.get('type') != 'attachment':
        return None
    attachment = data.get('attachment')
    return attachment if isinstance(attachment, dict) else None


def attachment_type(data: dict) -> Optional[str]:
    """Return the attachment's own type (e.g. 'hook_success'), else None."""
    attachment = get_attachment(data)
    if attachment is None:
        return None
    atype = attachment.get('type')
    return atype if isinstance(atype, str) else None


def attachment_text_fields(data: dict) -> list[tuple[str, str]]:
    """Return an attachment record's readable text as (field, value) pairs.

    Covers ATTACHMENT_TEXT_FIELDS of the attachment object plus each
    `rendered[].content` string, which Claude Code stores at the RECORD's
    top level beside `attachment` (the text the model actually saw).
    Empty values and exact repeats (hook_success content == stdout) are
    dropped. Non-attachment records return [].
    """
    attachment = get_attachment(data)
    if attachment is None:
        return []

    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(field: str, value) -> None:
        if isinstance(value, str) and value and value not in seen:
            seen.add(value)
            pairs.append((field, value))

    for field in ATTACHMENT_TEXT_FIELDS:
        value = attachment.get(field)
        if isinstance(value, list):
            for item in value:
                _add(field, item)
        else:
            _add(field, value)

    rendered = data.get('rendered')
    if isinstance(rendered, list):
        for item in rendered:
            if isinstance(item, dict):
                _add('rendered', item.get('content'))

    return pairs


def human_queued_command_text(data: dict) -> Optional[str]:
    """Return the prompt text of a human-typed `queued_command`, else None.

    A message the owner types while a turn is running is recorded as a
    `queued_command` attachment, not a `user` record. Human ones carry
    commandMode 'prompt' and origin.kind 'human'; task notifications
    (commandMode 'task-notification') and meta/peer messages are not
    human prompts.
    """
    if attachment_type(data) != 'queued_command':
        return None
    attachment = data['attachment']
    origin = attachment.get('origin')
    if attachment.get('commandMode') != 'prompt' or attachment.get('isMeta'):
        return None
    if not isinstance(origin, dict) or origin.get('kind') != 'human':
        return None
    prompt = attachment.get('prompt')
    return prompt if isinstance(prompt, str) else None


def has_matching_result(tool_id: str, messages: list[ParsedMessage]) -> bool:
    """Check if a tool_use has a matching tool_result in the message list.

    Args:
        tool_id: The tool_use id to search for
        messages: List of ParsedMessage objects to search through

    Returns:
        True if a matching tool_result is found, False otherwise

    Note:
        For TOOL_RESULT messages, ParsedMessage.tool_id stores the
        'tool_use_id' field from the tool_result content block.
    """
    for msg in messages:
        if msg.type == MessageType.TOOL_RESULT and msg.tool_id == tool_id:
            return True
    return False


def detect_message_type(data: dict) -> MessageType:
    """Detect the type of message from its JSON structure.

    Args:
        data: The parsed JSON message data

    Returns:
        The detected MessageType

    Detection logic:
        - 'queue-operation' type -> QUEUE_OPERATION
        - 'file-history-snapshot' type -> FILE_HISTORY
        - 'progress' type -> PROGRESS
        - 'system' type -> SYSTEM
        - 'attachment' type -> ATTACHMENT (hook results, reminders,
          queued commands; the subtype is attachment_type(data))
        - 'assistant' type:
            - With tool_use content -> TOOL_USE
            - Otherwise -> ASSISTANT
        - 'user' type:
            - With tool_result content -> TOOL_RESULT
            - Otherwise -> USER
        - Default -> UNKNOWN
    """
    msg_type = data.get('type')

    if msg_type == 'queue-operation':
        return MessageType.QUEUE_OPERATION

    if msg_type == 'file-history-snapshot':
        return MessageType.FILE_HISTORY

    if msg_type == 'progress':
        return MessageType.PROGRESS

    if msg_type == 'system':
        return MessageType.SYSTEM

    if msg_type == 'attachment':
        return MessageType.ATTACHMENT

    if msg_type == 'assistant':
        # Check if content contains tool_use blocks
        content = get_message_content(data)
        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get('type') == 'tool_use':
                    return MessageType.TOOL_USE
        return MessageType.ASSISTANT

    if msg_type == 'user':
        # Check if content contains tool_result blocks
        content = get_message_content(data)
        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get('type') == 'tool_result':
                    return MessageType.TOOL_RESULT
        return MessageType.USER

    return MessageType.UNKNOWN


def dict_to_parsed_message(data: dict) -> ParsedMessage:
    """Convert a single raw JSONL record (dict) into a ParsedMessage.

    Used by both the bulk file parser and the cursor-based pagination
    reader so type detection / timestamp / tool extraction stay in one
    place.
    """
    msg_type = detect_message_type(data)

    timestamp_str = data.get('timestamp', data.get('createdAt', ''))
    timestamp_missing = False
    try:
        timestamp = datetime.fromisoformat(timestamp_str.replace('Z', '+00:00'))
    except (ValueError, AttributeError):
        timestamp = datetime.now(timezone.utc)
        timestamp_missing = True

    session_id = data.get('sessionId', data.get('session_id', ''))

    tool_name = None
    tool_id = None

    if msg_type == MessageType.TOOL_USE:
        content = get_message_content(data)
        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get('type') == 'tool_use':
                    tool_name = item.get('name')
                    tool_id = item.get('id')
                    break

    if msg_type == MessageType.TOOL_RESULT:
        content = get_message_content(data)
        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get('type') == 'tool_result':
                    tool_id = item.get('tool_use_id')
                    break

    return ParsedMessage(
        type=msg_type,
        timestamp=timestamp,
        session_id=session_id,
        content=data,
        tool_name=tool_name,
        tool_id=tool_id,
        timestamp_missing=timestamp_missing,
    )


def parse_jsonl_file(file_path: Path) -> list[ParsedMessage]:
    """Parse a JSONL session file into structured messages.

    Args:
        file_path: Path to the JSONL file to parse

    Returns:
        List of ParsedMessage objects

    Raises:
        FileNotFoundError: If the file doesn't exist

    Note:
        Malformed JSON lines are skipped with a warning printed to stderr.
    """
    if not file_path.exists():
        raise FileNotFoundError(f"Session file not found: {file_path}")

    messages = []

    with open(file_path, 'r', encoding='utf-8') as f:
        for line_num, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue

            try:
                data = json.loads(line)
            except json.JSONDecodeError as e:
                logger.warning(f"Skipping malformed JSON at line {line_num}: {e}")
                continue

            messages.append(dict_to_parsed_message(data))

    return messages
