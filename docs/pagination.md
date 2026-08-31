# Pagination Contract

All tools that read JSONL session files use a single uniform pagination
envelope so agents only need to learn one pattern.

## TL;DR

```python
# First page
page = query_session(project_path=..., session_id=..., limit=50)

# Process page["messages"]; check page["page_info"]["has_more"]

# Resume: echo cursor AND snapshot_at back unchanged
page2 = query_session(
    project_path=..., session_id=...,
    cursor=page["page_info"]["next_cursor"],
    snapshot_at=page["page_info"]["snapshot_at"],
)
```

When `page_info.next_cursor is None` and `has_more is False`, you have
seen everything in the snapshot. Stop.

## Cursor type

The cursor is an **opaque byte offset** into the JSONL file. Agents
should never interpret or arithmetic on it -- just round-trip it.

JSONL session files are **append-only**: existing records never move.
This makes byte cursors stable forever. A cursor returned in page N is
still valid in page N+M even if the file has grown in between.

## Modes

| Mode | When to use | Behavior |
|------|-------------|----------|
| `snapshot` (default) | Reading a session's history | Server pins to current EOF on the first call and returns it as `page_info.snapshot_at`. Subsequent pages with the same `snapshot_at` will not advance past that ceiling. Agents see a consistent view that excludes records appended mid-traversal. |
| `live` | Tailing a session as it grows; orchestrating around a subagent | No pinning. Each call reads to current EOF. `has_more=False` means "nothing more right now" -- re-issue with the same cursor later to pick up new records. |

The two modes share the same cursor format, so a workflow can switch
between them without rebuilding state.

## Tools that paginate

| Tool | Items returned | Per-item cursor |
|------|----------------|-----------------|
| `query_session` | `messages` | implicit (use page boundary) |
| `search_session` | `matches` | `match_cursor` per match |
| `get_user_prompts` | `prompts` | `match_cursor` per prompt |

`get_session_summary` does **not** paginate; instead its potentially-large
arrays (`user_prompts`, `files_modified`, `files_read`, `errors`) are
opt-in via `include=[...]` and capped via `array_limit=N`. Each capped
section returns `{items, total, truncated}` so agents know to use a
dedicated paginated tool for full enumeration.

`get_session_status`, `validate_dispatch`, `get_last_tool_call`,
`wait_for_activity_tool`: small responses; no pagination, but they all
include `file_state` for cheap freshness checks (`size_bytes` + `mtime`
acts as a pseudo-ETag -- if unchanged since last call, nothing to do).

## Envelope

Every paginated response has a `page_info` field with this shape:

```json
{
  "cursor_start": 12345,
  "cursor_end": 18992,
  "next_cursor": 18992,
  "has_more": true,
  "mode": "snapshot",
  "snapshot_at": 339862,
  "page_bytes": 6647,
  "page_messages": 8,
  "page_hash": "sha1:abcd...",
  "file_state": {
    "size_bytes": 339862,
    "mtime": "2026-04-18T04:50:05.624000+00:00"
  },
  "stop_reason": "limit"
}
```

| Field | Meaning |
|-------|---------|
| `cursor_start` / `cursor_end` | Byte range scanned by this page (inclusive start, exclusive end). |
| `next_cursor` | Pass back as `cursor=` for the next page. `null` when `has_more=False`. |
| `has_more` | `True` if more records exist within the snapshot (snapshot mode) or current EOF (live mode). |
| `mode` | The mode this page was served in. |
| `snapshot_at` | Snapshot ceiling for this read. Echo back on subsequent calls. `null` in live mode. |
| `page_bytes` / `page_messages` | Size of this page. |
| `page_hash` | SHA1 of the raw line bytes returned. Useful for retry idempotency / dedup. |
| `file_state.size_bytes` / `file_state.mtime` | Cheap ETag. If unchanged since your last call, the file hasn't grown -- you can skip re-querying. |
| `stop_reason` (v0.4.0) | Why THIS page ended: `eof` (done -- reached ceiling/EOF), `limit` (message limit), `scan_cap` (raw-scan byte cap), `response_budget` (accumulated payload hit `max_response_bytes`). Anything other than `eof` implies `has_more=True`. |

## Filter semantics

Filters (e.g. `message_types`, `since_timestamp`, `query`) decide which
records to **return**, not which records to **scan**. The cursor always
advances over scanned bytes regardless of match.

A page may legitimately return zero items while reporting `has_more=True`
and a higher `next_cursor` -- meaning the reader scanned forward past
non-matching records but didn't fill the limit window. Just keep
paginating.

## Live-tail / monitor pattern

```python
cursor = None
while True:
    activity = wait_for_activity_tool(session_path=..., timeout_seconds=30)
    if activity["status"] == "timeout":
        continue
    page = query_session(
        project_path=..., session_id=...,
        mode="live",
        cursor=cursor,  # last EOF we processed; None on first iteration
    )
    for msg in page["messages"]:
        process(msg)
    cursor = page["page_info"]["cursor_end"]
```

