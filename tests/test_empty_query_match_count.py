"""An empty query matches no text, so a hit carries no match_count.

`"x".count("")` is len("x") + 1, and an empty regex `findall`s the same, so
before this fix an empty-query hit (a type-only search, or a tool-call
filter used alone) reported match_count = len(searchable text) + 1, a number
that looks like a real count and is not one. The tool-call path already
dropped the key when no query was given; plain record hits now do the same.
"""

from __future__ import annotations

import json
import os
import time

import pytest

import claude_jsonl_mcp.tools as srv

search_session = srv.search_session.fn
search_sessions = srv.search_sessions.fn


def _user(text: str) -> dict:
    return {"type": "user", "timestamp": "2026-10-01T10:00:00Z", "cwd": "C:\\work\\a",
            "sessionId": "s1", "message": {"role": "user", "content": text}}


def _assistant(text: str) -> dict:
    return {"type": "assistant", "timestamp": "2026-10-01T10:00:01Z", "sessionId": "s1",
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


@pytest.fixture
def session(tmp_path, monkeypatch):
    root = tmp_path / "projects"
    d = root / "C--work-a"
    d.mkdir(parents=True)
    p = d / "s1.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in [
        _user("hello world, hello again"),
        _assistant("a reply with no greeting"),
    ]), encoding="utf-8")
    now = time.time()
    os.utime(p, (now, now))
    monkeypatch.setattr(srv, "get_claude_projects_dir", lambda: root)
    monkeypatch.setattr(srv, "find_session_file", lambda sid: p if sid == "s1" else None)
    monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: p)
    return p


@pytest.mark.parametrize("regex", [False, True])
def test_search_session_empty_query_hit_has_no_match_count(session, regex):
    out = search_session(session_id="s1", query="", regex=regex, message_types=["user"])
    hits = out["matches"]
    assert len(hits) == 1
    assert "match_count" not in hits[0]
    assert hits[0]["preview"].startswith("hello world")


@pytest.mark.parametrize("regex", [False, True])
def test_search_sessions_empty_query_hit_has_no_match_count(session, regex):
    out = search_sessions(query="", regex=regex, message_types=["user"])
    hits = [m for g in out["sessions"] for m in g["matches"]]
    assert len(hits) == 1
    assert "match_count" not in hits[0]
    assert hits[0]["preview"].startswith("hello world")


def test_a_real_query_still_counts_its_occurrences(session):
    hit = search_session(session_id="s1", query="hello")["matches"][0]
    assert hit["match_count"] == 2
    hit = search_session(session_id="s1", query="hel+o", regex=True)["matches"][0]
    assert hit["match_count"] == 2
    cross = search_sessions(query="hello")
    assert [m["match_count"] for g in cross["sessions"] for m in g["matches"]] == [2]


def test_match_window_reports_none_for_an_empty_query():
    assert srv._match_window("abc", "", None) == ("abc", None)
    import re
    assert srv._match_window("abc", "", re.compile("", re.IGNORECASE)) == ("abc", None)
