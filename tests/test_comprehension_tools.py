"""Tests for retrospective comprehension tools: search_session, get_session_summary, get_user_prompts."""

import json
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest

from claude_jsonl_mcp.server import (
    search_session as search_session_tool,
    get_session_summary as get_session_summary_tool,
    get_user_prompts as get_user_prompts_tool,
    get_session_status as get_session_status_tool,
    validate_dispatch as validate_dispatch_tool,
    _extract_searchable_text,
)
from claude_jsonl_mcp.session_reader import parse_jsonl_file

# Access the underlying function from the FastMCP tool
search_session = search_session_tool.fn
get_session_summary = get_session_summary_tool.fn
get_user_prompts = get_user_prompts_tool.fn
get_session_status = get_session_status_tool.fn
validate_dispatch = validate_dispatch_tool.fn


def create_test_session(messages: list[dict]) -> Path:
    """Create a temporary JSONL session file with test messages."""
    tmp_file = tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False, encoding='utf-8')
    for msg in messages:
        tmp_file.write(json.dumps(msg) + '\n')
    tmp_file.close()
    return Path(tmp_file.name)


def _ts(offset_minutes: int = 0) -> str:
    """Generate an ISO timestamp offset from a fixed base time."""
    base = datetime(2026, 2, 6, 10, 0, 0, tzinfo=timezone.utc)
    return (base + timedelta(minutes=offset_minutes)).isoformat()


def build_session():
    """Build a realistic multi-message session for testing.

    Returns a list of raw JSONL message dicts simulating:
    0: user text "Fix the login bug in auth.py"
    1: assistant text "I'll look into the login bug."
    2: tool_use Read file_path=/src/auth.py
    3: tool_result (success) "def login():..."
    4: tool_use Edit file_path=/src/auth.py old_string="broken" new_string="fixed"
    5: tool_result (error) "old_string not found in file"
    6: tool_use Edit file_path=/src/auth.py old_string="bug" new_string="fix"
    7: tool_result (success) "Edit applied"
    8: tool_use Read file_path=/tests/test_auth.py
    9: tool_result (success) "def test_login():..."
    10: assistant text "The login bug has been fixed."
    11: user text "Now add a logout feature"
    12: tool_use Write file_path=/src/logout.py
    13: tool_result (success) "File written"
    14: system message "Session ended"
    """
    return [
        {
            "type": "user",
            "content": [{"type": "text", "text": "Fix the login bug in auth.py"}],
            "timestamp": _ts(0),
            "sessionId": "test-session",
        },
        {
            "type": "assistant",
            "content": [{"type": "text", "text": "I'll look into the login bug."}],
            "timestamp": _ts(1),
            "sessionId": "test-session",
        },
        {
            "type": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_001",
                    "name": "Read",
                    "input": {"file_path": "/src/auth.py"},
                }
            ],
            "timestamp": _ts(2),
            "sessionId": "test-session",
        },
        {
            "type": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_001",
                    "content": "def login():\n    pass  # login logic here",
                    "is_error": False,
                }
            ],
            "timestamp": _ts(3),
            "sessionId": "test-session",
        },
        {
            "type": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_002",
                    "name": "Edit",
                    "input": {
                        "file_path": "/src/auth.py",
                        "old_string": "broken",
                        "new_string": "fixed",
                    },
                }
            ],
            "timestamp": _ts(4),
            "sessionId": "test-session",
        },
        {
            "type": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_002",
                    "content": "Error: old_string not found in file",
                    "is_error": True,
                }
            ],
            "timestamp": _ts(5),
            "sessionId": "test-session",
        },
        {
            "type": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_003",
                    "name": "Edit",
                    "input": {
                        "file_path": "/src/auth.py",
                        "old_string": "bug",
                        "new_string": "fix",
                    },
                }
            ],
            "timestamp": _ts(6),
            "sessionId": "test-session",
        },
        {
            "type": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_003",
                    "content": "Edit applied successfully",
                    "is_error": False,
                }
            ],
            "timestamp": _ts(7),
            "sessionId": "test-session",
        },
        {
            "type": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_004",
                    "name": "Read",
                    "input": {"file_path": "/tests/test_auth.py"},
                }
            ],
            "timestamp": _ts(8),
            "sessionId": "test-session",
        },
        {
            "type": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_004",
                    "content": "def test_login():\n    assert login() is not None",
                    "is_error": False,
                }
            ],
            "timestamp": _ts(9),
            "sessionId": "test-session",
        },
        {
            "type": "assistant",
            "content": [{"type": "text", "text": "The login bug has been fixed."}],
            "timestamp": _ts(10),
            "sessionId": "test-session",
        },
        {
            "type": "user",
            "content": [{"type": "text", "text": "Now add a logout feature"}],
            "timestamp": _ts(11),
            "sessionId": "test-session",
        },
        {
            "type": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_005",
                    "name": "Write",
                    "input": {"file_path": "/src/logout.py", "content": "def logout(): pass"},
                }
            ],
            "timestamp": _ts(12),
            "sessionId": "test-session",
        },
        {
            "type": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_005",
                    "content": "File written successfully",
                    "is_error": False,
                }
            ],
            "timestamp": _ts(13),
            "sessionId": "test-session",
        },
        {
            "type": "system",
            "content": "Session ended",
            "timestamp": _ts(14),
            "sessionId": "test-session",
        },
    ]