`wait_for_activity_tool` returns the new EOF as `cursor`, so the natural
workflow is wait -> query -> process -> wait, all on the same opaque
byte offset.

## Self-query consideration

When an agent queries the very session it is writing, snapshot mode
prevents the agent from chasing its own tail: each `query_session` call
between the agent's own writes still sees the same ceiling. If the
agent actually wants to see its own writes appear, switch to
`mode="live"` explicitly.

## What replaced the old `last_n` / `max_results` / `total_*` fields

| Old | New |
|-----|-----|
| `last_n` (query_session) | `cursor` + `limit`; "give me the last 10" = `mode="snapshot"` then walk to the end |
| `max_results` (search_session) | `limit` |
| `context_messages` (search_session) | Removed. Use `query_session(cursor=match_cursor)` for context around any match. |
| `total_session_messages` (search_session) | `page_info.file_state` for size; iterate to count |
| `total_prompts` (get_user_prompts) | iterate pages to count, or use `get_session_summary` with `include=["counts"]` |
| `index` (per-message list position) | `match_cursor` (byte offset) |

This is a clean break introduced in v0.2.0 -- there is no compatibility
shim. Agents that need backward compatibility should pin to v0.1.x.

## v0.3.0 changes (polish pass)

Additional breaking changes layered on top of v0.2:

| Old (v0.2) | New (v0.3) |
|-----------|------------|
| `get_last_tool_call(session_file: str)` | `get_last_tool_call(session_id: str, project_path: Optional[str] = None)` -- interface normalized to match the other tools |
| `wait_for_activity_tool(session_path: str)` | `wait_for_activity_tool(session_id: str, project_path: Optional[str] = None, ...)` -- same |
| `list_sessions(max_sessions=N)` grouped response: `{total_projects, total_sessions, projects: {path: {encoded_dir, sessions: [...]}}}` | `list_sessions(limit=N, cursor=...)` flat response: `{sessions: [{session_id, project_path, encoded_dir, ...}], page_info}` -- clients that want per-project grouping regroup client-side |

Non-breaking additions in v0.3:

- `max_message_bytes` parameter (default 65536 = 64 KB) on
  `query_session` and `search_session`. Only applied when
  `format="full"`. Oversized `content` is replaced with a sentinel:
  `{"_truncated": true, "_preview": str, "_original_bytes": int}`.
  Pass `max_message_bytes=None` to disable -- useful for drilling into
  a specific match with `cursor=match_cursor, limit=1`.
- `get_session_summary` in batch mode defaults `array_limit=10`
  (down from 50 in single mode). Pass an explicit integer to override.
- `validate_dispatch` docstring documents the
  `file_state.size_bytes` -> `query_session(cursor=..., mode="live")`
  pattern for fetching just-delivered messages.

## v0.4.0 changes (text tier + anti-full-log guardrails)

See ADR-013 for rationale. Summary:

- **`format="text"`** on `query_session` / `search_session`: FULL
  extracted text per record (prose, tool inputs, tool-result text) with
  none of the raw-record envelope (usage blocks, thinking signatures,
  parent UUIDs). This is the intended tier for reading what happened in
  a session; `full` is for drilling into single records. `query_session`
  additionally takes `include_thinking=True` to include thinking-block
  content (signatures never).
- **`max_response_bytes`** (default 65536) on both tools: total-page
  payload budget for content-bearing formats (`text`/`full`). The page
  ends early at the budget with `page_info.stop_reason="response_budget"`;
  at least one message is always returned. This is the guard that stops
  `limit x max_message_bytes` from multiplying into a multi-MB response.
- **`page_info.stop_reason`** on every paginated envelope (see table).
- **`match_cursor` on every `query_session` row** (all formats), matching
  search_session/get_user_prompts -- any row can be re-fetched whole via
  `cursor=match_cursor, limit=1, format='full', max_message_bytes=None`.
- **Self-describing truncation**: summary/text rows that were cut carry
  `preview_truncated`/`text_truncated` + `full_chars`; responses with any
  truncation carry a top-level `hint` naming the escalation path.
- **Match-centered search previews**: `search_session` summary previews
  center on the first match occurrence (head-of-message previews could
  miss the hit entirely) and carry `match_count`.
- **Facet-aware `message_types`**: `"assistant"` also matches assistant
  records whose prose shares a record with a `tool_use` block (the
  derived type collapses those to `tool_use` only); `"user"` likewise
  for records with real user content.
- **Timestamp honesty**: records without a parseable timestamp render
  `ago: null` / `timestamp: null` instead of a `now()` fallback that
  displayed months-old records as "0s ago".
- **`max_message_bytes` fix**: the v0.3 cap checked top-level `content`,
  which Claude Code records don't use (payload lives at
  `message.content`) -- it never fired in practice. It now measures the
  whole serialized record.
- `wait_for_activity_tool(since_cursor=...)` is now implemented
  (size-based wait; was documented-but-inert in v0.3).
- `query_session.project_path` is now optional (falls back to scanning
  `~/.claude/projects/`, matching every other tool).
