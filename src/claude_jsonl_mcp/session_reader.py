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

    This attempts to reverse the encoding done by encode_project_path.
    Since the encoding is lossy (all special chars become '-'), we use
    heuristics to determine the original path format:
    - If starts with single letter followed by '--': Windows path (C:--)
    - If starts with '-': Unix absolute path (/)
    - Otherwise: relative path or ambiguous

    Args:
        encoded_path: The encoded path string

    Returns:
        A reconstructed path string (best effort)

    Examples:
        >>> decode_project_path('C--Users-Admin-project')
        'C:/Users/Admin/project'
        >>> decode_project_path('-home-user-project')
        '/home/user/project'

    Note:
        Decoding is lossy and best-effort. The result may not exactly
        match the original path, but should be human-readable.
    """
    if not encoded_path:
        return ''

    # Windows path: starts with single letter followed by '--'
    # Example: 'C--Users-Admin-project' -> 'C:/Users/Admin/project'
    if len(encoded_path) >= 3 and encoded_path[1:3] == '--' and encoded_path[0].isalpha():
        drive_letter = encoded_path[0]
        rest = encoded_path[3:].replace('-', '/')
        return f"{drive_letter}:/{rest}"

    # Unix absolute path: starts with '-'
    # Example: '-home-user-project' -> '/home/user/project'
    if encoded_path.startswith('-'):
        return '/' + encoded_path[1:].replace('-', '/')

    # Relative or ambiguous path
    # Example: 'project-name' -> 'project/name'
    return encoded_path.replace('-', '/')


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


def detect_message_type(data: dict) -> MessageType:
    """Detect the type of message from its JSON structure.

    Args:
        data: The parsed JSON message data

    Returns:
        The detected MessageType

    Detection logic:
        - 'queue-operation' type -> QUEUE_OPERATION
        - 'file-history-snapshot' type -> FILE_HISTORY
        - 'system' type -> SYSTEM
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

    if msg_type == 'system':
        return MessageType.SYSTEM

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

            # Extract common fields
            msg_type = detect_message_type(data)

            # Parse timestamp
            timestamp_str = data.get('timestamp', data.get('createdAt', ''))
            try:
                timestamp = datetime.fromisoformat(timestamp_str.replace('Z', '+00:00'))
            except (ValueError, AttributeError):
                timestamp = datetime.now(timezone.utc)

            # Extract session_id
            session_id = data.get('sessionId', data.get('session_id', ''))

            # Extract tool information for tool_use messages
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

            messages.append(ParsedMessage(
                type=msg_type,
                timestamp=timestamp,
                session_id=session_id,
                content=data,
                tool_name=tool_name,
                tool_id=tool_id
            ))

    return messages
