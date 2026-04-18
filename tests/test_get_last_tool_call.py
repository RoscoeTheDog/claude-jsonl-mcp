"""Tests for get_last_tool_call MCP tool."""

import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from claude_jsonl_mcp.server import (
    get_last_tool_call as get_last_tool_call_tool,
    truncate_input,
    truncate_result,
)

# Access the underlying function from the FastMCP tool
get_last_tool_call = get_last_tool_call_tool.fn


def create_test_session(messages: list[dict]) -> Path:
    """Create a temporary JSONL session file with test messages.

    Args:
        messages: List of message dictionaries to write to the file

    Returns:
        Path to the temporary JSONL file
    """
    tmp_file = tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False, encoding='utf-8')
    for msg in messages:
        tmp_file.write(json.dumps(msg) + '\n')
    tmp_file.close()
    return Path(tmp_file.name)


def _invoke(session_file: Path, session_id: str = "test") -> dict:
    """Helper: monkey-patch session lookup and call get_last_tool_call."""
    import claude_jsonl_mcp.server as srv
    original = srv.find_session_file
    srv.find_session_file = lambda sid: session_file
    try:
        return get_last_tool_call(session_id)
    finally:
        srv.find_session_file = original


def test_find_tool_use_with_matching_result():
    """Test finding tool_use with matching tool_result."""
    messages = [
        {
            "type": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_123",
                    "name": "Bash",
                    "input": {"command": "ls -la", "timeout": 5000}
                }
            ],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sessionId": "test-session"
        },
        {
            "type": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_123",
                    "content": "total 48\ndrwxr-xr-x 10 user user 4096 Jan 31 10:00 .\ndrwxr-xr-x  5 user user 4096 Jan 30 15:00 ..",
                    "is_error": False
                }
            ],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sessionId": "test-session"
        }
    ]

    session_file = create_test_session(messages)
    try:
        result = _invoke(session_file)

        assert result["tool_name"] == "Bash"
        assert result["has_result"] is True
        assert result["success"] is True
        assert "ls -la" in result["input_summary"]
        assert "total 48" in result["result_preview"]
    finally:
        session_file.unlink()


def test_find_tool_use_without_result():
    """Test finding tool_use without result (pending execution)."""
    messages = [
        {
            "type": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_456",
                    "name": "Read",
                    "input": {"file_path": "/path/to/file.txt"}
                }
            ],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sessionId": "test-session"
        }
    ]

    session_file = create_test_session(messages)
    try:
        result = _invoke(session_file)

        assert result["tool_name"] == "Read"
        assert result["has_result"] is False
        assert result["success"] is None
        assert "file_path" in result["input_summary"]
        assert result["result_preview"] is None
    finally:
        session_file.unlink()


def test_tool_result_with_error():
    """Test with is_error=True tool_result (success=False)."""
    messages = [
        {
            "type": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_789",
                    "name": "Edit",
                    "input": {"file_path": "/test.py", "old_string": "foo", "new_string": "bar"}
                }
            ],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sessionId": "test-session"
        },
        {
            "type": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_789",
                    "content": "Error: old_string not found in file",
                    "is_error": True
                }
            ],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sessionId": "test-session"
        }
    ]

    session_file = create_test_session(messages)
    try:
        result = _invoke(session_file)

        assert result["tool_name"] == "Edit"
        assert result["has_result"] is True
        assert result["success"] is False
        assert "old_string not found" in result["result_preview"]
    finally:
        session_file.unlink()


def test_input_truncation_with_long_inputs():
    """Test input truncation with long inputs."""
    long_command = "echo " + "x" * 300
    messages = [
        {
            "type": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_abc",
                    "name": "Bash",
                    "input": {"command": long_command, "timeout": 5000}
                }
            ],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sessionId": "test-session"
        }
    ]

    session_file = create_test_session(messages)
    try:
        result = _invoke(session_file)

        assert result["tool_name"] == "Bash"
        assert len(result["input_summary"]) <= 215  # 200 + " (truncated)" suffix
        assert "truncated" in result["input_summary"]
    finally:
        session_file.unlink()