# ========== _extract_searchable_text tests ==========


class TestExtractSearchableText:
    def test_extracts_user_text(self):
        session_file = create_test_session([
            {
                "type": "user",
                "content": [{"type": "text", "text": "Hello world"}],
                "timestamp": _ts(0),
                "sessionId": "test",
            }
        ])
        try:
            messages = parse_jsonl_file(session_file)
            text = _extract_searchable_text(messages[0])
            assert "Hello world" in text
        finally:
            session_file.unlink()

    def test_extracts_tool_use_input(self):
        session_file = create_test_session([
            {
                "type": "assistant",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "t1",
                        "name": "Bash",
                        "input": {"command": "ls -la /tmp"},
                    }
                ],
                "timestamp": _ts(0),
                "sessionId": "test",
            }
        ])
        try:
            messages = parse_jsonl_file(session_file)
            text = _extract_searchable_text(messages[0])
            assert "Bash" in text
            assert "ls -la /tmp" in text
        finally:
            session_file.unlink()

    def test_extracts_tool_result_content(self):
        session_file = create_test_session([
            {
                "type": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "t1",
                        "content": "total 48 files found",
                        "is_error": False,
                    }
                ],
                "timestamp": _ts(0),
                "sessionId": "test",
            }
        ])
        try:
            messages = parse_jsonl_file(session_file)
            text = _extract_searchable_text(messages[0])
            assert "total 48 files found" in text
        finally:
            session_file.unlink()

    def test_extracts_tool_result_list_content(self):
        session_file = create_test_session([
            {
                "type": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "t1",
                        "content": [
                            {"type": "text", "text": "line one"},
                            {"type": "text", "text": "line two"},
                        ],
                        "is_error": False,
                    }
                ],
                "timestamp": _ts(0),
                "sessionId": "test",
            }
        ])
        try:
            messages = parse_jsonl_file(session_file)
            text = _extract_searchable_text(messages[0])
            assert "line one" in text
            assert "line two" in text
        finally:
            session_file.unlink()

    def test_extracts_string_content(self):
        session_file = create_test_session([
            {
                "type": "system",
                "content": "Session started",
                "timestamp": _ts(0),
                "sessionId": "test",
            }
        ])
        try:
            messages = parse_jsonl_file(session_file)
            text = _extract_searchable_text(messages[0])
            assert "Session started" in text
        finally:
            session_file.unlink()


# ========== search_session tests ==========


