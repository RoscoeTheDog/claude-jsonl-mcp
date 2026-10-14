"""Tool-call filters on search_session and search_sessions (issue #7 scope addition).

Pins the contract: tool_name / tool_input / outcome select tool calls, each
hit is a tool_use paired by tool_use_id with its tool_result (outcome,
duration_s, result_cursor), the pairing survives a page that stops between
a use and its result, the snapshot ceiling bounds the look-ahead, count_only
group_by returns counts only, and every page stays under max_response_bytes.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

import pytest

import claude_jsonl_mcp.tools as srv


def _fn(name: str):
    obj = getattr(srv, name)
    return getattr(obj, "fn", obj)


def search_session(**kw):
    return _fn("search_session")(**kw)


def search_sessions(**kw):
    return _fn("search_sessions")(**kw)


def _ts(second: int) -> str:
    return f"2026-10-01T10:{second // 60:02d}:{second % 60:02d}Z"


def _use(tid: str, name: str, tool_input: dict, second: int) -> dict:
    return {"type": "assistant", "timestamp": _ts(second), "sessionId": "x",
            "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": tid, "name": name, "input": tool_input}]}}


def _result(tid: str, content, second: int, is_error: bool = False, **extra) -> dict:
    rec = {"type": "user", "timestamp": _ts(second), "sessionId": "x",
           "message": {"role": "user", "content": [
               {"type": "tool_result", "tool_use_id": tid, "content": content,
                "is_error": is_error}]}}
    rec.update(extra)
    return rec


def _text(role: str, text: str, second: int) -> dict:
    content = text if role == "user" else [{"type": "text", "text": text}]
    return {"type": role, "timestamp": _ts(second), "sessionId": "x",
            "message": {"role": role, "content": content}}


def _calls() -> list[dict]:
    """One session: every outcome the harness records, plus prose."""
    return [
        _text("user", "please run the tests", 0),
        _use("t-ok", "Bash", {"command": "python run_pytest.py tests/", "timeout": 1}, 1),
        _result("t-ok", "5 passed", 4),
        _use("t-err", "Bash", {"command": "python run_pytest.py tests/x.py"}, 5),
        _result("t-err", "Exit code 1\nFAILED tests/x.py::test_a", 7, is_error=True,
                toolUseResult="Error: Exit code 1"),
        _use("t-edit", "Edit", {"file_path": "C:/w/src/a.py", "old_string": "run_pytest",
                                "new_string": "y"}, 8),
        _result("t-edit", "This command requires approval", 9, is_error=True,
                toolDenialKind="user-rejected"),
        _use("t-hook", "Bash", {"command": "git worktree add ../wt"}, 10),
        _result("t-hook", "PreToolUse:Bash hook error: [worktree-guard] denied", 10,
                is_error=True, toolDenialKind="permission-rule",
                permissionDecision={"decision": "reject", "source": "hook"}),
        _use("t-int", "Bash", {"command": "sleep 999"}, 11),
        _result("t-int", "[Tool call interrupted: the session ended before it finished]",
                20, is_error=True, toolDenialKind="interrupted"),
        _use("t-old-rej", "Write", {"file_path": "C:/w/b.txt", "content": "run_pytest"}, 21),
        _result("t-old-rej", "The user doesn't want to proceed with this tool use. "
                "The tool use was rejected.", 22, is_error=True,
                toolUseResult="User rejected tool use"),
        _text("assistant", "Bash run_pytest went fine", 23),
        _use("t-pend", "mcp__srv__do", {"q": "run_pytest"}, 24),
    ]


def _write(path: Path, records: list, age_s: float = 60.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    mtime = time.time() - age_s
    os.utime(path, (mtime, mtime))
    return path


def _append(path: Path, records: list) -> None:
    with open(path, "a", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r) + "\n")


@pytest.fixture
def projects(tmp_path, monkeypatch):
    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setattr(srv, "get_claude_projects_dir", lambda: root)
    monkeypatch.setattr(srv, "find_session_file",
                        lambda sid: next(iter(root.glob(f"*/{sid}.jsonl")), None))
    return root


@pytest.fixture
def one(projects) -> Path:
    return _write(projects / "C--w" / "s1.jsonl", _calls())


def _ids(out) -> list[str]:
    if "sessions" in out:
        return [m["tool_use_id"] for g in out["sessions"] for m in g["matches"]]
    return [m["tool_use_id"] for m in out["matches"]]


def _line_at(path: Path, offset: int) -> dict:
    with open(path, "rb") as fh:
        fh.seek(offset)
        return json.loads(fh.readline())


# ------------------------------------------------------------------ filters


class TestFilters:
    def test_tool_name_exact_and_list(self, one):
        assert _ids(search_session(session_id="s1", tool_name="Bash")) == [
            "t-ok", "t-err", "t-hook", "t-int"]
        assert _ids(search_session(session_id="s1", tool_name=["Edit", "Write"])) == [
            "t-edit", "t-old-rej"]
        assert _ids(search_session(session_id="s1", tool_name="Bas")) == []

    def test_tool_input_matches_the_command_or_the_file_path(self, one):
        # Bash: the command. Edit/Write: the file_path only, never the edit text.
        # Other tools: the whole input.
        assert _ids(search_session(session_id="s1", tool_input="RUN_PYTEST")) == [
            "t-ok", "t-err", "t-pend"]
        assert _ids(search_session(session_id="s1", tool_input="src/a.py")) == ["t-edit"]
        out = search_session(session_id="s1", tool_input=r"tests/\w+\.py", regex=True)
        assert _ids(out) == ["t-err"]

    @pytest.mark.parametrize("outcome,expected", [
        ("ok", ["t-ok"]),
        ("error", ["t-err"]),
        ("rejected", ["t-edit", "t-hook", "t-old-rej"]),
        ("interrupted", ["t-int"]),
        ("pending", ["t-pend"]),
        (["ok", "error"], ["t-ok", "t-err"]),
    ])
    def test_outcome_from_the_paired_result(self, one, outcome, expected):
        assert _ids(search_session(session_id="s1", outcome=outcome)) == expected
        assert _ids(search_sessions(outcome=outcome)) == expected

    def test_query_and_filters_combine(self, one):
        out = search_session(session_id="s1", query="x.py", tool_name="Bash")
        assert _ids(out) == ["t-err"]
        assert out["matches"][0]["match_count"] == 1

    def test_invalid_values_raise(self, one):
        with pytest.raises(ValueError, match="Invalid outcome"):
            search_session(session_id="s1", outcome="failed")
        with pytest.raises(ValueError, match="Invalid group_by"):
            search_sessions(count_only=True, group_by="day")
        with pytest.raises(ValueError, match="count_only"):
            search_session(session_id="s1", group_by="tool_name")
        with pytest.raises(ValueError, match="too long"):
            search_sessions(tool_input="a" * 513, regex=True)
        with pytest.raises(ValueError, match="tool_input regex"):
            search_session(session_id="s1", tool_input="(", regex=True)


# ------------------------------------------------------------------ pairing


class TestPairing:
    def test_one_hit_per_call_with_result_locator_and_duration(self, one):
        out = search_session(session_id="s1", tool_name="Bash", outcome="error")
        (hit,) = out["matches"]
        assert hit["outcome"] == "error" and hit["duration_s"] == 2.0
        assert _line_at(one, hit["match_cursor"])["type"] == "assistant"
        result = _line_at(one, hit["result_cursor"])
        assert result["message"]["content"][0]["tool_use_id"] == "t-err"
        assert hit["input_preview"].startswith('{"command": "python run_pytest.py tests/x.py"')
        assert hit["result_preview"].startswith("Exit code 1")
        assert "denial_kind" not in hit

    def test_denial_kind_says_who_refused(self, one):
        out = search_session(session_id="s1", outcome="rejected")
        assert [m.get("denial_kind") for m in out["matches"]] == [
            "user-rejected", "permission-rule", None]

    def test_previews_use_the_truncate_limits(self, projects):
        _write(projects / "C--w" / "big.jsonl", [
            _use("t1", "Bash", {"command": "echo " + "a" * 5000}, 1),
            _result("t1", "b" * 5000, 2),
        ])
        (hit,) = search_session(session_id="big", tool_name="Bash")["matches"]
        assert hit["input_preview"] == srv.truncate_input({"command": "echo " + "a" * 5000})
        assert len(hit["input_preview"]) <= 200 + len("... (truncated)")
        assert hit["result_preview"] == "b" * 500 + "... (truncated)"
        assert "preview" not in hit and "match_count" not in hit  # no query given

    def test_page_that_stops_between_use_and_result_still_has_the_outcome(self, one):
        # limit=1: each page ends right after a tool_use record; its result
        # sits past the page end and is still found.
        pages, cur = [], None
        while True:
            out = search_session(session_id="s1", tool_name="Bash", limit=1, cursor=cur)
            pages.append(out)
            if not out["page_info"]["has_more"]:
                break
            cur = out["page_info"]["next_cursor"]
            assert out["page_info"]["stop_reason"] == "limit"
            (hit,) = out["matches"]
            assert cur <= hit["result_cursor"]  # the result is past this page
        got = [(m["tool_use_id"], m["outcome"]) for p in pages for m in p["matches"]]
        assert got == [("t-ok", "ok"), ("t-err", "error"), ("t-hook", "rejected"),
                       ("t-int", "interrupted")]

    def test_resuming_between_use_and_result_does_not_orphan_the_result(self, one):
        first = search_session(session_id="s1", tool_name="Bash", limit=1)
        (hit,) = first["matches"]
        # Resume exactly at the result record: it is not a hit of its own.
        out = search_session(session_id="s1", tool_name="Bash", cursor=hit["result_cursor"])
        assert _ids(out)[0] == "t-err"

    def test_snapshot_ceiling_bounds_the_look_ahead(self, projects):
        p = _write(projects / "C--w" / "live.jsonl", [_use("t1", "Bash", {"command": "ls"}, 1)])
        first = search_session(session_id="live", tool_name="Bash")
        assert first["matches"][0]["outcome"] == "pending"
        snap = first["page_info"]["snapshot_at"]
        _append(p, [_result("t1", "ok", 3)])
        # The same snapshot still reports pending; a fresh one sees the result.
        again = search_session(session_id="live", tool_name="Bash", snapshot_at=snap)
        assert again["matches"][0]["outcome"] == "pending"
        fresh = search_session(session_id="live", tool_name="Bash")
        assert fresh["matches"][0]["outcome"] == "ok"
        assert fresh["matches"][0]["duration_s"] == 2.0

    def test_look_ahead_is_bounded(self, projects, monkeypatch):
        filler = [_text("assistant", "z" * 400, 2) for _ in range(5)]
        _write(projects / "C--w" / "far.jsonl",
               [_use("t1", "Bash", {"command": "ls"}, 1)] + filler + [_result("t1", "ok", 3)])
        assert search_session(session_id="far", tool_name="Bash")["matches"][0]["outcome"] == "ok"
        monkeypatch.setattr(srv, "TOOL_RESULT_LOOKAHEAD_BYTES", 1000)
        hit = search_session(session_id="far", tool_name="Bash")["matches"][0]
        assert hit["outcome"] == "unknown" and hit["result_cursor"] is None


# --------------------------------------------------------------- count_only


class TestCountOnly:
    @pytest.mark.parametrize("group_by,expected", [
        ("tool_name", {"Bash": 4, "Edit": 1, "Write": 1, "mcp__srv__do": 1}),
        ("outcome", {"rejected": 3, "error": 1, "interrupted": 1, "ok": 1, "pending": 1}),
        ("session", {"s1": 7}),
    ])
    def test_group_by_counts_only(self, one, group_by, expected):
        # tool_input="" matches every call; group_by=session alone counts records.
        kw = {"count_only": True, "group_by": group_by, "tool_input": ""}
        for out in (search_session(session_id="s1", **kw), search_sessions(**kw)):
            assert out["groups"] == expected
            assert out["total_matches"] == 7 and out["by_type"] == {"tool_use": 7}
            text = json.dumps(out)
            assert '"matches"' not in text
            assert "preview" not in text and "run_pytest" not in text

    def test_group_by_session_without_tool_filters_counts_records(self, one):
        plain = search_session(session_id="s1", query="run_pytest", count_only=True)
        out = search_session(session_id="s1", query="run_pytest", count_only=True,
                             group_by="session")
        assert out["groups"] == {"s1": plain["total_matches"]}
        assert out["by_type"] == plain["by_type"]

    def test_filtered_count_agrees_with_content(self, one):
        out = search_session(session_id="s1", count_only=True, tool_name="Bash",
                             outcome=["ok", "error"])
        assert out["total_matches"] == 2
        assert out["complete"] is True

    def test_cross_session_count_equals_sum_of_per_session_counts(self, projects):
        for i in range(3):
            _write(projects / "C--w" / f"s{i}.jsonl", _calls()[: 3 + 4 * i], age_s=60 + i)
        kw = {"tool_name": "Bash", "count_only": True, "group_by": "outcome"}
        out = search_sessions(**kw)
        per = [search_session(session_id=f"s{i}", **kw) for i in range(3)]
        assert out["total_matches"] == sum(p["total_matches"] for p in per)
        summed: dict = {}
        for p in per:
            for k, n in p["groups"].items():
                summed[k] = summed.get(k, 0) + n
        assert out["groups"] == dict(sorted(summed.items(), key=lambda kv: (-kv[1], kv[0])))

    def test_group_cap_sums_the_rest(self, one, monkeypatch):
        monkeypatch.setattr(srv, "MAX_COUNT_GROUPS", 2)
        out = search_session(session_id="s1", count_only=True, group_by="tool_name")
        assert out["groups"] == {"Bash": 4, "Edit": 1}
        assert out["groups_other"] == {"groups": 2, "count": 2}

    def test_budget_stops_resume_and_add_up(self, one):
        pages, cur = [], None
        while True:
            out = search_sessions(cursor=cur, count_only=True, group_by="outcome",
                                  tool_name="Bash", max_scan_bytes=1)
            pages.append(out)
            if not out["page_info"]["has_more"]:
                break
            cur = out["page_info"]["next_cursor"]
        assert len(pages) > 3
        total: dict = {}
        for p in pages:
            for k, n in p["groups"].items():
                total[k] = total.get(k, 0) + n
        assert total == {"ok": 1, "error": 1, "rejected": 1, "interrupted": 1}


# ------------------------------------------------------------ the guardrails


class TestGuardrails:
    @pytest.mark.parametrize("fmt", ["summary", "text", "full", "compact"])
    def test_every_search_session_page_stays_under_max_response_bytes(self, projects, fmt):
        records = []
        for i in range(30):
            records += [_use(f"t{i}", "Bash", {"command": "echo " + "c" * 3000}, i),
                        _result(f"t{i}", "r" * 3000, i)]
        _write(projects / "C--w" / "many.jsonl", records)
        budget = 8192
        seen, cur, snap = [], None, None
        for _ in range(500):
            out = search_session(session_id="many", tool_name="Bash", format=fmt, limit=1000,
                                 max_response_bytes=budget, cursor=cur, snapshot_at=snap)
            assert len(json.dumps(out)) <= budget
            seen += _ids(out)
            if not out["page_info"]["has_more"]:
                break
            cur, snap = out["page_info"]["next_cursor"], out["page_info"]["snapshot_at"]
        assert seen == [f"t{i}" for i in range(30)]

    def test_every_search_sessions_page_stays_under_max_response_bytes(self, projects):
        for s in range(4):
            records = []
            for i in range(15):
                records += [_use(f"t{s}-{i}", "Bash", {"command": "echo " + "c" * 3000}, i),
                            _result(f"t{s}-{i}", "r" * 3000, i, is_error=True)]
            _write(projects / "C--w" / f"m{s}.jsonl", records, age_s=60 + s)
        budget = 8192
        seen, cur = [], None
        for _ in range(500):
            out = search_sessions(tool_name="Bash", outcome="error", limit=1000,
                                  max_response_bytes=budget, cursor=cur)
            assert len(json.dumps(out)) <= budget
            seen += _ids(out)
            if not out["page_info"]["has_more"]:
                break
            cur = out["page_info"]["next_cursor"]
        assert sorted(seen) == sorted(f"t{s}-{i}" for s in range(4) for i in range(15))
        assert len(seen) == len(set(seen))

    def test_count_with_many_groups_stays_under_max_response_bytes(self, projects):
        # 80 sessions, one long tool name each: the session rows and the
        # groups compete for the same page.
        for i in range(80):
            name = f"mcp__server_{i:03d}__" + "t" * 100
            _write(projects / "C--w" / f"g{i:03d}.jsonl",
                   [_use(f"t{i}", name, {}, 1), _result(f"t{i}", "ok", 2)], age_s=60 + i)
        budget = 16000
        out = search_sessions(count_only=True, group_by="tool_name", limit=1000,
                              max_response_bytes=budget)
        assert len(json.dumps(out)) <= budget
        assert out["total_matches"] == 80
        assert len(out["groups"]) == 50 and out["groups_other"] == {"groups": 30, "count": 30}
        assert out["other"]["sessions"] > 0  # rows gave way to the groups

    def test_cursor_is_bound_to_the_tool_filters(self, one):
        cur = search_sessions(tool_name="Bash", limit=1)["page_info"]["next_cursor"]
        with pytest.raises(ValueError, match="different search"):
            search_sessions(tool_name="Edit", cursor=cur)
        rest = search_sessions(tool_name="Bash", cursor=cur)
        assert _ids(rest) == ["t-err", "t-hook", "t-int"]

    def test_no_filter_leaves_hits_unchanged(self, one):
        out = search_session(session_id="s1", query="run_pytest")
        assert all("tool_use_id" not in m and "outcome" not in m for m in out["matches"])
        assert [m["type"] for m in out["matches"]][-1] == "tool_use"
        walk = search_sessions(query="run_pytest")
        assert all("outcome" not in m for g in walk["sessions"] for m in g["matches"])


def test_mcp_tools_take_the_filters(one):
    # Through the registered tools and their argument validation (the
    # in-memory Client's lifespan shutdown fails on its own; finding f3cf0c1186b).
    async def _run():
        tools = await srv.mcp.get_tools()
        for name in ("search_session", "search_sessions"):
            props = tools[name].parameters["properties"]
            assert {"tool_name", "tool_input", "outcome", "group_by"} <= set(props)
        res = await tools["search_sessions"].run({
            "tool_name": ["Bash"], "outcome": "error", "count_only": True,
            "group_by": "session"})
        return res.structured_content

    out = asyncio.run(_run())
    assert out["groups"] == {"s1": 1} and out["total_matches"] == 1
