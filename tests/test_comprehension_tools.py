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
        assert len(result["matches"]) >= 1
        # The first user message "Fix the login bug in auth.py" should match.
        types = [m["type"] for m in result["matches"]]
        assert "user" in types

    def test_substring_match_in_tool_input(self):
        result = self._search(build_session(), query="auth.py")
        assert len(result["matches"]) >= 1
        types = [m["type"] for m in result["matches"]]
        assert "tool_use" in types

    def test_substring_match_in_tool_result(self):
        result = self._search(build_session(), query="old_string not found")
        assert len(result["matches"]) >= 1
        types = [m["type"] for m in result["matches"]]
        assert "tool_result" in types

    def test_no_matches_returns_empty(self):
        result = self._search(build_session(), query="nonexistent_xyz_term")
        assert result["matches"] == []
        assert result["page_info"]["page_messages"] == 0

    def test_regex_search(self):
        result = self._search(build_session(), query=r"def \w+\(\)", regex=True)
        assert len(result["matches"]) >= 1

    def test_case_insensitivity(self):
        result = self._search(build_session(), query="LOGIN BUG")
        assert len(result["matches"]) >= 1

    def test_match_cursor_present_and_monotonic(self):
        # Replaces test_context_messages -- context now comes from a separate
        # query_session(cursor=match_cursor) call. We verify the cursor is
        # exposed and points back into the file in order.
        result = self._search(build_session(), query="auth.py")
        assert len(result["matches"]) >= 2
        cursors = [m["match_cursor"] for m in result["matches"]]
        assert cursors == sorted(cursors)
        assert all(c >= 0 for c in cursors)

    def test_limit_caps_output(self):
        result = self._search(build_session(), query="auth.py", limit=2)
        assert len(result["matches"]) <= 2

    def test_message_types_filter(self):
        result = self._search(
            build_session(), query="login", message_types=["user"]
        )
        for m in result["matches"]:
            assert m["type"] == "user"

    def test_invalid_regex_raises(self):
        with pytest.raises(ValueError, match="Invalid regex"):
            self._search(build_session(), query="[invalid", regex=True)

    def test_file_state_in_page_info(self):
        # Replaces test_total_session_messages_count: pagination envelope
        # carries file_state so agents can budget without an extra call.
        result = self._search(build_session(), query="login")
        fs = result["page_info"]["file_state"]
        assert fs["size_bytes"] > 0
        assert fs["mtime"]

    def test_compact_format(self):
        result = self._search(build_session(), query="login", format="compact")
        assert len(result["matches"]) >= 1
        msg = result["matches"][0]
        assert "timestamp" in msg
        assert "session_id" in msg
        assert "match_cursor" in msg

    def test_full_format(self):
        result = self._search(build_session(), query="login", format="full")
        assert len(result["matches"]) >= 1
        msg = result["matches"][0]
        assert "content" in msg
        assert "timestamp" in msg

    def test_invalid_format_raises(self):
        with pytest.raises(ValueError, match="Invalid format"):
            self._search(build_session(), query="login", format="xml")


# ========== get_session_summary tests ==========


