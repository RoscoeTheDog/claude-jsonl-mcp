"""search_session coverage fields and count_only mode (issue #8).

A page that stopped early must say so (scanned_bytes / total_bytes /
complete), "no matches" is stated only for a complete scan, and
count_only returns numbers and locators -- never content.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from claude_jsonl_mcp.server import search_session as search_session_tool

search_session = search_session_tool.fn


def _ts(minute: int) -> str:
    base = datetime(2026, 2, 6, 10, 0, 0, tzinfo=timezone.utc)
    return (base + timedelta(minutes=minute)).isoformat()


def _assistant(text: str, minute: int) -> dict:
    return {
        "type": "assistant",
        "timestamp": _ts(minute),
        "sessionId": "sess-1",
        "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
    }


def _user(text: str, minute: int) -> dict:
    return {
        "type": "user",
        "timestamp": _ts(minute),
        "sessionId": "sess-1",
        "message": {"role": "user", "content": text},
    }


def _big_session(tmp_path: Path, n: int = 40, every: int = 3) -> tuple[Path, int, dict]:
    """n records of ~4 KB; every `every`-th one holds the needle.

    Large enough that a content page stops at scan_cap (32 KB) long
    before EOF. Returns (path, expected_matches, expected_by_type).
    """
    f = tmp_path / "s.jsonl"
    expected = 0
    by_type: dict = {}
    with open(f, "w", encoding="utf-8") as fh:
        for i in range(n):
            hit = i % every == 0
            body = ("filler " * 600) + (f" NEEDLE-{i} SECRET-BODY-{i}" if hit else "")
            rec = _user(body, i) if i % 2 else _assistant(body, i)
            if hit:
                expected += 1
                by_type[rec["type"]] = by_type.get(rec["type"], 0) + 1
            fh.write(json.dumps(rec) + "\n")
    return f, expected, by_type


@pytest.fixture
def patched(monkeypatch):
    import claude_jsonl_mcp.server as srv

    def _use(f: Path):
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: f)
        return f

    return _use


# ------------------------------------------------------------ content pages


class TestCoverageOnContentPages:
    def test_early_stop_is_reported_as_incomplete(self, tmp_path, patched):
        f, _, _ = _big_session(tmp_path)
        patched(f)
        size = f.stat().st_size
        out = search_session(session_id="sess-1", query="needle")
        pi = out["page_info"]
        assert pi["stop_reason"] == "scan_cap"
        assert out["complete"] is False
        assert out["total_bytes"] == size
        assert out["scanned_bytes"] == pi["cursor_end"]
        assert 0 < out["scanned_bytes"] < size
        assert "note" not in out  # matches present: page_info carries the cursor

    def test_paging_to_the_end_reaches_complete(self, tmp_path, patched):
        f, expected, _ = _big_session(tmp_path)
        patched(f)
        size = f.stat().st_size
        cur = snap = None
        seen = 0
        pages = 0
        while True:
            out = search_session(session_id="sess-1", query="needle",
                                 cursor=cur, snapshot_at=snap)
            pages += 1
            seen += len(out["matches"])
            assert out["total_bytes"] == size
            if out["complete"]:
                assert out["scanned_bytes"] == size
                assert out["page_info"]["has_more"] is False
                break
            assert out["scanned_bytes"] < size
            cur = out["page_info"]["next_cursor"]
            snap = out["page_info"]["snapshot_at"]
        assert pages > 1
        assert seen == expected

    def test_no_matches_only_when_complete_from_start(self, tmp_path, patched):
        f, _, _ = _big_session(tmp_path)
        patched(f)
        out = search_session(session_id="sess-1", query="absent-token-zzz")
        assert out["matches"] == []
        assert out["complete"] is True
        assert out["note"] == "no matches"

    def test_resumed_empty_page_does_not_claim_whole_file(self, tmp_path, patched):
        f, _, _ = _big_session(tmp_path)
        patched(f)
        mid = f.stat().st_size // 2
        # Land the cursor on a record boundary.
        with open(f, "rb") as fh:
            fh.seek(mid)
            fh.readline()
            cur = fh.tell()
        out = search_session(session_id="sess-1", query="absent-token-zzz", cursor=cur)
        assert out["complete"] is True
        assert out["note"] != "no matches"
        assert str(cur) in out["note"]

    def test_live_mode_coverage(self, tmp_path, patched):
        f = tmp_path / "s.jsonl"
        f.write_text(json.dumps(_assistant("alpha beta", 0)) + "\n", encoding="utf-8")
        patched(f)
        out = search_session(session_id="sess-1", query="beta", mode="live")
        assert out["complete"] is True
        assert out["total_bytes"] == f.stat().st_size
        assert out["scanned_bytes"] == out["total_bytes"]

    def test_content_page_shape_unchanged(self, tmp_path, patched):
        f, _, _ = _big_session(tmp_path)
        patched(f)
        out = search_session(session_id="sess-1", query="needle", limit=1, format="text")
        assert len(out["matches"]) == 1
        assert out["page_info"]["stop_reason"] == "limit"
        assert set(out["matches"][0]) >= {"match_cursor", "type", "text"}
        assert "total_matches" not in out


# --------------------------------------------------------------- count_only


class TestCountOnly:
    def test_counts_whole_file_without_content(self, tmp_path, patched):
        f, expected, by_type = _big_session(tmp_path)
        patched(f)
        out = search_session(session_id="sess-1", query="needle", count_only=True)
        assert out["total_matches"] == expected
        assert out["by_type"] == by_type
        assert out["complete"] is True
        assert out["scanned_bytes"] == out["total_bytes"] == f.stat().st_size
        assert "matches" not in out
        dumped = json.dumps(out)
        assert "SECRET-BODY" not in dumped
        assert "filler" not in dumped
        assert out["page_info"]["page_messages"] == 0

    def test_count_agrees_with_content_paging(self, tmp_path, patched):
        f, _, _ = _big_session(tmp_path, n=60, every=4)
        patched(f)
        counted = search_session(session_id="sess-1", query=r"NEEDLE-\d+", regex=True,
                                 count_only=True)
        cur = snap = None
        paged = 0
        while True:
            out = search_session(session_id="sess-1", query=r"NEEDLE-\d+", regex=True,
                                 format="compact", cursor=cur, snapshot_at=snap)
            paged += len(out["matches"])
            if out["complete"]:
                break
            cur = out["page_info"]["next_cursor"]
            snap = out["page_info"]["snapshot_at"]
        assert counted["total_matches"] == paged

    def test_message_types_filter_applies(self, tmp_path, patched):
        f, _, by_type = _big_session(tmp_path)
        patched(f)
        out = search_session(session_id="sess-1", query="needle", count_only=True,
                             message_types=["user"])
        assert out["by_type"] == {"user": by_type["user"]}
        assert out["total_matches"] == by_type["user"]

    def test_time_budget_stops_and_cursor_resumes(self, tmp_path, patched):
        f, expected, by_type = _big_session(tmp_path)
        patched(f)
        size = f.stat().st_size
        cur = snap = None
        total = 0
        summed: dict = {}
        calls = 0
        last_scanned = 0
        while True:
            out = search_session(session_id="sess-1", query="needle", count_only=True,
                                 max_seconds=0, cursor=cur, snapshot_at=snap)
            calls += 1
            total += out["total_matches"]
            for k, v in out["by_type"].items():
                summed[k] = summed.get(k, 0) + v
            assert out["scanned_bytes"] > last_scanned  # progress every call
            last_scanned = out["scanned_bytes"]
            if out["complete"]:
                assert out["page_info"]["stop_reason"] == "eof"
                break
            assert out["page_info"]["stop_reason"] == "time_budget"
            assert out["total_bytes"] == size
            assert "resume with cursor=" in out["note"]
            cur = out["page_info"]["next_cursor"]
            snap = out["page_info"]["snapshot_at"]
            assert calls < 1000
        assert calls > 1
        assert total == expected
        assert summed == by_type

    def test_incomplete_zero_count_is_not_no_matches(self, tmp_path, patched):
        f, _, _ = _big_session(tmp_path)
        patched(f)
        out = search_session(session_id="sess-1", query="absent-token-zzz",
                             count_only=True, max_seconds=0)
        assert out["total_matches"] == 0
        assert out["complete"] is False
        assert out["note"].startswith("no matches in the scanned part")

    def test_complete_zero_count_says_no_matches(self, tmp_path, patched):
        f, _, _ = _big_session(tmp_path)
        patched(f)
        out = search_session(session_id="sess-1", query="absent-token-zzz", count_only=True)
        assert out["total_matches"] == 0
        assert out["complete"] is True
        assert out["note"] == "no matches"

    def test_count_response_stays_small(self, tmp_path, patched):
        # Every record matches: the count response must not grow with them.
        f = tmp_path / "s.jsonl"
        with open(f, "w", encoding="utf-8") as fh:
            for i in range(500):
                fh.write(json.dumps(_assistant(("x" * 2000) + " hit", i)) + "\n")
        patched(f)
        out = search_session(session_id="sess-1", query="hit", count_only=True,
                             max_response_bytes=4096)
        assert out["total_matches"] == 500
        assert len(json.dumps(out)) < 4096
