"""session_timeline tests (issue #10): boundary rows copied from
harness-written records, opt-in usage rows, pagination and the response
byte bound.

Fixture record shapes follow real transcripts (CLI 2.1.296-2.1.299):
compact_boundary from homelab-proxmox 034f04c4 @1628288, SessionStart:clear
from claude-jsonl-mcp 3e2a261f @924, SessionStart:resume from
claude-code-tooling d52fbabb @1180346.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import claude_jsonl_mcp.server as srv
from claude_jsonl_mcp.server import session_timeline as session_timeline_tool

session_timeline = session_timeline_tool.fn


def _ts(second: int) -> str:
    return f"2026-10-14T06:{second // 60:02d}:{second % 60:02d}.000Z"


def _compact(second: int, trigger: str = "auto", pre: int = 220065, post: int = 10399) -> dict:
    return {
        "parentUuid": None,
        "logicalParentUuid": "c1aeb7c0",
        "type": "system",
        "subtype": "compact_boundary",
        "content": "Conversation compacted",
        "timestamp": _ts(second),
        "level": "info",
        "compactMetadata": {
            "trigger": trigger,
            "preTokens": pre,
            "postTokens": post,
            "cumulativeDroppedTokens": pre - post,
            "durationMs": 131366,
            "preservedMessages": {"uuids": ["u%d" % i for i in range(40)]},
        },
        "sessionId": "sess-1",
    }


def _session_start(second: int, source: str, tool_use_id: str, att_type: str = "hook_success") -> dict:
    return {
        "type": "attachment",
        "timestamp": _ts(second),
        "sessionId": "sess-1",
        "attachment": {
            "type": att_type,
            "hookName": f"SessionStart:{source}",
            "toolUseID": tool_use_id,
            "hookEvent": "SessionStart",
            "content": "SESSION_PWD=/c/x\n",
        },
    }


def _assistant(second: int, msg_id: str, block: str = "text", out: int = 9) -> dict:
    return {
        "type": "assistant",
        "timestamp": _ts(second),
        "sessionId": "sess-1",
        "message": {
            "id": msg_id,
            "model": "claude-opus-5-5",
            "role": "assistant",
            "content": [{"type": block, "text": "x" * 200}],
            "usage": {
                "input_tokens": 2,
                "cache_creation_input_tokens": 298,
                "cache_read_input_tokens": 201541,
                "output_tokens": out,
                "server_tool_use": {"web_search_requests": 0},
                "service_tier": "standard",
            },
        },
    }


def _user(second: int, text: str) -> dict:
    return {
        "type": "user",
        "timestamp": _ts(second),
        "sessionId": "sess-1",
        "message": {"role": "user", "content": text},
    }


def _write(tmp_path: Path, records: list[dict]) -> tuple[Path, list[int]]:
    """Write records; return the file and each record's byte offset."""
    f = tmp_path / "s.jsonl"
    offsets = []
    pos = 0
    with open(f, "wb") as fh:
        for r in records:
            line = (json.dumps(r) + "\n").encode("utf-8")
            offsets.append(pos)
            fh.write(line)
            pos += len(line)
    return f, offsets


@pytest.fixture
def session(tmp_path, monkeypatch):
    def make(records):
        f, offsets = _write(tmp_path, records)
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        return offsets
    return make


def _all_pages(**kwargs) -> tuple[list[dict], list[dict]]:
    rows, pages = [], []
    cursor = snap = None
    while True:
        r = session_timeline("sess-1", cursor=cursor, snapshot_at=snap, **kwargs)
        pages.append(r)
        rows.extend(r["timeline"])
        pi = r["page_info"]
        snap = pi["snapshot_at"]
        if not pi["has_more"]:
            return rows, pages
        cursor = pi["next_cursor"]


class TestBoundaryRows:
    def test_compaction_row_copies_trigger_and_token_counts(self, session):
        offs = session([_user(0, "hi"), _assistant(1, "m1"), _compact(2), _user(3, "after")])
        r = session_timeline("sess-1")
        assert r["timeline"] == [{
            "kind": "compaction",
            "timestamp": _ts(2),
            "offset": offs[2],
            "trigger": "auto",
            "preTokens": 220065,
            "postTokens": 10399,
        }]
        assert r["page_info"]["stop_reason"] == "eof"
        assert r["page_info"]["has_more"] is False

    def test_clear_and_resume_rows_from_session_start_attachments(self, session):
        offs = session([
            _session_start(0, "clear", "tu-a"),
            _user(1, "go"),
            _assistant(2, "m1"),
            _session_start(3, "resume", "tu-b", att_type="hook_cancelled"),
            _user(4, "again"),
        ])
        rows = session_timeline("sess-1")["timeline"]
        assert rows == [
            {"kind": "clear", "timestamp": _ts(0), "offset": offs[0], "hook_name": "SessionStart:clear"},
            {"kind": "resume", "timestamp": _ts(3), "offset": offs[3], "hook_name": "SessionStart:resume"},
        ]

    def test_startup_and_compact_session_starts_are_not_rows(self, session):
        offs = session([
            _session_start(0, "startup", "tu-a"),
            _compact(5),
            _session_start(6, "compact", "tu-b"),
            {"type": "system", "subtype": "informational", "timestamp": _ts(7),
             "content": "Compacted while idle, before the prompt cache expired"},
        ])
        rows = session_timeline("sess-1")["timeline"]
        assert [(r["kind"], r["offset"]) for r in rows] == [("compaction", offs[1])]

    def test_one_session_start_event_with_several_hooks_is_one_row(self, session):
        session([
            _session_start(0, "resume", "tu-same"),
            _session_start(0, "resume", "tu-same", att_type="hook_cancelled"),
            _session_start(0, "resume", "tu-same", att_type="hook_cancelled"),
        ])
        rows = session_timeline("sess-1")["timeline"]
        assert [r["kind"] for r in rows] == ["resume"]

    def test_default_has_no_usage_rows(self, session):
        session([_assistant(0, "m1"), _assistant(1, "m2"), _compact(2)])
        assert [r["kind"] for r in session_timeline("sess-1")["timeline"]] == ["compaction"]

    def test_missing_compact_metadata_is_not_invented(self, session):
        rec = _compact(0)
        del rec["compactMetadata"]
        offs = session([rec])
        assert session_timeline("sess-1")["timeline"] == [
            {"kind": "compaction", "timestamp": _ts(0), "offset": offs[0]}
        ]


