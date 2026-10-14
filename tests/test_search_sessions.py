"""search_sessions: one call that searches across sessions (issue #7).

Pins the contract: list_sessions order and filters, the same match rule as
search_session (a cross-session count equals the sum of per-session counts),
coverage that says "no matches" only for a complete walk, a cursor that
resumes inside a session at the byte it stopped, and every page under
max_response_bytes.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

import claude_jsonl_mcp.tools as srv


def _tool(name: str):
    obj = getattr(srv, name, None)
    assert obj is not None, f"claude_jsonl_mcp.tools has no {name}"
    return getattr(obj, "fn", obj)


def search_sessions(**kw):
    return _tool("search_sessions")(**kw)


def search_session(**kw):
    return _tool("search_session")(**kw)


def _user(text: str, ts: str = "2026-10-01T10:00:00Z") -> dict:
    return {"type": "user", "timestamp": ts, "cwd": "C:\\work\\a", "sessionId": "x",
            "message": {"role": "user", "content": text}}


def _assistant(text: str, ts: str = "2026-10-01T10:00:01Z") -> dict:
    return {"type": "assistant", "timestamp": ts, "sessionId": "x",
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def _hook(stdout: str, exit_code: int = 1) -> dict:
    return {"type": "attachment", "timestamp": "2026-10-01T10:00:02Z", "sessionId": "x",
            "attachment": {"type": "hook_non_blocking_error", "hookName": "SessionStart:startup",
                           "hookEvent": "SessionStart", "stdout": stdout, "stderr": "",
                           "exitCode": exit_code}}


def _write(root: Path, enc: str, sid: str, records: list, age_s: float) -> Path:
    d = root / enc
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{sid}.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    mtime = time.time() - age_s
    os.utime(p, (mtime, mtime))
    return p


def _append(p: Path, records: list, age_s: float = 0.0) -> None:
    with open(p, "a", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r) + "\n")
    mtime = time.time() - age_s
    os.utime(p, (mtime, mtime))


@pytest.fixture
def projects(tmp_path, monkeypatch):
    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setattr(srv, "get_claude_projects_dir", lambda: root)
    monkeypatch.setattr(srv, "find_session_file",
                        lambda sid: next(iter(root.glob(f"*/{sid}.jsonl")), None))
    return root


@pytest.fixture
def three(projects):
    """Three sessions in two projects: s-new (newest) .. s-old (oldest)."""
    paths = {
        "s-new": _write(projects, "C--work-a", "s-new", [
            _user("first NEEDLE here"), _assistant("no hit"), _hook("NEEDLE from hook"),
        ], age_s=60),
        "s-mid": _write(projects, "C--work-b", "s-mid", [
            _assistant("nothing"), _user("needle again"), _assistant("needle and NEEDLE"),
        ], age_s=3600),
        "s-old": _write(projects, "C--work-a", "s-old", [
            _user("Needle one"), _assistant("filler"), _user("needle two"), _user("needle three"),
        ], age_s=7200),
    }
    return paths


def _walk(cursor=None, **kw) -> list[dict]:
    pages, cur = [], cursor
    for _ in range(10_000):
        out = search_sessions(cursor=cur, **kw)
        pages.append(out)
        if not out["page_info"]["has_more"]:
            return pages
        cur = out["page_info"]["next_cursor"]
    raise AssertionError("walk did not finish")


def _hits(pages) -> list[tuple[str, int]]:
    return [(g["session_id"], m["match_cursor"]) for p in pages for g in p["sessions"]
            for m in g["matches"]]


# ------------------------------------------------------------ content pages


class TestContentPages:
    def test_groups_by_session_in_list_sessions_order(self, three):
        out = search_sessions(query="needle")
        assert [g["session_id"] for g in out["sessions"]] == ["s-new", "s-mid", "s-old"]
        assert out["match_count"] == 2 + 2 + 3
        assert out["complete"] is True and "note" not in out
        g = out["sessions"][0]
        assert set(g) >= {"session_id", "project_path", "encoded_dir", "last_modified", "matches"}
        assert set(g["matches"][0]) >= {"match_cursor", "type", "preview", "match_count"}

    def test_match_cursor_locates_the_record(self, three):
        out = search_sessions(query="needle")
        for g in out["sessions"]:
            raw = three[g["session_id"]].read_bytes()
            for m in g["matches"]:
                line = raw[m["match_cursor"]:].split(b"\n", 1)[0]
                assert b"needle" in line.lower()

    def test_attachment_records_match(self, three):
        out = search_sessions(query="from hook")
        (g,) = out["sessions"]
        (m,) = g["matches"]
        assert m["type"] == "attachment"
        assert m["attachment_type"] == "hook_non_blocking_error"

    def test_paging_resumes_inside_a_session_exactly(self, three):
        whole = _hits([search_sessions(query="needle")])
        pages = _walk(query="needle", limit=1)
        assert len(pages) == len(whole)
        assert _hits(pages) == whole  # same hits, same order, none twice
        # A page stopped inside s-new; the next page continued in s-new.
        assert [g["session_id"] for g in pages[1]["sessions"]] == ["s-new"]
        assert pages[-1]["complete"] is True
        assert all(p["page_info"]["stop_reason"] == "limit" for p in pages[:-1])

    def test_every_page_stays_under_max_response_bytes(self, projects):
        big = "needle " + "x" * 3000
        for i in range(6):
            _write(projects, "C--work-a", f"s{i}", [_user(big) for _ in range(20)], age_s=60 + i)
        budget = 8192
        pages = _walk(query="needle", limit=1000, max_response_bytes=budget)
        assert len(pages) > 1
        for p in pages:
            assert len(json.dumps(p)) <= budget
        assert sum(p["match_count"] for p in pages) == 6 * 20
        assert pages[0]["page_info"]["stop_reason"] == "response_budget"

    def test_message_types_and_regex(self, three):
        out = search_sessions(query="needle", message_types=["assistant"])
        assert out["match_count"] == 1
        out = search_sessions(query=r"needle (two|three)", regex=True)
        assert out["match_count"] == 2


# --------------------------------------------------------------- count_only


class TestCountOnly:
    def test_count_equals_sum_of_search_session_counts(self, three):
        for kw in ({"query": "needle"}, {"query": "NEEDLE", "message_types": ["user"]},
                   {"query": r"need\w+", "regex": True}, {"query": "SessionStart"}):
            out = search_sessions(count_only=True, **kw)
            per = {sid: search_session(session_id=sid, count_only=True, **kw)["total_matches"]
                   for sid in three}
            assert out["total_matches"] == sum(per.values()), kw
            rows = {r["session_id"]: r["total_matches"] for r in out["sessions"]}
            assert rows == {sid: n for sid, n in per.items() if n}, kw

    def test_no_content_is_returned(self, three):
        out = search_sessions(query="needle", count_only=True)
        text = json.dumps(out)
        assert "preview" not in text
        assert all("matches" not in row for row in out["sessions"])
        assert "first NEEDLE here" not in text
        assert out["by_type"] == {"attachment": 1, "assistant": 1, "user": 5}

    def test_group_cap_sums_the_rest_in_other(self, three):
        out = search_sessions(query="needle", count_only=True, limit=1)
        assert len(out["sessions"]) == 1
        assert out["other"] == {"sessions": 2, "total_matches": 5}
        assert out["total_matches"] == 7

    @pytest.mark.parametrize("budget", [{"max_seconds": 0}, {"max_scan_bytes": 1}])
    def test_budget_stops_resume_and_add_up(self, three, budget):
        pages = _walk(query="needle", count_only=True, **budget)
        assert len(pages) > 3
        reason = "time_budget" if "max_seconds" in budget else "scan_cap"
        assert all(p["page_info"]["stop_reason"] == reason for p in pages[:-1])
        assert all(p["complete"] is False for p in pages[:-1])
        assert sum(p["total_matches"] for p in pages) == 7
        per: dict = {}
        for p in pages:
            for r in p["sessions"]:
                per[r["session_id"]] = per.get(r["session_id"], 0) + r["total_matches"]
        assert per == {"s-new": 2, "s-mid": 2, "s-old": 3}
        partial = [p for p in pages if "partial" in p.get("note", "")]
        assert partial  # a partial count says so


# ------------------------------------------------------------------ coverage


class TestCoverage:
    def test_no_matches_only_when_complete(self, three):
        out = search_sessions(query="absent-zzz")
        assert out["complete"] is True and out["note"] == "no matches"
        assert out["sessions_scanned"] == out["sessions_in_window"] == 3
        assert out["scanned_bytes"] == out["total_bytes"] == sum(
            p.stat().st_size for p in three.values())

        out = search_sessions(query="absent-zzz", max_scan_bytes=1)
        assert out["complete"] is False
        assert out["note"].startswith("no matches in the scanned part")
        assert out["scanned_bytes"] < out["total_bytes"]

    def test_window_and_filters_come_from_list_sessions(self, three, projects):
        _write(projects, "C--work-a", "s-ancient", [_user("needle")], age_s=30 * 86400)
        assert search_sessions(query="needle", days=7)["sessions_in_window"] == 3
        assert search_sessions(query="needle", days=60)["sessions_in_window"] == 4
        out = search_sessions(query="needle", project_filter="work-b")
        assert [g["session_id"] for g in out["sessions"]] == ["s-mid"]
        assert search_sessions(query="needle", cwd="work\\a")["sessions_in_window"] == 3
        assert search_sessions(query="needle", cwd="work\\zzz")["sessions_in_window"] == 0

    def test_empty_window(self, projects):
        out = search_sessions(query="x")
        assert out["complete"] is True and out["note"] == "no sessions in the window"


# --------------------------------------------------------------- the cursor


class TestCursor:
    def test_reordered_sessions_are_scanned_exactly_once(self, three):
        first = search_sessions(query="needle", limit=2)
        assert [g["session_id"] for g in first["sessions"]] == ["s-new"]
        assert first["sessions_scanned"] == 1
        # While the walk runs: the finished session grows, and the oldest
        # pending one becomes the newest.
        _append(three["s-new"], [_user("needle late, finished session")])
        _append(three["s-old"], [_user("needle late, pending session")])
        rest = _walk(query="needle", cursor=first["page_info"]["next_cursor"])
        ids = [g["session_id"] for p in rest for g in p["sessions"]]
        assert "s-new" not in ids
        assert sorted(set(ids)) == ["s-mid", "s-old"]
        hits = _hits([first] + rest)
        assert len(hits) == len(set(hits)) == 2 + 2 + 4

    def test_a_paused_session_keeps_its_ceiling(self, three):
        first = search_sessions(query="needle", limit=1)
        assert first["sessions"][0]["session_id"] == "s-new"
        _append(three["s-new"], [_user("needle written after the walk reached it")])
        rest = _walk(query="needle", cursor=first["page_info"]["next_cursor"])
        previews = [m["preview"] for p in rest for g in p["sessions"] for m in g["matches"]]
        assert not any("after the walk" in pv for pv in previews)

    def test_cursor_is_bound_to_its_search(self, three):
        cur = search_sessions(query="needle", limit=1)["page_info"]["next_cursor"]
        with pytest.raises(ValueError, match="different search"):
            search_sessions(query="other", cursor=cur)
        with pytest.raises(ValueError, match="Invalid cursor"):
            search_sessions(query="needle", cursor="ss1.bogus")
        with pytest.raises(ValueError, match="Invalid cursor"):
            search_sessions(query="needle", cursor=cur[:-3])

    def test_regex_guardrails(self, three):
        with pytest.raises(ValueError, match="too long"):
            search_sessions(query="a" * 513, regex=True)
        with pytest.raises(ValueError, match="Invalid regex"):
            search_sessions(query="(", regex=True)


def test_registered_as_an_mcp_tool():
    import asyncio

    async def _names():
        return set(await srv.mcp.get_tools())

    assert "search_sessions" in asyncio.run(_names())
