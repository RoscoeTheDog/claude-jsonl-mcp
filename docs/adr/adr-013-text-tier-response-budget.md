# ADR-013: Text Tier + Response Budget (anti-full-log doctrine)

**Status**: Accepted
**Date**: 2026-08

## Decision

1. Add `format="text"` to `query_session`/`search_session`: full extracted
   text per record, no raw-record envelope.
2. Budget every content-bearing page with `max_response_bytes` (default
   64 KB) and report `page_info.stop_reason` so early stops are visible.
3. Make every truncation self-describing in-band (`preview_truncated` /
   `text_truncated` + `full_chars` + a top-level `hint`).

## Context

A live audit (2026-08-31, gitnexus session archaeology) showed an agent
using this server correctly per its defaults and still falling back to
raw `python` JSONL parsing. Root causes, verified against the code:

- The format ladder was summary (~100-char preview) -> compact (metadata
  only, **no content**) -> full (**entire raw record**, including ~8KB
  base64 thinking-signature blobs and usage envelopes per assistant
  message). The most common need — "read what was said/done, whole" —
  had no tier. For extracting 9 prose messages, `full` would have cost
  ~10x the payload of the text actually wanted; the raw-parse fallback
  was genuinely the cheaper call, which is a design failure for a server
  whose purpose is being the go-to log reader.
- Truncated previews ended in a bare `...` — indistinguishable from
  prose. The agent concluded "the data isn't available" rather than
  "ask for more". A tool's default tier must say when it is hiding
  something and name the escalation, in the response itself (tool
  descriptions don't reach every client harness; the response does).
- Nothing capped the *total* response: `limit=50 x max_message_bytes=64KB`
  could legally emit a 3.2 MB page in `format="full"`. Pulling an entire
  session JSONL through an agent context should be nearly impossible to
  do by accident.

## Rationale

- **Text tier**: agents overwhelmingly want content, not envelopes.
  Extraction reuses the search-text walker; thinking content is opt-in
  (`include_thinking`), signatures are never included.
- **Response budget over parameter policing**: rather than clamping
  `limit` per format (surprising, easy to litigate), one budget bounds
  the actual quantity that matters — bytes returned — uniformly, with
  a progress guarantee (>=1 message per page) and an honest
  `stop_reason`. Raising the budget is a deliberate, visible act.
- **The whole-log workflow is intentionally multi-call**: sequential
  budgeted pages with `stop_reason` telling the agent it is doing
  something expensive. The efficient paths are filters + search +
  match_cursor drill-down, which the row-level `match_cursor` (now on
  every query row too) makes uniform.

## Consequences

- `format="full"` responses shrink drastically once `max_message_bytes`
  actually fires (the v0.3 check read top-level `content`; Claude Code
  records keep payloads at `message.content`, so the cap had never
  fired — fixed here, and the sentinel now reflects whole-record size).
- Existing v0.3 clients keep working: new fields are additive, `full`
  stays available, defaults only bound size, never remove capability
  (every cap has an explicit escape hatch: `max_message_bytes=None`,
  larger `max_response_bytes`, `limit=1` drill-downs).
- `page_hash` still hashes raw line bytes; budget stops do not affect
  retry idempotency.

## Implementation

- `pagination.py`: `response_byte_budget` in `read_page`, `stop_reason`
  in `PageInfo`, whole-record `_maybe_truncate_content`.
- `server.py`: `_extract_text_blocks`, `_match_window`, `_preview_meta`,
  `_record_matches_types`, `_content_hint`; tier wiring in
  `query_session`/`search_session`; truncation meta in
  `get_user_prompts`.
