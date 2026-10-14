"""get_user_prompts returns the messages an owner typed mid-turn, and labels
every prompt with its kind (GitHub issue #5).

A message typed while a turn is running is recorded as a `queued_command`
attachment (text in `attachment.prompt`), not as a `user` record. Shapes
mirror real Claude Code transcripts (CLI 2.1.28x-2.1.300).
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import claude_jsonl_mcp.tools as srv

get_user_prompts = srv.get_user_prompts.fn
query_session = srv.query_session.fn


def _ts(minute: int) -> str:
    base = datetime(2026, 10, 12, 8, 0, 0, tzinfo=timezone.utc)
    return (base + timedelta(minutes=minute)).isoformat()


def _user(text: str, minute: int, **extra) -> dict:
    rec = {"type": "user", "timestamp": _ts(minute), "sessionId": "sess-1",
           "message": {"role": "user", "content": text}}
    rec.update(extra)
    return rec


def _assistant(text: str, minute: int) -> dict:
    return {"type": "assistant", "timestamp": _ts(minute), "sessionId": "sess-1",
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def _tool_result(minute: int) -> dict:
    return {"type": "user", "timestamp": _ts(minute), "sessionId": "sess-1",
            "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "tu_1", "content": "ok"}]}}


def _queued(prompt: str, minute: int, mode: str = "prompt", origin: dict | None = None,
            **extra) -> dict:
    att = {"type": "queued_command", "prompt": prompt, "commandMode": mode}
    if origin is not None:
        att["origin"] = origin
    att.update(extra)
    return {"type": "attachment", "timestamp": _ts(minute), "sessionId": "sess-1",
            "attachment": att}


def _mid_turn(prompt: str, minute: int) -> dict:
    return _queued(prompt, minute, origin={"kind": "human"})


@pytest.fixture
def session(tmp_path, monkeypatch):
    """Write records to a JSONL file and point the tools at it."""
    def _make(records: list[dict]) -> Path:
        f = tmp_path / "s.jsonl"
        with open(f, "w", encoding="utf-8") as fh:
            for r in records:
                fh.write(json.dumps(r) + "\n")
        monkeypatch.setattr(srv, "find_session_file", lambda sid: f)
        monkeypatch.setattr(srv, "get_session_file_path", lambda sid, pp=None: f)
        return f
    return _make


def _mixed() -> list[dict]:
    return [
        _user("<local-command-caveat>Caveat: run locally</local-command-caveat>", 0, isMeta=True),
        _user("<command-name>/clear</command-name>\n<command-message>clear</command-message>", 0),
        _user("fix the parser", 1, origin={"kind": "human"}),
        _assistant("on it", 2),
        _tool_result(3),
        _mid_turn("also check the log", 4),
        _queued("<task-notification><task-id>b1</task-id></task-notification>", 5,
                mode="task-notification", origin={"kind": "task-notification"}),
        _user("<task-notification><summary>done</summary></task-notification>", 6,
              origin={"kind": "task-notification"}),
        _user("thanks", 7),
    ]


# ------------------------------------------------- mid-turn messages come back

def test_mid_turn_message_returned_in_file_order(session):
    session(_mixed())
    out = get_user_prompts(session_id="sess-1", kinds=["human"])
    assert [p["text"] for p in out["prompts"]] == [
        "fix the parser", "also check the log", "thanks"]
    mid = out["prompts"][1]
    assert mid["kind"] == "human"
    assert mid["source"] == "mid-turn"
    assert "source" not in out["prompts"][0]
    assert mid["timestamp"] == _ts(4)
    cursors = [p["match_cursor"] for p in out["prompts"]]
    assert cursors == sorted(cursors) and len(set(cursors)) == 3


def test_mid_turn_match_cursor_reads_back_as_owner_words(session):
    session(_mixed())
    mid = get_user_prompts(session_id="sess-1", kinds=["human"])["prompts"][1]
    back = query_session(session_id="sess-1", cursor=mid["match_cursor"], limit=1,
                         format="text")
    row = back["messages"][0]
    assert row["match_cursor"] == mid["match_cursor"]
    assert row["text"] == "also check the log"
    assert row["attachment_type"] == "queued_command"


def test_text_tier_keeps_other_queued_commands_as_attachments(session):
    session(_mixed())
    rows = query_session(session_id="sess-1", format="text", limit=50)["messages"]
    queued = [r for r in rows if r.get("attachment_type") == "queued_command"]
    assert [r["text"] for r in queued] == [
        "also check the log",
        "[attachment:queued_command]\n"
        "prompt: <task-notification><task-id>b1</task-id></task-notification>",
    ]


# ------------------------------------------------------------- kind labels

def test_every_prompt_labelled_and_none_dropped_by_default(session):
    session(_mixed())
    out = get_user_prompts(session_id="sess-1")
    assert [(p["kind"], p.get("source")) for p in out["prompts"]] == [
        ("slash_command", None),
        ("slash_command", None),
        ("human", None),
        ("human", "mid-turn"),
        ("queued", "mid-turn"),
        ("harness_notification", None),
        ("human", None),
    ]


def test_kinds_filter_returns_only_those_kinds(session):
    session(_mixed())
    out = get_user_prompts(session_id="sess-1", kinds=["slash_command", "queued"])
    assert [p["kind"] for p in out["prompts"]] == ["slash_command", "slash_command", "queued"]


@pytest.mark.parametrize("record, kind", [
    (_user("<command-message>adopt</command-message>\n<command-name>/adopt</command-name>", 0,
           origin={"kind": "human"}), "slash_command"),
    (_user("<local-command-stdout>Login successful</local-command-stdout>", 0), "slash_command"),
    (_user("<system-reminder>ctx</system-reminder>", 0), "harness_notification"),
    (_user("# /context:GET_HANDOFF expanded skill body", 0, isMeta=True), "harness_notification"),
    (_user("relayed", 0, origin={"kind": "peer"}), "harness_notification"),
    (_user('<pasted_content id="c1">log</pasted_content>', 0, origin={"kind": "human"}), "human"),
    (_user("subagent dispatch prompt", 0), "human"),
    (_queued("peer note", 0, origin={"kind": "peer"}, isMeta=True), "queued"),
    (_queued("no origin", 0), "queued"),
    (_tool_result(0), None),
    (_assistant("hi", 0), None),
])
def test_prompt_kind_from_structural_markers(record, kind):
    assert srv._prompt_kind(record) == kind


def test_invalid_kinds_rejected(session):
    session(_mixed())
    with pytest.raises(ValueError, match="Invalid kinds"):
        get_user_prompts(session_id="sess-1", kinds=["owner"])
    with pytest.raises(ValueError, match="Invalid kinds"):
        get_user_prompts(session_id="sess-1", kinds=[])


def test_first_prompt_helper_still_ignores_mid_turn_messages():
    # list_sessions(first_prompt=) uses _is_human_prompt; a session's first
    # prompt cannot be a mid-turn message, so it stays unaffected.
    assert srv._is_human_prompt(_mid_turn("also check the log", 0)) is False
    assert srv._is_human_prompt(_user("fix the parser", 0)) is True


# ------------------------------------------- bounds and pagination unchanged

def test_mid_turn_prompt_bounded_and_paginated(session):
    big = "x" * 20000
    records = []
    for i in range(30):
        records.append(_user(f"typed {i} " + big, i))
        records.append(_mid_turn(f"mid {i} " + big, i))
    session(records)

    seen, cursor, pages = [], None, 0
    while True:
        out = get_user_prompts(session_id="sess-1", cursor=cursor, limit=7, max_chars=40)
        pages += 1
        assert len(out["prompts"]) <= 7
        assert len(json.dumps(out)) < 65536
        for p in out["prompts"]:
            assert len(p["text"]) <= 43
            assert p["text_truncated"] is True and p["full_chars"] > 20000
        seen.extend(out["prompts"])
        if not out["page_info"]["has_more"]:
            break
        cursor = out["page_info"]["next_cursor"]
    assert pages > 1
    assert len(seen) == 60
    assert [p.get("source") for p in seen[:2]] == [None, "mid-turn"]
    assert len({p["match_cursor"] for p in seen}) == 60
