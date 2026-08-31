"""v0.4.0 feature tests: text tier, response budget, stop_reason,
match-centered search previews, self-describing truncation, facet-aware
type filters, timestamp honesty, since_cursor wait, whole-record cap."""

from __future__ import annotations

import asyncio
import json
import tempfile
import threading
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest

from claude_jsonl_mcp.pagination import read_page, _maybe_truncate_content
from claude_jsonl_mcp.server import (
    query_session as query_session_tool,
    search_session as search_session_tool,
    get_user_prompts as get_user_prompts_tool,
    wait_for_activity_tool as wait_tool,
    _extract_text_blocks,
    _match_window,
)
from claude_jsonl_mcp.session_reader import dict_to_parsed_message

query_session = query_session_tool.fn
search_session = search_session_tool.fn
get_user_prompts = get_user_prompts_tool.fn
wait_for_activity_tool = wait_tool.fn


def _ts(offset_minutes: int = 0) -> str:
    base = datetime(2026, 2, 6, 10, 0, 0, tzinfo=timezone.utc)
    return (base + timedelta(minutes=offset_minutes)).isoformat()


def _write_session(tmp_path: Path, records: list[dict]) -> Path:
    f = tmp_path / "s.jsonl"
    with open(f, "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r) + "\n")
    return f


def _assistant(text: str, minute: int = 0, thinking: str = "", signature: str = "SIGBLOB",
               tool_use: dict | None = None) -> dict:
    content = []
    if thinking:
        content.append({"type": "thinking", "thinking": thinking, "signature": signature})
    if text:
        content.append({"type": "text", "text": text})
    if tool_use:
        content.append({"type": "tool_use", "id": "tu_1", "name": tool_use["name"],
                        "input": tool_use.get("input", {})})
    return {
        "type": "assistant",
        "timestamp": _ts(minute),
        "sessionId": "sess-1",
        "message": {"role": "assistant", "content": content},
        "usage": {"input_tokens": 5, "output_tokens": 9},
    }


def _user(text: str, minute: int = 0) -> dict:
    return {
        "type": "user",
        "timestamp": _ts(minute),
        "sessionId": "sess-1",
        "message": {"role": "user", "content": text},
    }


def _tool_result(text: str, minute: int = 0, is_error: bool = False) -> dict:
    return {
        "type": "user",
        "timestamp": _ts(minute),
        "sessionId": "sess-1",
        "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "tu_1", "is_error": is_error,
             "content": [{"type": "text", "text": text}]},
        ]},
    }


# ---------------------------------------------------------------- text tier

class TestTextTier:
    def test_text_tier_end_to_end(self, tmp_path, monkeypatch):
        import claude_jsonl_mcp.server as srv
        long_text = "prose " * 200
        f = _write_session(tmp_path, [
            _user("do the thing"),
            _assistant(long_text, minute=1, thinking="hidden reasoning"),
            _tool_result("tool output text", minute=2),
        ])
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: f)

        out = query_session(session_id="sess-1", format="text")
        texts = [m["text"] for m in out["messages"]]
        assert texts[0] == "do the thing"
        assert long_text.strip() in texts[1]
        assert "[tool_result] tool output text" in texts[2]
        # envelope noise absent
        joined = json.dumps(out["messages"])
        assert "SIGBLOB" not in joined
        assert "usage" not in joined
        # thinking excluded by default
        assert "hidden reasoning" not in joined
        # rows carry match_cursor + honest timestamps
        assert all("match_cursor" in m for m in out["messages"])
        assert out["messages"][0]["timestamp"] is not None

    def test_text_tier_include_thinking(self, tmp_path, monkeypatch):
        import claude_jsonl_mcp.server as srv
        f = _write_session(tmp_path, [_assistant("answer", thinking="visible reasoning")])
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: f)
        out = query_session(session_id="sess-1", format="text", include_thinking=True)
        joined = json.dumps(out["messages"])
        assert "visible reasoning" in joined
        assert "SIGBLOB" not in joined  # signature still never included

    def test_text_cap_is_self_describing(self, tmp_path, monkeypatch):
        import claude_jsonl_mcp.server as srv
        f = _write_session(tmp_path, [_assistant("x" * 5000)])
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: f)
        out = query_session(session_id="sess-1", format="text", max_message_bytes=1000)
        row = out["messages"][0]
        assert row["text_truncated"] is True
        assert row["full_chars"] == 5000
        assert len(row["text"]) == 1000
        assert "hint" in out

    def test_extract_text_blocks_renders_tool_use(self):
        msg = dict_to_parsed_message(_assistant("", tool_use={"name": "Read", "input": {"file_path": "/x"}}))
        text = _extract_text_blocks(msg)
        assert text.startswith("[tool_use:Read]")
        assert "/x" in text