def test_result_truncation_with_long_outputs():
    """Test result truncation with long outputs."""
    long_output = "x" * 700
    messages = [
        {
            "type": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_def",
                    "name": "Read",
                    "input": {"file_path": "/test.txt"}
                }
            ],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sessionId": "test-session"
        },
        {
            "type": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_def",
                    "content": long_output,
                    "is_error": False
                }
            ],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sessionId": "test-session"
        }
    ]

    session_file = create_test_session(messages)
    try:
        result = _invoke(session_file)

        assert result["tool_name"] == "Read"
        assert len(result["result_preview"]) <= 515  # 500 + " (truncated)" suffix
        assert "truncated" in result["result_preview"]
    finally:
        session_file.unlink()


def test_multiple_tool_calls_returns_last():
    """Test with multiple tool calls (returns only the last one)."""
    messages = [
        {
            "type": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_first",
                    "name": "Bash",
                    "input": {"command": "pwd"}
                }
            ],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sessionId": "test-session"
        },
        {
            "type": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_first",
                    "content": "/home/user",
                    "is_error": False
                }
            ],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sessionId": "test-session"
        },
        {
            "type": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_last",
                    "name": "Read",
                    "input": {"file_path": "/test.txt"}
                }
            ],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sessionId": "test-session"
        },
        {
            "type": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_last",
                    "content": "test content",
                    "is_error": False
                }
            ],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sessionId": "test-session"
        }
    ]

    session_file = create_test_session(messages)
    try:
        result = _invoke(session_file)

        assert result["tool_name"] == "Read"
        assert "test.txt" in result["input_summary"]
        assert "test content" in result["result_preview"]
    finally:
        session_file.unlink()


def test_empty_session():
    """Test empty session (no tool calls)."""
    messages = []

    session_file = create_test_session(messages)
    try:
        result = _invoke(session_file)

        assert result["tool_name"] is None
        assert result["input_summary"] is None
        assert result["has_result"] is False
        assert result["success"] is None
        assert result["result_preview"] is None
    finally:
        session_file.unlink()


def test_session_without_tools():
    """Test session with only user/assistant messages (no tools)."""
    messages = [
        {
            "type": "user",
            "content": [{"type": "text", "text": "Hello"}],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sessionId": "test-session"
        },
        {
            "type": "assistant",
            "content": [{"type": "text", "text": "Hi there!"}],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sessionId": "test-session"
        }
    ]

    session_file = create_test_session(messages)
    try:
        result = _invoke(session_file)

        assert result["tool_name"] is None
        assert result["input_summary"] is None
        assert result["has_result"] is False
        assert result["success"] is None
        assert result["result_preview"] is None
    finally:
        session_file.unlink()


def test_truncate_input_respects_limit():
    """Test truncate_input function respects max_length."""
    short_input = {"command": "ls"}
    long_input = {"command": "echo " + "x" * 300, "timeout": 5000}

    # Short input should not be truncated
    result = truncate_input(short_input, max_length=200)
    assert len(result) <= 200
    assert "truncated" not in result

    # Long input should be truncated
    result = truncate_input(long_input, max_length=200)
    assert len(result) <= 215  # 200 + len("... (truncated)")
    assert "truncated" in result


def test_truncate_result_handles_list_content():
    """Test truncate_result handles list content with text and image."""
    # List with text parts
    list_content = [
        {"type": "text", "text": "Output line 1"},
        {"type": "text", "text": "Output line 2"},
        {"type": "image", "source": {"type": "base64", "data": "..."}}
    ]

    result = truncate_result(list_content, max_length=500)
    assert "Output line 1" in result
    assert "Output line 2" in result
    assert "[image data]" in result


def test_truncate_result_handles_dict_content():
    """Test truncate_result handles dict content."""
    dict_content = {"status": "success", "data": {"key": "value"}}

    result = truncate_result(dict_content, max_length=500)
    assert "status" in result
    assert "success" in result


def test_truncate_result_handles_string_content():
    """Test truncate_result handles string content."""
    short_string = "Success"
    long_string = "x" * 600

    # Short string should not be truncated
    result = truncate_result(short_string, max_length=500)
    assert result == "Success"
    assert "truncated" not in result

    # Long string should be truncated
    result = truncate_result(long_string, max_length=500)
    assert len(result) <= 515  # 500 + len("... (truncated)")
    assert "truncated" in result