class TestGetSessionSummary:
    # Default response is cheap (counts + duration + tools_used). Tests
    # that need the opt-in arrays explicitly request them via include=.
    ALL_INCLUDES = [
        "counts", "duration", "tools_used",
        "user_prompts", "files_modified", "files_read", "errors",
    ]

    def _summarize(self, messages, **kwargs):
        """Helper: create session file, run summary, cleanup."""
        session_file = create_test_session(messages)
        import claude_jsonl_mcp.server as srv
        original = srv.find_session_file
        srv.find_session_file = lambda sid: session_file
        try:
            return get_session_summary(session_id="test", **kwargs)
        finally:
            srv.find_session_file = original
            session_file.unlink()

    def test_empty_session(self):
        result = self._summarize([], include=self.ALL_INCLUDES)
        assert result["duration"]["start"] is None
        assert result["message_counts"]["user"] == 0
        assert result["user_prompts"]["items"] == []
        assert result["user_prompts"]["total"] == 0
        assert result["tools_used"] == {}
        assert result["files_modified"]["items"] == []
        assert result["files_read"]["items"] == []
        assert result["errors"]["items"] == []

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
        result = self._summarize(build_session(), include=self.ALL_INCLUDES)
        items = result["files_read"]["items"]
        assert "/src/auth.py" in items
        assert "/tests/test_auth.py" in items

    def test_files_modified_extracted(self):
        result = self._summarize(build_session(), include=self.ALL_INCLUDES)
        items = result["files_modified"]["items"]
        assert "/src/auth.py" in items
        assert "/src/logout.py" in items

    def test_errors_extracted(self):
        result = self._summarize(build_session(), include=self.ALL_INCLUDES)
        errors = result["errors"]["items"]
        assert len(errors) == 1
        assert "old_string not found" in errors[0]["preview"]

    def test_duration_calculated(self):
        result = self._summarize(build_session())
        dur = result["duration"]
        assert dur["start"] is not None
        assert dur["end"] is not None
        assert dur["seconds"] == 13 * 60  # last meaningful msg at _ts(13)

    def test_user_prompts_extracted(self):
        result = self._summarize(build_session(), include=self.ALL_INCLUDES)
        prompts = result["user_prompts"]["items"]
        assert len(prompts) == 2
        assert "login bug" in prompts[0]["preview"]
        assert "logout" in prompts[1]["preview"]

    def test_session_id_returned(self):
        result = self._summarize(build_session())
        assert result["session_id"] == "test"

    def test_default_response_excludes_arrays(self):
        # Cheap-by-default: agents must opt in to potentially-large arrays.
        result = self._summarize(build_session())
        assert "user_prompts" not in result
        assert "files_modified" not in result
        assert "files_read" not in result
        assert "errors" not in result
        assert "tools_used" in result   # cheap, on by default
        assert "message_counts" in result
        assert "duration" in result
        assert "file_state" in result   # always present

    def test_array_limit_truncates_with_marker(self):
        # Manufacture > limit modified files by reusing build_session and
        # asking for a limit of 1 -- the existing fixture has 2 distinct
        # modified paths.
        result = self._summarize(
            build_session(), include=["files_modified"], array_limit=1,
        )
        fm = result["files_modified"]
        assert fm["truncated"] is True
        assert len(fm["items"]) == 1
        assert fm["total"] >= 2

    def test_invalid_include_raises(self):
        with pytest.raises(ValueError, match="Invalid include"):
            self._summarize(build_session(), include=["bogus_section"])

    def test_batch_mode_auto_lowers_array_limit(self):
        """In batch mode, default array_limit drops from 50 to 10 to
        protect against response-size multiplication."""
        session_file = create_test_session(build_session())
        import claude_jsonl_mcp.server as srv
        original = srv.find_session_file
        srv.find_session_file = lambda sid: session_file
        try:
            # Build a session with 15 modified files so we can see clipping.
            # (build_session produces 2; we need a synthetic case.)
            # Simpler: assert that the default behavior in batch mode
            # produces a response where truncation uses the batch cap.
            # We craft a session with > 10 user_prompts by reusing the
            # fixture 6 times (12 prompts total).
            large_messages = []
            for i in range(6):
                large_messages.extend(build_session())
            big_file = create_test_session(large_messages)
            srv.find_session_file = lambda sid: big_file
            try:
                # Batch mode with default array_limit -> should cap at 10
                result = get_session_summary(
                    session_ids=["s1"],
                    include=["user_prompts"],
                )
                prompts = result["results"]["s1"]["user_prompts"]
                # total is 12 (6 x 2), batch default cap is 10
                assert prompts["total"] == 12
                assert len(prompts["items"]) == 10
                assert prompts["truncated"] is True
            finally:
                big_file.unlink()
        finally:
            srv.find_session_file = original
            session_file.unlink()

    def test_batch_mode_explicit_limit_honored(self):
        """Explicit array_limit in batch mode overrides the auto cap."""
        large_messages = []
        for i in range(6):
            large_messages.extend(build_session())
        session_file = create_test_session(large_messages)
        import claude_jsonl_mcp.server as srv
        original = srv.find_session_file
        srv.find_session_file = lambda sid: session_file
        try:
            result = get_session_summary(
                session_ids=["s1"],
                include=["user_prompts"],
                array_limit=50,
            )
            prompts = result["results"]["s1"]["user_prompts"]
            # All 12 fit within explicit 50
            assert len(prompts["items"]) == 12
            assert prompts["truncated"] is False
        finally:
            srv.find_session_file = original
            session_file.unlink()

    def test_single_mode_default_array_limit_is_50(self):
        """Single mode retains the generous 50 cap by default."""
        large_messages = []
        for i in range(6):
            large_messages.extend(build_session())
        session_file = create_test_session(large_messages)
        import claude_jsonl_mcp.server as srv
        original = srv.find_session_file
        srv.find_session_file = lambda sid: session_file
        try:
            result = get_session_summary(
                session_id="test",
                include=["user_prompts"],
            )
            prompts = result["user_prompts"]
            # Single mode default of 50 accommodates all 12
            assert len(prompts["items"]) == 12
            assert prompts["truncated"] is False
        finally:
            srv.find_session_file = original
            session_file.unlink()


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
        # tool_results have raw type "user" but are filtered out by the
        # MessageType.USER predicate.
        result = self._get_prompts(build_session())
        assert len(result["prompts"]) == 2

    def test_prompt_text_content(self):
        result = self._get_prompts(build_session())
        texts = [p["text"] for p in result["prompts"]]
        assert "Fix the login bug in auth.py" in texts[0]
        assert "Now add a logout feature" in texts[1]

    def test_match_cursors_monotonic(self):
        # Replaces test_correct_indices: list-position indices are gone;
        # what matters is each prompt carries a byte-offset cursor
        # pointing back to its location in the file, in file order.
        result = self._get_prompts(build_session())
        cursors = [p["match_cursor"] for p in result["prompts"]]
        assert cursors == sorted(cursors)
        assert all(c >= 0 for c in cursors)

    def test_empty_session(self):
        result = self._get_prompts([])
        assert result["prompts"] == []
        assert result["page_info"]["page_messages"] == 0
        assert result["page_info"]["has_more"] is False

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
        assert result["prompts"] == []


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
        """Default detail tier returns minimal fields + file_state for cheap polling."""
        result = self._get_status(build_session())
        assert set(result.keys()) == {"session_id", "status", "last_activity", "file_state"}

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
        assert set(result.keys()) == {"session_id", "status", "last_activity", "file_state"}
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
