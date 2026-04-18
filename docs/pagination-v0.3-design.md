# Pagination v0.3 Design

Status: **DRAFT** — design only, no implementation yet.

This doc specifies the audit-driven polish pass following v0.2.0. Each
section is independently implementable and listed in priority order.
The full set is a breaking change → **v0.3.0**, but individual items
could ship as minor bumps if scope is trimmed.

## Scope at a glance

| # | Change | Priority | Breaking? |
|---|--------|----------|-----------|
| 1 | Per-message byte cap on `format="full"` | HIGH | No (additive param, new default) |
| 2 | Normalize inputs to `session_id` everywhere | HIGH | Yes (two tools) |
| 3 | `list_sessions` pagination | MEDIUM | Yes (response shape) |
| 4 | Batch-mode array limit guard | MEDIUM | No (new default, override allowed) |
| 5 | Reverse pagination mode | OPTIONAL | No (additive) |
| 6 | `validate_dispatch` cursor exposure | N/A | Already satisfied by `file_state.size_bytes` |

---

## 1. Per-message byte cap on `format="full"` (HIGH)

### Problem

A single `tool_result` carrying a large Read/Bash output can be
500 KB+. Current `byte_limit` (32 KB) is a page-level cap with
"include at least one record before backing off" logic. Result: one
huge message escapes the cap entirely, potentially blowing an agent's
context in a single tool call.

Formats `summary` and `compact` are already bounded (previews, no raw
content). Only `full` carries the raw `content` dict, so the cap only
needs to apply there.

### Design

Add `max_message_bytes: int | None = 65536` (64 KB) to:

- `pagination.read_page()` — enforced only when `return_raw_content=True`.
- `query_session(..., format="full", max_message_bytes=N)`
- `search_session(..., format="full", max_message_bytes=N)`
- `get_user_prompts(..., max_chars=...)` — unchanged (already preview-bounded).

`None` = unlimited (escape hatch for agents fetching one specific
message in full).

**Truncation shape** (clean sentinel, preserves JSON schema):

```json
{
  "type": "tool_result",
  "timestamp": "...",
  "tool_id": "toolu_abc",
  "content": {
    "_truncated": true,
    "_original_bytes": 512340,
    "_preview": "{\"type\": \"tool_result\", \"content\": \"first 64KB..."
  }
}
```

Agents recognize `_truncated` sentinel in `content`, and if they want
the full message, re-issue with the match-cursor and `max_message_bytes=None`:

```python
# search finds a big match
matches = search_session(session_id, query="...", format="full")
for m in matches["matches"]:
    if m["content"].get("_truncated"):
        full = query_session(
            session_id=..., project_path=...,
            cursor=m["match_cursor"], limit=1, format="full",
            max_message_bytes=None,
        )
        # full["messages"][0] has the real content dict
```

### Rationale

- Cheap default (64 KB per message) protects the common case without
  forcing agents to learn a new tool.
- Escape hatch (`None`) preserves the ability to get the full payload
  when the agent has deliberately drilled in.
- Sentinel preserves JSON type safety — `content` stays a dict, agents
  don't need to handle two different shapes for "content is text" vs
  "content is dict."

### Interaction with page-level `byte_limit`

Per-message cap applies **before** the page-level `byte_limit` check,
so `byte_limit=32768` and a single 200 KB message now produces a page
with one truncated record (64 KB), `bytes_consumed ≈ 64 KB`, and
subsequent records continue filling the page normally.

### Test additions

- Message exceeding `max_message_bytes` returns the sentinel, and the
  cursor still points to the NEXT message (not into the middle of the
  truncated one).
- `max_message_bytes=None` returns the full content.
- Agent workflow: find truncated match → re-query with
  `max_message_bytes=None` → full content.

---

## 2. Normalize inputs to `session_id` everywhere (HIGH)

### Problem

Three input conventions across 9 tools:

| Tool | Input |
|------|-------|
| `query_session`, `search_session`, `get_user_prompts`, `get_session_summary`, `get_session_status`, `validate_dispatch` | `session_id` + optional `project_path` |
| `get_last_tool_call` | `session_file` (raw path) |
| `wait_for_activity_tool` | `session_path` (raw path) |

Agents using `search_session` to find a match get a `match_cursor` + 
implicit `session_id` context, but to fetch the last tool call they
have to construct a path. Error-prone and inconsistent.

### Design

Change the two outlier tools to accept the canonical pair:

