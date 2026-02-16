# ADR-010: Tiered Response Verbosity

**Status**: Accepted
**Date**: 2026-01

## Decision

MCP tools accept a `detail` parameter with three tiers: "status" (minimal), "standard" (debugging), and "full" (all metadata).

## Context

MCP tool responses consume LLM context tokens. Full metadata on every call wastes 80-89% of tokens on fields the caller doesn't need.

## Rationale

| Tier | Fields | Token Reduction | Use Case |
|------|--------|----------------|----------|
| status | session_id, status, last_activity | ~80-89% smaller | Quick polling, batch checks |
| standard | + message_count, last_tool, status_detail | ~40-60% smaller | Debugging, monitoring |
| full | + file_path, liveness block | Baseline | Deep investigation |

- Default is "status" for minimal overhead
- Callers opt into more detail only when needed
- Backward-compatible: omitting `detail` returns minimal response

## Implementation

- `server.py:L257-326`: Applied to `get_session_status`, `get_session_summary`, `validate_dispatch`
- Each tool builds the full response internally, then filters fields based on tier