class TestSearchSession:
    def _search(self, messages, **kwargs):
        """Helper: create session file, run search, cleanup."""
        session_file = create_test_session(messages)
        # Monkey-patch find_session_file to return our temp file
        import claude_jsonl_mcp.server as srv
        original = srv.find_session_file
        srv.find_session_file = lambda sid: session_file
        try:
            return search_session(session_id="test", **kwargs)
        finally:
            srv.find_session_file = original
            session_file.unlink()

    def test_substring_match_in_user_text(self):
        result = self._search(build_session(), query="login bug")
        assert result["total_matches"] >= 1
        # The user message "Fix the login bug in auth.py" should match
        match_indices = [m["index"] for m in result["messages"] if m["is_match"]]
        assert 0 in match_indices

    def test_substring_match_in_tool_input(self):
        result = self._search(build_session(), query="auth.py")
        assert result["total_matches"] >= 1
        # Tool use with file_path="/src/auth.py" should match
        match_types = [m["type"] for m in result["messages"] if m["is_match"]]
        assert "tool_use" in match_types

    def test_substring_match_in_tool_result(self):
        result = self._search(build_session(), query="old_string not found")
        assert result["total_matches"] >= 1
        match_indices = [m["index"] for m in result["messages"] if m["is_match"]]
        assert 5 in match_indices  # The error tool_result

    def test_no_matches_returns_empty(self):
        result = self._search(build_session(), query="nonexistent_xyz_term")
        assert result["total_matches"] == 0
        assert result["messages"] == []

    def test_regex_search(self):
        result = self._search(build_session(), query=r"def \w+\(\)", regex=True)
        assert result["total_matches"] >= 1

    def test_case_insensitivity(self):
        result = self._search(build_session(), query="LOGIN BUG")
        assert result["total_matches"] >= 1

    def test_context_messages(self):
        result = self._search(build_session(), query="old_string not found", context_messages=1)
        assert result["total_matches"] >= 1
        # Should include context messages around index 5
        indices = [m["index"] for m in result["messages"]]
        assert 4 in indices  # one before
        assert 5 in indices  # the match
        assert 6 in indices  # one after
        # Verify is_match flags
        for m in result["messages"]:
            if m["index"] == 5:
                assert m["is_match"] is True
            elif m["index"] in (4, 6):
                assert m["is_match"] is False

    def test_max_results_caps_output(self):
        result = self._search(build_session(), query="test-session", max_results=2)
        # "test-session" appears in every message's sessionId via searchable text
        # But sessionId is in the raw content dict, not in text blocks
        # Let's use a term that appears in multiple messages
        result = self._search(build_session(), query="auth.py", max_results=2)
        assert result["total_matches"] <= 2

    def test_message_types_filter(self):
        result = self._search(
            build_session(), query="login", message_types=["user"]
        )
        # Only user messages should be searched
        for m in result["messages"]:
            if m["is_match"]:
                assert m["type"] == "user"

    def test_invalid_regex_raises(self):
        with pytest.raises(ValueError, match="Invalid regex"):
            self._search(build_session(), query="[invalid", regex=True)

    def test_total_session_messages_count(self):
        result = self._search(build_session(), query="login")
        assert result["total_session_messages"] == 15

    def test_compact_format(self):
        result = self._search(build_session(), query="login", format="compact")
        assert result["total_matches"] >= 1
        msg = result["messages"][0]
        assert "timestamp" in msg
        assert "session_id" in msg
        assert "index" in msg

    def test_full_format(self):
        result = self._search(build_session(), query="login", format="full")
        assert result["total_matches"] >= 1
        msg = result["messages"][0]
        assert "content" in msg
        assert "timestamp" in msg

    def test_invalid_format_raises(self):
        with pytest.raises(ValueError, match="Invalid format"):
            self._search(build_session(), query="login", format="xml")


# ========== get_session_summary tests ==========


