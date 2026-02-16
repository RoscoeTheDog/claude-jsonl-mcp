# ADR-006: Perpetual Exponential Backoff

**Status**: Accepted
**Date**: 2026-02

## Decision

Use perpetual exponential backoff with a plateau for worker restart logic. Never stop retrying.

## Context

When a worker crashes repeatedly, the system needs to avoid rapid restart cycling while still eventually self-healing when the underlying issue resolves.

## Rationale

- Exponential backoff: 5s, 10s, 20s, 40s, 80s, 160s, 300s (plateau)
- At plateau, retries every 300s (5 minutes) indefinitely
- Log level escalates from WARNING to ERROR after 10 consecutive failures
- On successful recovery (port healthy), failure count resets to 0
- Never enters a terminal "open circuit" state -- always self-heals

## Implementation

- `dispatcher.py:L77-81`: Constants `BACKOFF_BASE_SECONDS=5`, `BACKOFF_MAX_SECONDS=300`, `FAILURE_ESCALATION_THRESHOLD=10`
- `dispatcher.py`: `_poll_workers()` calculates backoff per worker, schedules `next_restart_at`
- `UserWorker.consecutive_failures` tracks failure count per worker
- Reset to 0 when port check succeeds after grace period

## Supersedes

Previous implementation used `MAX_CONSECUTIVE_FAILURES=10` which terminally stopped retrying after 10 failures. This was a bug -- the worker would never self-heal.
