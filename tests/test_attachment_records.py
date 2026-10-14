"""Attachment records (hook results, reminders, queued commands) are a
message type of their own: classified, searchable, and rendered by the
text tier (GitHub issue #6).

Fixture shapes mirror real Claude Code transcripts (CLI 2.1.29x-2.1.300):
the attachment object sits under `attachment`, and the text the model saw
sits in a TOP-LEVEL `rendered` list beside it.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import claude_jsonl_mcp.server as srv
from claude_jsonl_mcp.activity_tracker import SessionActivityTracker
from claude_jsonl_mcp.session_reader import dict_to_parsed_message

query_session = srv.query_session.fn
search_session = srv.search_session.fn


def _ts(minute: int = 0) -> str:
    base = datetime(2026, 10, 12, 8, 0, 0, tzinfo=timezone.utc)
    return (base + timedelta(minutes=minute)).isoformat()


def _attachment(attachment: dict, minute: int = 0, rendered: list[str] | None = None) -> dict:
    rec = {
        "type": "attachment",
        "timestamp": _ts(minute),
        "sessionId": "sess-1",
        "attachment": attachment,
    }
    if rendered is not None:
        rec["rendered"] = [{"content": c} for c in rendered]
    return rec


def _hook_error(minute: int = 0, stdout: str = "SESSION_PWD=/c/repo\nGIT_REPO=true\n") -> dict:
    return _attachment({
        "type": "hook_non_blocking_error",
        "hookName": "SessionStart:compact",
        "toolUseID": "f9b253df",
        "hookEvent": "SessionStart",
        "stderr": "Failed with non-blocking status code: No stderr output",
        "stdout": stdout,
        "exitCode": 1,
        "command": "~/.claude/resources/claude-runtime/hooks/SessionStart.sh",
        "durationMs": 812,
    }, minute)


def _hook_success(minute: int = 0) -> dict:
    out = "SESSION_ID=abc\nTHREADS_STATE=clean\n"
    return _attachment({
        "type": "hook_success",
        "hookName": "SessionStart:startup",
        "toolUseID": "540a4a7a",
        "hookEvent": "SessionStart",
        "content": out,
        "stdout": out,
        "stderr": "",
        "exitCode": 0,
        "command": "~/.claude/resources/claude-runtime/hooks/SessionStart.sh",
        "durationMs": 900,
    }, minute)


def _tokens_reminder(minute: int = 0) -> dict:
    return _attachment(
        {"type": "total_tokens_reminder", "text": "<total_tokens>14448047 tokens left</total_tokens>"},
        minute,
        rendered=["<system-reminder>\n<total_tokens>14448047 tokens left</total_tokens>\n</system-reminder>"],
    )


def _additional_context(minute: int = 0) -> dict:
    return _attachment({
        "type": "hook_additional_context",
        "content": ["[Hook-injected context: INIT preflight notification]\ninit-status: not-yet-run"],
        "hookName": "UserPromptSubmit",
        "toolUseID": "hook-1",
        "hookEvent": "UserPromptSubmit",
    }, minute)


def _queued(prompt: str, minute: int = 0, mode: str = "prompt", origin: dict | None = None,
            **extra) -> dict:
    att = {"type": "queued_command", "prompt": prompt, "commandMode": mode}
    if origin is not None:
        att["origin"] = origin
    att.update(extra)
    return _attachment(att, minute)


def _user(text: str, minute: int = 0) -> dict:
    return {"type": "user", "timestamp": _ts(minute), "sessionId": "sess-1",
            "message": {"role": "user", "content": text}}


def _assistant(text: str, minute: int = 0, tool_use: bool = False) -> dict:
    content = [{"type": "text", "text": text}]
    if tool_use:
        content.append({"type": "tool_use", "id": "tu_1", "name": "Bash", "input": {"command": "ls"}})
    return {"type": "assistant", "timestamp": _ts(minute), "sessionId": "sess-1",
            "message": {"role": "assistant", "content": content}}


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


# ------------------------------------------------------------ classification

def test_attachment_record_classifies_as_attachment():
    msg = dict_to_parsed_message(_hook_error())
    assert msg.type.value == "attachment"


# ------------------------------------------------------------------- search

@pytest.mark.parametrize("query", [
    "hook_non_blocking_error",          # the attachment's own type
    "SessionStart:compact",             # hookName
    "GIT_REPO=true",                    # stdout
    "non-blocking status code",         # stderr
    "hooks/SessionStart.sh",            # command
])
def test_search_matches_hook_attachment_fields(session, query):
    session([_user("hello", 0), _hook_error(1)])
    out = search_session(session_id="sess-1", query=query, format="summary")
    assert len(out["matches"]) == 1, out
    row = out["matches"][0]
    assert row["type"] == "attachment"
    assert row["attachment_type"] == "hook_non_blocking_error"
    assert query.lower() in row["preview"].lower()


def test_search_regex_from_issue_matches(session):
    session([_hook_error(1)])
    out = search_session(session_id="sess-1",
                         query="PreCompact|PostCompact|hook_event_name|SessionStart:compact",
                         regex=True, format="compact")
    assert [m["attachment_type"] for m in out["matches"]] == ["hook_non_blocking_error"]


def test_search_matches_rendered_reminder_text(session):
    session([_tokens_reminder(0)])
    out = search_session(session_id="sess-1", query="<system-reminder>", format="compact")
    assert [m["attachment_type"] for m in out["matches"]] == ["total_tokens_reminder"]


def test_search_matches_list_content_and_queued_prompt(session):
    session([_additional_context(0), _queued("please also check the log", 1,
                                             origin={"kind": "human"})])
    a = search_session(session_id="sess-1", query="INIT preflight", format="compact")
    assert [m["attachment_type"] for m in a["matches"]] == ["hook_additional_context"]
    b = search_session(session_id="sess-1", query="check the log", format="compact")
    assert [m["attachment_type"] for m in b["matches"]] == ["queued_command"]


def test_search_does_not_match_non_text_fields(session):
    # toolUseID / durationMs are identifiers and numbers, not readable text.
    session([_hook_error(0)])
    out = search_session(session_id="sess-1", query="f9b253df", format="compact")
    assert out["matches"] == []


# ---------------------------------------------------------------- text tier

def test_text_tier_renders_hook_attachment(session):
    session([_hook_error(0)])
    out = query_session(session_id="sess-1", format="text")
    row = out["messages"][0]
    assert row["type"] == "attachment"
    assert row["attachment_type"] == "hook_non_blocking_error"
    text = row["text"]
    assert text.startswith("[attachment:hook_non_blocking_error exitCode=1]")
    assert "hookName: SessionStart:compact" in text
    assert "hookEvent: SessionStart" in text
    assert "stdout: SESSION_PWD=/c/repo" in text
    assert "stderr: Failed with non-blocking" in text
    assert "command: ~/.claude/resources/claude-runtime/hooks/SessionStart.sh" in text


def test_text_tier_renders_reminder_with_rendered_content(session):
    session([_tokens_reminder(0)])
    row = query_session(session_id="sess-1", format="text")["messages"][0]
    assert row["text"] == (
        "[attachment:total_tokens_reminder]\n"
        "text: <total_tokens>14448047 tokens left</total_tokens>\n"
        "rendered: <system-reminder>\n<total_tokens>14448047 tokens left</total_tokens>\n</system-reminder>"
    )


def test_text_tier_drops_exact_duplicate_fields(session):
    # hook_success stores the same output in `content` and `stdout`.
    session([_hook_success(0)])
    text = query_session(session_id="sess-1", format="text")["messages"][0]["text"]
    assert text.count("SESSION_ID=abc") == 1
    assert text.startswith("[attachment:hook_success exitCode=0]")


def test_summary_and_compact_rows_carry_attachment_type(session):
    session([_user("hi", 0), _tokens_reminder(1)])
    summary = query_session(session_id="sess-1", format="summary")["messages"]
    assert "attachment_type" not in summary[0]
    assert summary[1]["attachment_type"] == "total_tokens_reminder"
    assert "14448047 tokens left" in summary[1]["preview"]
    compact = query_session(session_id="sess-1", format="compact")["messages"]
    assert compact[1]["attachment_type"] == "total_tokens_reminder"


def test_text_tier_survives_malformed_attachment(session):
    session([{"type": "attachment", "timestamp": _ts(0), "sessionId": "sess-1",
              "attachment": "not-a-dict"}])
    row = query_session(session_id="sess-1", format="text")["messages"][0]
    assert row["type"] == "attachment"
    assert row["text"] == "[attachment:?]"


# ------------------------------------------------------------------ filters

def test_message_types_attachment_and_subtype_facet(session):
    session([_user("u", 0), _hook_error(1), _tokens_reminder(2), _hook_success(3)])
    all_att = query_session(session_id="sess-1", message_types=["attachment"], format="compact")
    assert [m["attachment_type"] for m in all_att["messages"]] == [
        "hook_non_blocking_error", "total_tokens_reminder", "hook_success"]
    one = query_session(session_id="sess-1", message_types=["attachment:hook_success"],
                        format="compact")
    assert [m["attachment_type"] for m in one["messages"]] == ["hook_success"]
    found = search_session(session_id="sess-1", query="SessionStart",
                           message_types=["attachment:hook_non_blocking_error"], format="compact")
    assert [m["attachment_type"] for m in found["matches"]] == ["hook_non_blocking_error"]


def test_prose_filters_keep_mixed_records_and_exclude_attachments(session):
    session([_assistant("prose beside a tool call", 0, tool_use=True), _hook_error(1),
             _user("typed", 2)])
    out = query_session(session_id="sess-1", message_types=["assistant", "user"], format="compact")
    assert [m["type"] for m in out["messages"]] == ["tool_use", "user"]


# ------------------------------------------------------- the response bound

def test_large_attachment_stays_within_caps(session):
    big = "x" * 200_000
    session([_hook_error(i, stdout=big) for i in range(5)])
    out = query_session(session_id="sess-1", format="text", max_message_bytes=65536,
                        max_response_bytes=65536)
    rows = out["messages"]
    assert len(rows) < 5
    assert out["page_info"]["stop_reason"] == "response_budget"
    for row in rows:
        assert row["text_truncated"] is True
        assert len(row["text"]) <= 65536
    hit = search_session(session_id="sess-1", query="SessionStart:compact", format="summary")
    assert all(len(m["preview"]) <= 210 for m in hit["matches"])


# ------------------------------------------------------ status is unchanged

def test_trailing_attachment_does_not_change_session_status():
    tracker = SessionActivityTracker(idle_threshold_seconds=120.0)
    base = [dict_to_parsed_message(_user("go", 0)), dict_to_parsed_message(_assistant("done", 1))]
    with_tail = base + [dict_to_parsed_message(_tokens_reminder(2)),
                        dict_to_parsed_message(_hook_error(3))]
    plain = tracker.resolve("sess-1", base)
    tailed = tracker.resolve("sess-1", with_tail)
    assert tailed.status == plain.status
    assert tailed.last_jsonl_type == plain.last_jsonl_type


# ----------------------------------------- human queued_command helper (#5)

def test_human_queued_command_text():
    from claude_jsonl_mcp.session_reader import human_queued_command_text
    assert human_queued_command_text(
        _queued("stop and fix the test", origin={"kind": "human"}, humanTurn=True)
    ) == "stop and fix the test"
    assert human_queued_command_text(
        _queued("<task-notification>...", mode="task-notification",
                origin={"kind": "task-notification"})) is None
    assert human_queued_command_text(
        _queued("peer note", origin={"kind": "peer"}, isMeta=True)) is None
    assert human_queued_command_text(_queued("no origin")) is None
    assert human_queued_command_text(_user("plain user record")) is None
    assert human_queued_command_text(_hook_error()) is None