class TestGetSessionSummary:
    def _summarize(self, messages):
        """Helper: create session file, run summary, cleanup."""
        session_file = create_test_session(messages)
        import claude_jsonl_mcp.server as srv
        original = srv.find_session_file
        srv.find_session_file = lambda sid: session_file
        try:
            return get_session_summary(session_id="test")
        finally:
            srv.find_session_file = original
            session_file.unlink()

    def test_empty_session(self):
        result = self._summarize([])
        assert result["duration"]["start"] is None
        assert result["message_counts"]["user"] == 0
        assert result["user_prompts"] == []
        assert result["tools_used"] == {}
        assert result["files_modified"] == []
        assert result["files_read"] == []
        assert result["errors"] == []

    def test_message_counts(self):
        result = self._summarize(build_session())
        counts = result["message_counts"]
        # 2 user text + 5 tool_result = 2 user (tool_results are classified as tool_result)
        assert counts["user"] == 2
        assert counts["assistant"] == 2  # 2 plain assistant text messages
        assert counts["tool_use"] == 5
        assert counts["tool_result"] == 5
        assert counts["system"] == 1
        assert counts["other"] == 0

    def test_tools_used_counter(self):
        result = self._summarize(build_session())
        tools = result["tools_used"]
        assert tools["Read"] == 2
        assert tools["Edit"] == 2
        assert tools["Write"] == 1

    def test_files_read_extracted(self):
        result = self._summarize(build_session())
        assert "/src/auth.py" in result["files_read"]
        assert "/tests/test_auth.py" in result["files_read"]

    def test_files_modified_extracted(self):
        result = self._summarize(build_session())
        assert "/src/auth.py" in result["files_modified"]
        assert "/src/logout.py" in result["files_modified"]

    def test_errors_extracted(self):
        result = self._summarize(build_session())
        assert len(result["errors"]) == 1
        error = result["errors"][0]
        assert error["index"] == 5
        assert "old_string not found" in error["preview"]

    def test_duration_calculated(self):
        result = self._summarize(build_session())
        dur = result["duration"]
        assert dur["start"] is not None
        assert dur["end"] is not None
        assert dur["seconds"] == 13 * 60  # last meaningful msg at _ts(13)

    def test_user_prompts_extracted(self):
        result = self._summarize(build_session())
        prompts = result["user_prompts"]
        assert len(prompts) == 2
        assert "login bug" in prompts[0]["preview"]
        assert "logout" in prompts[1]["preview"]

    def test_session_id_returned(self):
        result = self._summarize(build_session())
        assert result["session_id"] == "test"


# ========== get_user_prompts tests ==========


class TestGetUserPrompts:
    def _get_prompts(self, messages, **kwargs):
        """Helper: create session file, run get_user_prompts, cleanup."""
        session_file = create_test_session(messages)
        import claude_jsonl_mcp.server as srv
        original = srv.find_session_file
        srv.find_session_file = lambda sid: session_file
        try:
            return get_user_prompts(session_id="test", **kwargs)
        finally:
            srv.find_session_file = original
            session_file.unlink()

    def test_returns_only_user_messages(self):
        result = self._get_prompts(build_session())
        # Should return 2 user prompts (not tool_results which are also type: "user")
        assert result["total_prompts"] == 2
        assert len(result["prompts"]) == 2

    def test_prompt_text_content(self):
        result = self._get_prompts(build_session())
        texts = [p["text"] for p in result["prompts"]]
        assert "Fix the login bug in auth.py" in texts[0]
        assert "Now add a logout feature" in texts[1]

    def test_correct_indices(self):
        result = self._get_prompts(build_session())
        indices = [p["index"] for p in result["prompts"]]
        assert indices == [0, 11]

    def test_empty_session(self):
        result = self._get_prompts([])
        assert result["total_prompts"] == 0
        assert result["prompts"] == []

    def test_max_chars_truncation(self):
        long_text = "x" * 1000
        messages = [
            {
                "type": "user",
                "content": [{"type": "text", "text": long_text}],
                "timestamp": _ts(0),
                "sessionId": "test",
            }
        ]
        result = self._get_prompts(messages, max_chars=50)
        assert len(result["prompts"][0]["text"]) <= 53  # 50 + "..."

    def test_timestamps_present(self):
        result = self._get_prompts(build_session())
        for prompt in result["prompts"]:
            assert "timestamp" in prompt
            assert "ago" in prompt

    def test_session_id_returned(self):
        result = self._get_prompts(build_session())
        assert result["session_id"] == "test"

    def test_session_with_only_tool_results(self):
        """Ensure tool_result messages (raw type: user) are NOT returned."""
        messages = [
            {
                "type": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "t1",
                        "content": "some result",
                        "is_error": False,
                    }
                ],
                "timestamp": _ts(0),
                "sessionId": "test",
            }
        ]
        result = self._get_prompts(messages)
        assert result["total_prompts"] == 0


# ========== get_session_status detail tier tests ==========