class TestUsageRows:
    def test_one_row_per_assistant_message(self, session):
        offs = session([
            _user(0, "q"),
            _assistant(1, "m1", "thinking"),
            _assistant(1, "m1", "text"),
            _assistant(1, "m1", "tool_use"),
            _user(2, "tool result"),
            _assistant(3, "m2", out=40),
        ])
        rows = session_timeline("sess-1", include_usage=True)["timeline"]
        assert rows == [
            {"kind": "usage", "timestamp": _ts(1), "offset": offs[1], "message_id": "m1",
             "model": "claude-opus-5-5", "input_tokens": 2, "cache_creation_input_tokens": 298,
             "cache_read_input_tokens": 201541, "output_tokens": 9},
            {"kind": "usage", "timestamp": _ts(3), "offset": offs[5], "message_id": "m2",
             "model": "claude-opus-5-5", "input_tokens": 2, "cache_creation_input_tokens": 298,
             "cache_read_input_tokens": 201541, "output_tokens": 40},
        ]

    def test_usage_and_boundaries_interleave_in_file_order(self, session):
        session([_assistant(0, "m1"), _compact(1), _session_start(2, "resume", "t"), _assistant(3, "m2")])
        rows = session_timeline("sess-1", include_usage=True)["timeline"]
        assert [r["kind"] for r in rows] == ["usage", "compaction", "resume", "usage"]


class TestPagination:
    def test_limit_one_pages_without_duplicating_a_split_message(self, session):
        session([
            _assistant(0, "m1", "thinking"), _assistant(0, "m1", "text"), _assistant(0, "m1", "tool_use"),
            _compact(1),
            _assistant(2, "m2", "thinking"), _assistant(2, "m2", "text"),
            _session_start(3, "resume", "tu-x"), _session_start(3, "resume", "tu-x"),
            _assistant(4, "m3"),
        ])
        whole = session_timeline("sess-1", include_usage=True)["timeline"]
        paged, pages = _all_pages(include_usage=True, limit=1)
        assert paged == whole
        assert [r["kind"] for r in paged] == ["usage", "compaction", "usage", "resume", "usage"]
        assert all(p["page_info"]["stop_reason"] == "limit" for p in pages[:-1])
        assert pages[-1]["page_info"]["stop_reason"] == "eof"

    def test_snapshot_excludes_records_appended_mid_traversal(self, session, tmp_path):
        session([_compact(0), _compact(1)])
        first = session_timeline("sess-1", limit=1)
        with open(tmp_path / "s.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(_compact(2)) + "\n")
        pi = first["page_info"]
        second = session_timeline("sess-1", cursor=pi["next_cursor"], snapshot_at=pi["snapshot_at"])
        assert len(first["timeline"]) + len(second["timeline"]) == 2
        live = session_timeline("sess-1", mode="live")
        assert len(live["timeline"]) == 3


class TestResponseBound:
    @pytest.mark.parametrize("budget", [2048, 4096, 65536])
    def test_every_page_stays_under_max_response_bytes(self, session, budget):
        records = []
        for i in range(600):
            records.append(_assistant(i, f"msg-{i}", "thinking"))
            records.append(_assistant(i, f"msg-{i}", "text"))
            if i % 100 == 0:
                records.append(_compact(i))
        session(records)
        rows, pages = _all_pages(include_usage=True, limit=10_000, max_response_bytes=budget)
        for p in pages:
            assert len(json.dumps(p)) <= budget
        assert len([r for r in rows if r["kind"] == "usage"]) == 600
        assert len([r for r in rows if r["kind"] == "compaction"]) == 6
        assert len({r["offset"] for r in rows}) == len(rows)
        assert any(p["page_info"]["stop_reason"] == "response_budget" for p in pages)

    def test_boundaries_only_large_session_is_one_small_page(self, session):
        records = []
        for i in range(2000):
            records.append(_user(i, "y" * 500))
            records.append(_assistant(i, f"m{i}"))
        records.insert(1500, _compact(1500))
        session(records)
        r = session_timeline("sess-1")
        assert [x["kind"] for x in r["timeline"]] == ["compaction"]
        assert r["page_info"]["stop_reason"] == "eof"
        assert len(json.dumps(r)) < 2048


class TestValidation:
    def test_rejects_bad_arguments(self, session):
        session([_compact(0)])
        with pytest.raises(ValueError):
            session_timeline("")
        with pytest.raises(ValueError):
            session_timeline("sess-1", mode="tail")
        with pytest.raises(ValueError):
            session_timeline("sess-1", limit=0)
        with pytest.raises(ValueError):
            session_timeline("sess-1", max_response_bytes=2047)

    def test_missing_session_raises(self, monkeypatch):
        monkeypatch.setattr(srv, "find_session_file", lambda sid: None)
        with pytest.raises(FileNotFoundError):
            session_timeline("nope")
