# ADR-011: Batch Tool Design Pattern

**Status**: Accepted
**Date**: 2026-01

## Decision

MCP tools accept an optional `session_ids: list[str]` parameter to query multiple resources in a single call, reducing N round-trips to 1.

## Context

Each MCP tool call incurs protocol overhead (request/response framing, LLM context consumption). Repetitive single-item lookups waste the LLM's tool-call budget.

## Rationale

- Batch size capped at 20 items to bound response payload
- Dict keyed by resource ID for batch mode; flat dict for single mode (backward-compatible)
- Summary field in batch responses (counts by status, total)
- All IDs validated upfront before processing

## Implementation

Applied to three tools:
- `server.py`: `get_session_status(session_ids=...)` - batch status checks
- `server.py`: `validate_dispatch(session_ids=...)` - batch dispatch validation
- `server.py`: `get_session_summary(session_ids=...)` - batch summaries

Each tool dispatches internally to its single-resource handler per ID and aggregates results.