class TestGetSessionStatusDetail:
    def _get_status(self, messages, **kwargs):
        """Helper: create session file, monkey-patch, run get_session_status, cleanup."""
        session_file = create_test_session(messages)
        import claude_jsonl_mcp.server as srv
        original = srv.find_session_file
        srv.find_session_file = lambda sid: session_file
        try:
            return get_session_status(session_id="test", **kwargs)
        finally:
            srv.find_session_file = original
            session_file.unlink()

    def test_default_detail_is_status(self):
        """Default detail tier returns only session_id, status, last_activity."""
        result = self._get_status(build_session())
        assert set(result.keys()) == {"session_id", "status", "last_activity"}

    def test_status_tier_minimal_fields(self):
        result = self._get_status(build_session(), detail="status")
        assert "session_id" in result
        assert "status" in result
        assert "last_activity" in result
        assert "message_count" not in result
        assert "last_tool" not in result
        assert "file_path" not in result
        assert "liveness" not in result
        assert "status_detail" not in result

    def test_standard_tier_adds_debugging_fields(self):
        result = self._get_status(build_session(), detail="standard")
        assert "session_id" in result
        assert "status" in result
        assert "last_activity" in result
        assert "message_count" in result
        assert "last_tool" in result
        assert "status_detail" in result
        # Should NOT include full-only fields
        assert "file_path" not in result
        assert "liveness" not in result

    def test_full_tier_includes_everything(self):
        result = self._get_status(build_session(), detail="full")
        assert "session_id" in result
        assert "status" in result
        assert "last_activity" in result
        assert "message_count" in result
        assert "last_tool" in result
        assert "status_detail" in result
        assert "file_path" in result
        assert "liveness" in result
        # Verify liveness sub-fields
        liveness = result["liveness"]
        assert "layer1_status" in liveness
        assert "pending_tool_ids" in liveness
        assert "idle_threshold_seconds" in liveness
        assert "seconds_since_activity" in liveness

    def test_empty_session_status_tier(self):
        result = self._get_status([], detail="status")
        assert set(result.keys()) == {"session_id", "status", "last_activity"}
        assert result["status"] == "unknown"
        assert result["last_activity"] == "never"

    def test_empty_session_full_tier(self):
        result = self._get_status([], detail="full")
        assert "file_path" in result
        assert result["status"] == "unknown"

    def test_invalid_detail_raises(self):
        with pytest.raises(ValueError, match="Invalid detail"):
            self._get_status(build_session(), detail="verbose")

    def test_batch_mode_respects_detail(self):
        """Batch mode passes detail through to each session."""
        session_file = create_test_session(build_session())
        import claude_jsonl_mcp.server as srv
        original = srv.find_session_file
        srv.find_session_file = lambda sid: session_file
        try:
            result = get_session_status(
                session_ids=["test1"],
                detail="status",
            )
            session_result = result["results"]["test1"]
            assert "message_count" not in session_result
            assert "liveness" not in session_result
        finally:
            srv.find_session_file = original
            session_file.unlink()


# ========== validate_dispatch detail tier tests ==========


class TestValidateDispatchDetail:
    def _validate(self, messages, **kwargs):
        """Helper: create session file, monkey-patch find_session_file, run validate_dispatch."""
        session_file = create_test_session(messages)
        import claude_jsonl_mcp.server as srv
        original_find = srv.find_session_file

        # Also patch get_session_file_path since validate_dispatch uses it
        original_get_path = srv.get_session_file_path
        srv.find_session_file = lambda sid: session_file
        srv.get_session_file_path = lambda sid, pp=None: session_file
        try:
            return validate_dispatch(
                session_id="test-session",
                timeout_seconds=0.1,
                poll_interval=0.05,
                **kwargs,
            )
        finally:
            srv.find_session_file = original_find
            srv.get_session_file_path = original_get_path
            session_file.unlink()

    def test_default_detail_excludes_checks(self):
        """Default detail tier returns only valid, level_passed, waited_seconds."""
        result = self._validate(build_session(), level=1)
        assert "valid" in result
        assert "level_passed" in result
        assert "waited_seconds" in result
        assert "checks" not in result

    def test_status_tier_no_checks(self):
        result = self._validate(build_session(), level=1, detail="status")
        assert "checks" not in result

    def test_standard_tier_includes_checks(self):
        result = self._validate(build_session(), level=1, detail="standard")
        assert "checks" in result
        assert isinstance(result["checks"], list)
        assert len(result["checks"]) >= 1

    def test_full_tier_includes_checks(self):
        result = self._validate(build_session(), level=1, detail="full")
        assert "checks" in result

    def test_invalid_detail_raises(self):
        with pytest.raises(ValueError, match="Invalid detail"):
            self._validate(build_session(), level=1, detail="verbose")