# ------------------------------------------------------- summary truncation

class TestSummaryTruncationMeta:
    def test_summary_preview_truncation_flags(self, tmp_path, monkeypatch):
        import claude_jsonl_mcp.server as srv
        f = _write_session(tmp_path, [_assistant("y" * 500), _assistant("short", minute=1)])
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: f)
        out = query_session(session_id="sess-1", format="summary")
        long_row, short_row = out["messages"]
        assert long_row["preview_truncated"] is True
        assert long_row["full_chars"] == 500
        assert "preview_truncated" not in short_row
        assert "hint" in out and "format='text'" in out["hint"]

    def test_no_hint_when_nothing_truncated(self, tmp_path, monkeypatch):
        import claude_jsonl_mcp.server as srv
        f = _write_session(tmp_path, [_assistant("short")])
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: f)
        out = query_session(session_id="sess-1", format="summary")
        assert "hint" not in out


# ------------------------------------------------------------ search window

class TestMatchCenteredSearch:
    def test_preview_centers_on_match_deep_in_message(self, tmp_path, monkeypatch):
        import claude_jsonl_mcp.server as srv
        deep = ("filler " * 500) + "NEEDLE-XYZ appears here" + (" trailer" * 50)
        f = _write_session(tmp_path, [_assistant(deep)])
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: f)
        out = search_session(session_id="sess-1", query="needle-xyz")
        row = out["matches"][0]
        assert "NEEDLE-XYZ" in row["preview"]
        assert row["match_count"] == 1
        assert row["preview"].startswith("...")

    def test_match_count_counts_occurrences(self):
        preview, count = _match_window("a foo b foo c foo", "foo", None)
        assert count == 3
        assert "foo" in preview

    def test_search_text_format(self, tmp_path, monkeypatch):
        import claude_jsonl_mcp.server as srv
        f = _write_session(tmp_path, [_assistant("alpha beta gamma")])
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: f)
        out = search_session(session_id="sess-1", query="beta", format="text")
        assert out["matches"][0]["text"] == "alpha beta gamma"


# --------------------------------------------------------- response budget

class TestResponseBudget:
    def test_budget_stops_page_with_stop_reason(self, tmp_path):
        # 10 records of ~2KB raw each; 5KB budget -> ~3 per page
        records = [_assistant("z" * 2000, minute=i) for i in range(10)]
        f = _write_session(tmp_path, records)
        page = read_page(f, response_byte_budget=5000, apply_message_cap=False)
        assert page.page_info.stop_reason == "response_budget"
        assert page.page_info.has_more is True
        assert 1 <= len(page.messages) < 10

    def test_budget_progress_guarantee(self, tmp_path):
        f = _write_session(tmp_path, [_assistant("z" * 9000)])
        page = read_page(f, response_byte_budget=100)
        assert len(page.messages) == 1  # always at least one

    def test_full_format_paginates_under_budget_via_tool(self, tmp_path, monkeypatch):
        import claude_jsonl_mcp.server as srv
        records = [_assistant("z" * 3000, minute=i) for i in range(20)]
        f = _write_session(tmp_path, records)
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: f)
        out = query_session(session_id="sess-1", format="full", max_response_bytes=10000)
        assert out["page_info"]["stop_reason"] == "response_budget"
        assert out["page_info"]["has_more"] is True
        # summary format is NOT budgeted (rows are tiny already)
        out2 = query_session(session_id="sess-1", format="summary", max_response_bytes=10000)
        assert out2["page_info"]["stop_reason"] in ("eof", "limit", "scan_cap")

    def test_stop_reason_eof_when_done(self, tmp_path):
        f = _write_session(tmp_path, [_assistant("small")])
        page = read_page(f)
        assert page.page_info.stop_reason == "eof"
        assert page.page_info.has_more is False


