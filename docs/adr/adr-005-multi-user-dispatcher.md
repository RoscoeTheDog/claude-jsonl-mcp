# ADR-005: Multi-User Dispatcher

**Status**: Accepted
**Date**: 2026-01

## Decision

Use a single Windows service with a multi-user dispatcher that spawns per-user MCP server worker processes.

## Context

On multi-user Windows systems (RDP, shared workstations), each user needs an independent MCP server instance with isolated config, logs, and port binding.

## Rationale

- Single service (`claude-jsonl-mcp-daemon`) running as LocalSystem
- Dispatcher uses WTS API to detect session logon/logoff events
- Per-user workers launched via `CreateProcessAsUser` in the user's security context
- Each worker reads the user's own config.json for port/host/enabled settings
- Workers are monitored, restarted on crash, and stopped on user logoff

## Implementation

- `daemon/dispatcher.py`: `MultiUserDispatcher` class
- `daemon/dispatcher.py:L300-325`: `_create_worker()` resolves user paths and token
- `daemon/dispatcher.py:L327-404`: `_start_worker()` uses `CreateProcessAsUser`
- `daemon/dispatcher.py:L266-298`: `_enumerate_existing_sessions()` catches pre-existing logins
- `daemon/windows_service.py`: Routes `SERVICE_CONTROL_SESSIONCHANGE` events to dispatcher

## Alternatives Rejected

| Alternative | Reason |
|-------------|--------|
| Per-user services | Complex to manage, requires admin per user |
| Single shared server | No per-user isolation, config conflicts |
