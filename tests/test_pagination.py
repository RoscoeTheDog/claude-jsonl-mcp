"""Pagination contract tests.

These tests pin the cursor/snapshot/live semantics so future work that
propagates the envelope to other tools can rely on them.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from claude_jsonl_mcp.pagination import (
    DEFAULT_MAX_MESSAGE_BYTES,
    DEFAULT_PAGE_LIMIT_BYTES,
    DEFAULT_PAGE_LIMIT_MESSAGES,
    FileState,
    read_page,
)


def _write_jsonl(path: Path, records: list[dict]) -> None:
    """Append records to a JSONL file (idempotent: overwrite if first call)."""
    if not path.exists():
        path.touch()
    with open(path, "a", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")


def _record(i: int, kind: str = "user") -> dict:
    return {"i": i, "type": kind, "msg": f"record-{i}"}


@pytest.fixture
def jsonl(tmp_path: Path) -> Path:
    p = tmp_path / "session.jsonl"
    _write_jsonl(p, [_record(i) for i in range(10)])
    return p


# ---------------------------------------------------------------------------
# Basic pagination
# ---------------------------------------------------------------------------


def test_first_page_starts_at_zero(jsonl):
    page = read_page(jsonl, limit=3)
    assert page.page_info.cursor_start == 0
    assert page.page_info.page_messages == 3
    assert [m["i"] for m in page.messages] == [0, 1, 2]
    assert page.page_info.has_more is True
    assert page.page_info.next_cursor == page.page_info.cursor_end


def test_seamless_resume_via_next_cursor(jsonl):
    page1 = read_page(jsonl, limit=4)
    page2 = read_page(
        jsonl, cursor=page1.page_info.next_cursor, limit=4,
        snapshot_at=page1.page_info.snapshot_at,
    )
    assert [m["i"] for m in page1.messages] == [0, 1, 2, 3]
    assert [m["i"] for m in page2.messages] == [4, 5, 6, 7]
    # No overlap, no gap.
    assert page1.page_info.cursor_end == page2.page_info.cursor_start


def test_walk_to_end_in_snapshot_mode(jsonl):
    cursor = None
    snap = None
    seen = []
    for _ in range(20):  # safety bound
        page = read_page(jsonl, cursor=cursor, limit=3, snapshot_at=snap)
        seen.extend(m["i"] for m in page.messages)
        snap = page.page_info.snapshot_at
        if not page.page_info.has_more:
            break
        cursor = page.page_info.next_cursor
    assert seen == list(range(10))


def test_page_hash_deterministic_for_same_range(jsonl):
    p1 = read_page(jsonl, limit=5)
    p2 = read_page(jsonl, limit=5)
    assert p1.page_info.page_hash == p2.page_info.page_hash


def test_page_hash_changes_when_content_changes(jsonl, tmp_path):
    p1 = read_page(jsonl, limit=5)
    other = tmp_path / "other.jsonl"
    _write_jsonl(other, [_record(i, kind="assistant") for i in range(5)])
    p2 = read_page(other, limit=5)
    assert p1.page_info.page_hash != p2.page_info.page_hash


# ---------------------------------------------------------------------------
# Snapshot vs live with concurrent appends
# ---------------------------------------------------------------------------


def test_snapshot_mode_hides_records_appended_after_first_call(jsonl):
    page1 = read_page(jsonl, limit=3, mode="snapshot")
    snap = page1.page_info.snapshot_at
    assert snap is not None

    # Simulate the agent's own session growing while paginating.
    _write_jsonl(jsonl, [_record(i) for i in range(10, 15)])

    # Walk the rest -- should NOT see 10..14.
    seen = list(m["i"] for m in page1.messages)
    cursor = page1.page_info.next_cursor
    while cursor is not None:
        page = read_page(jsonl, cursor=cursor, limit=3, mode="snapshot", snapshot_at=snap)
        seen.extend(m["i"] for m in page.messages)
        cursor = page.page_info.next_cursor
    assert seen == list(range(10))  # only the original 10 records


def test_live_mode_includes_records_appended_after_first_call(jsonl):
    page1 = read_page(jsonl, limit=3, mode="live")
    assert page1.page_info.snapshot_at is None  # live never pins

    _write_jsonl(jsonl, [_record(i) for i in range(10, 15)])

    seen = [m["i"] for m in page1.messages]
    cursor = page1.page_info.next_cursor
    while cursor is not None:
        page = read_page(jsonl, cursor=cursor, limit=3, mode="live")
        seen.extend(m["i"] for m in page.messages)
        cursor = page.page_info.next_cursor
    assert seen == list(range(15))  # original + appended


def test_live_mode_polling_idiom(jsonl):
    """Live mode: has_more=False then re-call later picks up new records."""
    page1 = read_page(jsonl, mode="live", limit=100)
    assert page1.page_info.has_more is False
    assert page1.page_info.next_cursor is None
    end_cursor = page1.page_info.cursor_end

    _write_jsonl(jsonl, [_record(99)])

    # Re-call with cursor at last known EOF -- get just the new record.
    page2 = read_page(jsonl, cursor=end_cursor, mode="live", limit=100)
    assert [m["i"] for m in page2.messages] == [99]
    assert page2.page_info.has_more is False


# ---------------------------------------------------------------------------
# Filter advancement
# ---------------------------------------------------------------------------


def test_filter_advances_cursor_through_non_matches(tmp_path):
    """A page with zero matches still advances the cursor and reports has_more."""
    p = tmp_path / "mixed.jsonl"
    # 20 records: only every 5th is type='target'
    records = [_record(i, kind="target" if i % 5 == 0 else "other") for i in range(20)]
    _write_jsonl(p, records)

    only_target = lambda d: d.get("type") == "target"

    # Limit small enough that some pages will have 0 matches but still scan.
    page = read_page(p, limit=1, filter_fn=only_target)
    # First match is i=0 -> page should contain it and stop after.
    assert [m["i"] for m in page.messages] == [0]
    assert page.page_info.has_more is True

    # Resume.
    seen = [m["i"] for m in page.messages]
    cursor = page.page_info.next_cursor
    snap = page.page_info.snapshot_at
    while cursor is not None:
        page = read_page(p, cursor=cursor, limit=1, snapshot_at=snap, filter_fn=only_target)
        seen.extend(m["i"] for m in page.messages)
        cursor = page.page_info.next_cursor
    assert seen == [0, 5, 10, 15]


def test_filter_can_return_empty_page_with_more_data(tmp_path):
    """If no matches in the byte_limit window, return empty page but advance."""
    p = tmp_path / "sparse.jsonl"
    _write_jsonl(p, [_record(i, kind="other") for i in range(5)])
    _write_jsonl(p, [_record(99, kind="target")])

    only_target = lambda d: d.get("type") == "target"

    # Tight byte budget that forces stopping mid-scan with no matches.
    page = read_page(p, limit=10, byte_limit=20, filter_fn=only_target)
    # Either we found nothing yet but advanced, or we found target. Either is valid;
    # what matters is monotonic forward progress.
    assert page.page_info.cursor_end > 0


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


def test_empty_file_returns_empty_page(tmp_path):
    p = tmp_path / "empty.jsonl"
    p.touch()
    page = read_page(p)
    assert page.messages == []
    assert page.page_info.has_more is False
    assert page.page_info.next_cursor is None
    assert page.page_info.cursor_end == 0


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_page(tmp_path / "missing.jsonl")


def test_malformed_line_skipped_and_cursor_advances(tmp_path):
    p = tmp_path / "broken.jsonl"
    p.write_text(
        json.dumps(_record(0)) + "\n"
        + "not-json\n"
        + json.dumps(_record(1)) + "\n",
        encoding="utf-8",
    )
    page = read_page(p, limit=10)
    # Two valid records; malformed line silently skipped but cursor moved past it.
    assert [m["i"] for m in page.messages] == [0, 1]
    assert page.page_info.has_more is False


def test_byte_limit_stops_before_overflow(tmp_path):
    p = tmp_path / "big.jsonl"
    # Each record ~50 bytes. Write 100 -> ~5KB.
    _write_jsonl(p, [_record(i) for i in range(100)])
    page = read_page(p, limit=1000, byte_limit=200)
    # Should stop well before consuming all records.
    assert page.page_info.has_more is True
    assert page.page_info.page_bytes <= 200 + 100  # tolerance for one straddle
    assert len(page.messages) < 100


def test_snapshot_ceiling_clipped_to_actual_size(tmp_path):
    """snapshot_at greater than current size is clipped (defensive)."""
    p = tmp_path / "small.jsonl"
    _write_jsonl(p, [_record(i) for i in range(3)])
    actual_size = p.stat().st_size
    page = read_page(p, mode="snapshot", snapshot_at=actual_size * 10, limit=10)
    assert page.page_info.page_messages == 3
    assert page.page_info.has_more is False


# ---------------------------------------------------------------------------
# FileState
# ---------------------------------------------------------------------------


def test_file_state_returns_size_and_mtime(jsonl):
    fs = FileState.from_path(jsonl)
    assert fs.size_bytes == jsonl.stat().st_size
    assert fs.mtime  # ISO8601 string
    assert "T" in fs.mtime  # crude ISO check


def test_defaults_are_sane():
    assert DEFAULT_PAGE_LIMIT_MESSAGES > 0
    assert DEFAULT_PAGE_LIMIT_BYTES >= 1024


def test_offsets_aligned_with_messages(jsonl):
    """Per-message byte offsets enable per-match cursors in search."""
    page = read_page(jsonl, limit=10)
    assert len(page.offsets) == len(page.messages)
    assert page.offsets[0] == 0  # first record starts at 0
    # Each subsequent offset is strictly greater than the previous.
    for prev, nxt in zip(page.offsets, page.offsets[1:]):
        assert nxt > prev


def test_offsets_skip_filtered_records(tmp_path):
    """Offsets returned only for matched records, not filtered-out ones."""
    p = tmp_path / "mixed.jsonl"
    _write_jsonl(p, [_record(i, kind="target" if i % 2 == 0 else "other") for i in range(6)])
    page = read_page(p, limit=10, filter_fn=lambda d: d.get("type") == "target")
    assert [m["i"] for m in page.messages] == [0, 2, 4]
    assert len(page.offsets) == 3
    # Offsets should land on the matched records' line starts.
    for off, expected_i in zip(page.offsets, [0, 2, 4]):
        with open(p, "rb") as f:
            f.seek(off)
            line = f.readline()
        assert json.loads(line)["i"] == expected_i


# ---------------------------------------------------------------------------
# Per-message byte cap (format=full safety)
# ---------------------------------------------------------------------------


def _big_record(i: int, payload_size: int) -> dict:
    return {"i": i, "type": "user", "content": "x" * payload_size}


class TestMaxMessageBytes:
    def test_large_message_truncated_with_sentinel(self, tmp_path):
        p = tmp_path / "big.jsonl"
        _write_jsonl(p, [_big_record(0, 200_000)])
        page = read_page(p, limit=10, apply_message_cap=True, max_message_bytes=10_000)
        msg = page.messages[0]
        assert isinstance(msg["content"], dict)
        assert msg["content"]["_truncated"] is True
        assert msg["content"]["_original_bytes"] >= 200_000
        assert len(msg["content"]["_preview"]) <= 10_000

    def test_cap_none_returns_full_content(self, tmp_path):
        p = tmp_path / "big.jsonl"
        _write_jsonl(p, [_big_record(0, 50_000)])
        page = read_page(p, limit=10, apply_message_cap=True, max_message_bytes=None)
        msg = page.messages[0]
        # Content untouched -- a plain string of length 50_000.
        assert isinstance(msg["content"], str)
        assert len(msg["content"]) == 50_000

    def test_cap_disabled_by_default(self, tmp_path):
        """apply_message_cap=False (default) skips truncation entirely."""
        p = tmp_path / "big.jsonl"
        _write_jsonl(p, [_big_record(0, 100_000)])
        page = read_page(p, limit=10, max_message_bytes=1_000)
        # apply_message_cap defaults to False -- content must be untouched.
        msg = page.messages[0]
        assert isinstance(msg["content"], str)
        assert len(msg["content"]) == 100_000

    def test_cursor_lands_at_next_message_after_truncation(self, tmp_path):
        """Truncation preserves forward cursor progress."""
        p = tmp_path / "mixed.jsonl"
        _write_jsonl(p, [
            _big_record(0, 80_000),
            _record(1),
            _record(2),
        ])
        page = read_page(
            p, limit=10, apply_message_cap=True, max_message_bytes=5_000,
            byte_limit=1_000_000,
        )
        # All three records returned; first is truncated, others pass through.
        assert len(page.messages) == 3
        assert page.messages[0]["content"]["_truncated"] is True
        assert page.messages[1]["i"] == 1
        assert page.messages[2]["i"] == 2

    def test_multiple_truncated_in_one_page(self, tmp_path):
        p = tmp_path / "several.jsonl"
        _write_jsonl(p, [_big_record(i, 30_000) for i in range(3)])
        page = read_page(
            p, limit=10, apply_message_cap=True, max_message_bytes=5_000,
            byte_limit=1_000_000,
        )
        assert len(page.messages) == 3
        for m in page.messages:
            assert m["content"]["_truncated"] is True

    def test_small_messages_unaffected_by_cap(self, tmp_path):
        p = tmp_path / "small.jsonl"
        _write_jsonl(p, [_record(i) for i in range(5)])
        page = read_page(p, limit=10, apply_message_cap=True, max_message_bytes=1_000)
        for m in page.messages:
            # Untouched passthrough -- content was never a truncation target.
            assert "_truncated" not in (m.get("content") or {})

    def test_default_cap_constant_sane(self):
        assert DEFAULT_MAX_MESSAGE_BYTES >= 16 * 1024