# ------------------------------------------------- whole-record message cap

class TestWholeRecordCap:
    def test_cap_fires_on_message_content_records(self):
        # v0.3 bug: payload at message.content was never measured.
        rec = _assistant("q" * 100_000)
        capped = _maybe_truncate_content(rec, 64 * 1024)
        assert capped["content"]["_truncated"] is True
        assert capped["content"]["_original_bytes"] > 64 * 1024
        assert "message" not in capped  # bulk carrier dropped
        assert capped["type"] == "assistant"  # scalars preserved

    def test_cap_noop_under_limit(self):
        rec = _assistant("small")
        assert _maybe_truncate_content(rec, 64 * 1024) is rec


# -------------------------------------------------------- facet type filter

class TestFacetTypeFilter:
    def test_assistant_filter_includes_mixed_prose_tool_record(self, tmp_path, monkeypatch):
        import claude_jsonl_mcp.server as srv
        mixed = _assistant("I'll read the file now.",
                           tool_use={"name": "Read", "input": {"file_path": "/x"}})
        f = _write_session(tmp_path, [mixed, _tool_result("data", minute=1)])
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: f)
        out = query_session(session_id="sess-1", message_types=["assistant"], format="text")
        assert len(out["messages"]) == 1
        assert "I'll read the file now." in out["messages"][0]["text"]

    def test_user_filter_still_excludes_tool_results(self, tmp_path, monkeypatch):
        import claude_jsonl_mcp.server as srv
        f = _write_session(tmp_path, [_user("hi"), _tool_result("output", minute=1)])
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: f)
        out = query_session(session_id="sess-1", message_types=["user"], format="text")
        assert len(out["messages"]) == 1
        assert out["messages"][0]["text"] == "hi"


# --------------------------------------------------------- timestamp honesty

class TestTimestampHonesty:
    def test_missing_timestamp_renders_null_not_now(self, tmp_path, monkeypatch):
        import claude_jsonl_mcp.server as srv
        rec = {"type": "assistant", "sessionId": "sess-1",
               "message": {"role": "assistant", "content": [{"type": "text", "text": "no ts"}]}}
        f = _write_session(tmp_path, [rec])
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: f)
        out = query_session(session_id="sess-1", format="summary")
        row = out["messages"][0]
        assert row["ago"] is None
        assert row["timestamp"] is None


# ------------------------------------------------------------- since_cursor

class TestSinceCursorWait:
    def test_since_cursor_completes_on_growth(self, tmp_path, monkeypatch):
        import claude_jsonl_mcp.server as srv
        f = _write_session(tmp_path, [_user("start")])
        initial_size = f.stat().st_size
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: f)

        def _append_later():
            time.sleep(0.3)
            with open(f, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(_assistant("grew", minute=1)) + "\n")

        t = threading.Thread(target=_append_later)
        t.start()
        result = asyncio.run(wait_for_activity_tool(
            session_id="sess-1", timeout_seconds=5.0,
            poll_interval=0.1, since_cursor=initial_size,
        ))
        t.join()
        assert result["status"] == "active"
        assert result["new_messages"] == 1
        assert result["cursor"] > initial_size

    def test_since_cursor_timeout(self, tmp_path, monkeypatch):
        import claude_jsonl_mcp.server as srv
        f = _write_session(tmp_path, [_user("static")])
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: f)
        result = asyncio.run(wait_for_activity_tool(
            session_id="sess-1", timeout_seconds=0.3,
            poll_interval=0.1, since_cursor=f.stat().st_size,
        ))
        assert result["status"] == "timeout"
        assert result["new_messages"] == 0


# --------------------------------------------------------- prompts trunc meta

class TestUserPromptsTruncMeta:
    def test_prompt_truncation_meta_and_hint(self, tmp_path, monkeypatch):
        import claude_jsonl_mcp.server as srv
        f = _write_session(tmp_path, [_user("p" * 900)])
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: f)
        out = get_user_prompts(session_id="sess-1", max_chars=100)
        row = out["prompts"][0]
        assert row["text_truncated"] is True
        assert row["full_chars"] == 900
        assert "hint" in out