```python
def get_last_tool_call(
    session_id: str,
    project_path: str | None = None,
) -> dict:
    ...

async def wait_for_activity_tool(
    session_id: str,
    project_path: str | None = None,
    timeout_seconds: float | None = None,
    min_messages: int = 1,
    poll_interval: float | None = None,
    since_cursor: int | None = None,
) -> dict:
    ...
```

Both internally resolve via the existing
`get_session_file_path(session_id, project_path)` (fast path if
project_path given) + `find_session_file(session_id)` fallback (scans
all projects).

### Breaking-change impact

- Any caller passing raw paths breaks.
- `wait_for_activity_tool` is relatively new; raw-path callers unlikely.
- `get_last_tool_call` raw-path callers need to be audited — the tool
  was originally designed for external orchestrators that might only
  have the path, not the session_id. For those callers, we can keep a
  thin `get_last_tool_call_by_path(session_file)` compat shim OR require
  them to do `session_id = Path(session_file).stem` themselves (which
  is always correct for Claude's naming convention).

Recommendation: no compat shim. The `Path(session_file).stem` migration
is trivial and the cleaner long-term surface is worth the small break.

### Docs note

`docs/pagination.md` gets a section: *"All session-read tools take
`session_id: str` + optional `project_path: str`. The server resolves
to the JSONL file internally. Raw path inputs were removed in v0.3."*

---

## 3. `list_sessions` pagination (MEDIUM)

### Problem

No cap on aggregate response size. Currently: N projects × `max_sessions=50`
× ~100 bytes/entry = unbounded linear growth with the user's project
tree. On a heavy workstation this is already 5–10 KB; easily hits 100 KB.

### Design

Flatten to a single paginated list; drop per-project grouping. Agents
who want grouping can group on the client side or call a new
`list_projects()` tool (separate future addition).

**Cursor semantics**: simple integer index into the sorted session list.
Unlike file-based tools, there's no append-only invariant — new sessions
can appear between calls. So **live-only**; no snapshot mode.

**Response shape:**

```json
{
  "sessions": [
    {
      "session_id": "665230d5-...",
      "project_path": "C:/Users/Admin/Documents/GitHub/claude-jsonl-mcp",
      "encoded_dir": "C--Users-Admin-...-claude-jsonl-mcp",
      "last_modified": "2026-04-18T00:50:32Z",
      "size_bytes": 339862,
      "size_kb": 331.9
    }
  ],
  "page_info": {
    "cursor_start": 0,
    "cursor_end": 50,
    "next_cursor": 50,
    "has_more": true,
    "mode": "live",
    "snapshot_at": null,
    "page_items": 50,
    "page_hash": "sha1:..."
  }
}
```

**Parameters:**

```python
def list_sessions(
    days: int = 7,
    project_filter: str | None = None,
    limit: int = 50,                  # was max_sessions
    cursor: int | None = None,        # index into sorted list
) -> dict:
    ...
```

Sort order: by `last_modified` desc, session_id asc (tiebreaker).

### Tradeoffs

- **Pro**: uniform envelope across all tools; bounded response.
- **Con**: agents that assumed grouped-by-project output need to regroup.
  But that grouping was a presentation concern, and the response carried
  `project_path` + `encoded_dir` per entry anyway.

### Test additions

- Single-project workstation: walks cleanly to `has_more=false`.
- Multi-project: cursor advances across project boundaries with no
  duplicates or gaps.
- `project_filter="foo"` still paginates correctly.

---

## 4. Batch-mode array limit guard (MEDIUM)

### Problem

`get_session_summary(session_ids=[s1, ..., s20], include=["user_prompts", "files_modified", "files_read", "errors"], array_limit=50)`
returns 20 × 50 = 1,000 array items per section × 4 sections = 4,000
items in a single response. Each item is small (~200 chars) but
aggregate is 200–800 KB.

### Design

In batch mode (`session_ids` provided, single mode unchanged):

- If `array_limit` was not explicitly set, default to 10 instead of 50.
- If caller passes `array_limit > 10`, honor it but the caller has made
  an informed choice.

Implementation:

```python
BATCH_DEFAULT_ARRAY_LIMIT = 10

def get_session_summary(
    session_id: str = "",
    project_path: str | None = None,
    session_ids: list[str] | None = None,
    include: list[str] | None = None,
    array_limit: int | None = None,   # None = auto
) -> dict:
    if array_limit is None:
        array_limit = BATCH_DEFAULT_ARRAY_LIMIT if session_ids else 50
    ...
```

### Rationale

- Batch mode is a size multiplier; the sensible default is lower.
- Not a hard restriction — agents with legitimate need can override.
- `array_limit=None` (auto) makes intent-reading easy at call sites.

### Test additions

- Batch mode without explicit `array_limit` caps arrays at 10.
- Batch mode with `array_limit=50` honors it (no clamp).
- Single mode unchanged at 50 default.

---

## 5. Reverse pagination mode (OPTIONAL)

### Problem

Current pagination is forward-only. "Tail from EOF" is a useful
primitive and would let us delete `get_last_tool_call` entirely, or
replace it with `query_session(reverse=True, limit=N, message_types=...)`.

### Design

Add `reverse: bool = False` to `pagination.read_page()`:

- `cursor=None` + `reverse=True` → start at EOF.
- `cursor=N` + `reverse=True` → start at byte N and scan backward.
- Returned messages in reverse chronological order.
- `next_cursor` points to the byte offset BEFORE the earliest line
  returned (for resuming backward).

Propagate to `query_session`, `search_session`.

### Implementation complexity

JSONL is line-delimited but there's no efficient backward line iteration
primitive. Options:

- **Buffered tail**: seek to `EOF - buffer` (e.g., 64 KB), read chunk,
  split on newlines, take last N. If the chunk is too small, double
  buffer size and retry. Good for small tails.
- **Reverse linear scan**: iterate forward from start, keep a ring
  buffer of last N. O(file_size) regardless of tail size. Simple but
  slow on huge files.
- **Index**: maintain a byte-offset index per session. Heavy; session
  files are usually small enough not to warrant it.

For first implementation: **buffered tail** with 64 KB initial buffer,
doubles up to file size. Covers 99% of use cases cheaply.

### Decision

Defer to v0.3.1 or later unless an actual pain point surfaces.
`get_last_tool_call` works today; its interface inconsistency is
addressed by #2 (normalize to session_id). The value of reverse mode
is mostly cleanup (deletes ~40 lines of tool code) rather than a new
capability.

---

## 6. `validate_dispatch` cursor exposure

### Status: already satisfied

`validate_dispatch` response includes `file_state: {size_bytes, mtime}`
as of v0.2.0. The `size_bytes` value IS the cursor — pass it to
`query_session(cursor=file_state.size_bytes, mode="live")` to fetch
anything appended after the validation checkpoint.

Recommendation: no code change; **add a docstring example** to
`validate_dispatch` showing the pattern:

```python
v = validate_dispatch(session_id=..., level=5)
if v["valid"]:
    new_messages = query_session(
        project_path=..., session_id=...,
        cursor=0,                        # from start of session
        mode="live",
    )
    # Or to get just messages delivered DURING validation:
    # cursor=snapshot_before_dispatch_started
```

---

## Breaking change summary (if all items ship as v0.3.0)

| Tool | Change |
|------|--------|
| `get_last_tool_call` | `session_file` → `session_id` + optional `project_path` |
| `wait_for_activity_tool` | `session_path` → `session_id` + optional `project_path` |
| `list_sessions` | Grouped response → flat + paginated; `max_sessions` → `limit` |
| `query_session` | New `max_message_bytes` param (default 65536) affects `format="full"` payload shape when a message exceeds cap |
| `search_session` | Same |
| `get_session_summary` | `array_limit` default lowered to 10 in batch mode |

Non-breaking additions:

- Reverse mode on pagination (if implemented in v0.3)
- Docstring examples on `validate_dispatch`

## Migration path

v0.2 → v0.3 migration is mechanical:

```diff
- get_last_tool_call(session_file=str(path))
+ get_last_tool_call(session_id=path.stem)

- wait_for_activity_tool(session_path=str(path))
+ wait_for_activity_tool(session_id=path.stem)

- list_sessions(max_sessions=50)
+ list_sessions(limit=50)  # now returns {sessions, page_info} not {projects}

# format="full" callers: add explicit max_message_bytes=None if they
# want the old unlimited behavior (otherwise they get sentinel truncation
# on large messages, which is probably what they want anyway).
```

## Implementation order

If green-lit, ship in this order (each independently testable):

1. **#1 per-message byte cap** — highest safety value, additive, no breakage besides the defaulted cap
2. **#4 batch array guard** — additive, no breakage
3. **#2 interface normalization** — breaking for 2 tools, but small blast radius
4. **#3 list_sessions pagination** — bigger response-shape change
5. **#5 reverse mode** — optional; defer unless prioritized
