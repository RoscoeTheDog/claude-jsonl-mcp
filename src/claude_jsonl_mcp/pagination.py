"""Cursor-based pagination primitives for JSONL session reads.

Design contract (see also docs/pagination.md):

    Cursor is an opaque byte offset into the JSONL file. Append-only files
    make byte cursors stable forever: existing records never move, so a
    cursor returned in page N is still valid in page N+1 even if the file
    has grown in between.

    Two modes:
      - "snapshot" (default) pins to current EOF on the first call. Caller
        echoes `snapshot_at` back on subsequent calls; the reader will not
        advance past that ceiling. Gives a consistent view that excludes
        records appended mid-traversal.
      - "live" never pins. Every call reads to current EOF. `has_more=false`
        means "nothing more right now"; caller can re-issue with the same
        cursor later to pick up new records.

    Filter semantics: filter mismatches still advance the cursor. A page
    may legitimately contain zero messages while reporting `has_more=true`
    and a higher `next_cursor` -- meaning the reader scanned forward past
    non-matching records but didn't find enough matches inside the limit
    window. This keeps filtered pagination over a growing file monotonic.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Literal, Optional

# Module-level defaults. Tunable so a single env var / settings field
# can adjust the whole server.
DEFAULT_PAGE_LIMIT_MESSAGES = 50
DEFAULT_PAGE_LIMIT_BYTES = 32 * 1024  # 32 KB safety cap on raw line bytes
DEFAULT_MAX_MESSAGE_BYTES = 64 * 1024  # 64 KB per-message cap for format=full
# Total-response budget for content-bearing formats (full/text). Caps the
# SUM of per-message payloads in one page so limit=50 x 64KB messages can
# never emit a multi-MB response. A page always returns at least one
# message, so worst case is budget + one capped message.
DEFAULT_RESPONSE_BYTE_BUDGET = 64 * 1024

Mode = Literal["snapshot", "live"]


def _maybe_truncate_content(data: dict, max_bytes: Optional[int]) -> dict:
    """Truncate an oversized message `content` with a clear sentinel.

    Prevents a single large tool_result (e.g. a Read of a big file) from
    blowing an agent's context window when `format="full"` returns the
    raw content dict.

    When `max_bytes is None`, this is a no-op -- callers use None as
    an explicit escape hatch when they want the full payload.

    The size check runs against the WHOLE serialized record, not a
    top-level `content` key: Claude Code stores payloads at
    data["message"]["content"] (top-level "content" is rare), so the
    pre-v0.4.0 check silently never fired for standard records.

    The sentinel drops the record's bulk carriers (message/content/...)
    and keeps top-level scalars, adding a `content` dict that preserves
    JSON schema while signalling truncation:
        {"_truncated": True, "_preview": str, "_original_bytes": int}

    Agents drill in by re-querying with the match-cursor and
    `max_message_bytes=None`.
    """
    if max_bytes is None:
        return data
    serialized = json.dumps(data, ensure_ascii=False)
    if len(serialized) <= max_bytes:
        return data
    # Preview from the payload carrier when present (most useful bytes),
    # else from the whole record.
    payload = data.get("message", data.get("content"))
    if payload is not None:
        payload_serialized = json.dumps(payload, ensure_ascii=False)
    else:
        payload_serialized = serialized
    # Keep top-level scalars (type, timestamp, sessionId, uuid, ...);
    # drop nested structures -- they are the bulk being capped. Strings
    # over 2 KB are dropped too: a record whose bulk sits in a top-level
    # string field must not ride through the scalar keep.
    truncated: dict = {
        k: v
        for k, v in data.items()
        if (isinstance(v, (int, float, bool)) or v is None)
        or (isinstance(v, str) and len(v) <= 2048)
    }
    truncated["content"] = {
        "_truncated": True,
        "_preview": payload_serialized[:max_bytes],
        "_original_bytes": len(serialized),
    }
    return truncated


@dataclass
class FileState:
    """Lightweight freshness metadata for a JSONL file.

    Returned in every paginated response so callers can decide whether
    to re-query without pulling content. `size_bytes + mtime` is treated
    as a pseudo-ETag (cheap, no full-file hash required).
    """

    size_bytes: int
    mtime: str  # ISO8601 UTC

    @classmethod
    def from_path(cls, path: Path) -> "FileState":
        st = path.stat()
        return cls(
            size_bytes=st.st_size,
            mtime=datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
        )


@dataclass
class PageInfo:
    """Pagination envelope returned by every cursor-based tool.

    cursor_start / cursor_end describe the byte range scanned (inclusive
    start, exclusive end). next_cursor == cursor_end when has_more=true,
    or None when the caller has reached the snapshot ceiling (snapshot
    mode) or current EOF (live mode).

    page_hash is sha1 of the concatenated raw line bytes returned. Lets
    callers verify retries and dedupe.

    snapshot_at is set in snapshot mode. Caller MUST echo it back on
    subsequent calls to keep the consistent view; if omitted, the next
    call will use the current EOF as ceiling and may include records
    appended in the meantime.
    """

    cursor_start: int
    cursor_end: int
    next_cursor: Optional[int]
    has_more: bool
    mode: Mode
    snapshot_at: Optional[int]
    page_bytes: int
    page_messages: int
    page_hash: str
    file_state: FileState
    # Why THIS page ended: "eof" (reached ceiling/EOF), "limit" (message
    # limit hit), "scan_cap" (byte_limit on raw scanning), or
    # "response_budget" (accumulated payload hit response_byte_budget).
    # Anything other than "eof" means has_more pages exist -- agents use
    # this to distinguish "done" from "stopped early for your protection".
    stop_reason: str = "eof"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        # FileState is already nested via asdict
        return d


@dataclass
class _PageResult:
    """Internal container returned by `read_page`."""

    messages: list[dict[str, Any]]  # parsed JSON dicts (one per line)
    raw_lines: list[bytes]           # exact bytes that produced messages (for hashing)
    offsets: list[int]               # byte offset of each message's start line
    page_info: PageInfo


# A filter receives the parsed JSON dict and returns True to include it.
FilterFn = Callable[[dict[str, Any]], bool]


def _resolve_ceiling(path: Path, snapshot_at: Optional[int]) -> int:
    """Resolve the effective end-of-window for this read."""
    current_size = path.stat().st_size
    if snapshot_at is None:
        return current_size
    # Snapshot ceiling cannot exceed actual file size (defensive).
    return min(snapshot_at, current_size)


def _iter_lines_with_offsets(
    path: Path,
    start_offset: int,
    ceiling: int,
) -> Iterator[tuple[int, int, bytes]]:
    """Yield (line_start_offset, line_end_offset, line_bytes) for each
    JSONL line whose START is at or after start_offset and whose END
    is at or before ceiling.

    Lines that straddle the ceiling are not yielded -- the caller's
    next page will pick them up if/when ceiling moves.
    """
    if start_offset >= ceiling:
        return
    with open(path, "rb") as f:
        f.seek(start_offset)
        pos = start_offset
        while pos < ceiling:
            line = f.readline()
            if not line:
                return
            line_start = pos
            line_end = pos + len(line)
            if line_end > ceiling:
                # Partial line straddles snapshot ceiling -- skip; next page handles it.
                return
            pos = line_end
            stripped = line.strip()
            if not stripped:
                continue
            yield line_start, line_end, line


def read_page(
    path: Path,
    *,
    cursor: Optional[int] = None,
    limit: int = DEFAULT_PAGE_LIMIT_MESSAGES,
    byte_limit: int = DEFAULT_PAGE_LIMIT_BYTES,
    mode: Mode = "snapshot",
    snapshot_at: Optional[int] = None,
    filter_fn: Optional[FilterFn] = None,
    max_message_bytes: Optional[int] = DEFAULT_MAX_MESSAGE_BYTES,
    apply_message_cap: bool = False,
    response_byte_budget: Optional[int] = None,
) -> _PageResult:
    """Read one page of JSONL records from a file.

    Args:
        path: Path to the JSONL file (must exist).
        cursor: Byte offset to resume from. None = start of file.
        limit: Max parsed messages to include in this page.
        byte_limit: Max raw bytes to read before stopping (safety cap).
        mode: "snapshot" pins to EOF on first call; "live" reads to current EOF.
        snapshot_at: In snapshot mode, the ceiling pinned by an earlier
            call. If None and mode=="snapshot", this is the first call --
            ceiling is set to current EOF and returned in PageInfo so the
            caller can echo it back.
        filter_fn: Optional predicate over the parsed dict. Mismatches
            still advance the cursor.
        max_message_bytes: Per-message content cap. Applied only when
            `apply_message_cap=True` (i.e. when the caller is about to
            return raw content, e.g. format="full"). None disables.
        apply_message_cap: Whether to apply max_message_bytes. Callers
            using summary/compact formats pass False -- those formats
            don't expose raw content so truncation is unnecessary and
            would mis-report page_hash.
        response_byte_budget: Total-payload cap across ACCEPTED messages
            in this page. Each accepted message charges its raw line size
            (capped at max_message_bytes when the cap applies). When the
            running total exceeds the budget, the page ends after that
            message (at least one message is always returned; progress is
            guaranteed). None disables. This is the guard that keeps
            limit x max_message_bytes from multiplying into a multi-MB
            response -- callers returning content (format full/text)
            should always pass a budget.

    Returns:
        _PageResult with parsed messages, raw line bytes, and PageInfo
        (page_info.stop_reason says why the page ended).
    """
    if not path.exists():
        raise FileNotFoundError(f"Session file not found: {path}")

    start_offset = 0 if cursor is None else max(0, int(cursor))

    # Determine the snapshot ceiling for this call.
    if mode == "snapshot":
        effective_snapshot = snapshot_at if snapshot_at is not None else path.stat().st_size
        ceiling = _resolve_ceiling(path, effective_snapshot)
        echoed_snapshot = effective_snapshot
    else:  # live
        ceiling = path.stat().st_size
        echoed_snapshot = None

    messages: list[dict[str, Any]] = []
    raw_lines: list[bytes] = []
    offsets: list[int] = []
    bytes_consumed = 0
    payload_bytes = 0
    last_line_end = start_offset
    stop_reason = "eof"

    for line_start, line_end, line_bytes in _iter_lines_with_offsets(
        path, start_offset, ceiling
    ):
        last_line_end = line_end
        bytes_consumed += len(line_bytes)

        if bytes_consumed > byte_limit and messages:
            # Don't include this line; back off so cursor lands at its start.
            last_line_end = line_start
            bytes_consumed -= len(line_bytes)
            stop_reason = "scan_cap"
            break

        try:
            data = json.loads(line_bytes)
        except json.JSONDecodeError:
            # Malformed line -- skip but advance cursor past it.
            continue

        if filter_fn is not None and not filter_fn(data):
            continue

        if apply_message_cap:
            data = _maybe_truncate_content(data, max_message_bytes)

        messages.append(data)
        raw_lines.append(line_bytes)
        offsets.append(line_start)

        if response_byte_budget is not None:
            charge = len(line_bytes)
            if apply_message_cap and max_message_bytes is not None:
                charge = min(charge, max_message_bytes)
            payload_bytes += charge
            if payload_bytes > response_byte_budget:
                # Budget crossed: keep this message (progress guarantee),
                # end the page here.
                stop_reason = "response_budget"
                break

        if len(messages) >= limit:
            stop_reason = "limit"
            break

    # Compute page_hash over the raw bytes we returned.
    hasher = hashlib.sha1()
    for raw in raw_lines:
        hasher.update(raw)
    page_hash = "sha1:" + hasher.hexdigest()

    has_more = last_line_end < ceiling
    next_cursor = last_line_end if has_more else None
    if not has_more:
        # Invariant: stop_reason != "eof" implies more pages exist. A limit
        # hit exactly at the ceiling is still "eof" to the caller.
        stop_reason = "eof"

    page_info = PageInfo(
        cursor_start=start_offset,
        cursor_end=last_line_end,
        next_cursor=next_cursor,
        has_more=has_more,
        mode=mode,
        snapshot_at=echoed_snapshot,
        page_bytes=bytes_consumed,
        page_messages=len(messages),
        page_hash=page_hash,
        file_state=FileState.from_path(path),
        stop_reason=stop_reason,
    )

    return _PageResult(
        messages=messages,
        raw_lines=raw_lines,
        offsets=offsets,
        page_info=page_info,
    )
