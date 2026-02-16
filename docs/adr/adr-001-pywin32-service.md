# ADR-001: pywin32 Windows Service

**Status**: Accepted
**Date**: 2025-12

## Decision

Use pywin32 Windows Service as the primary Windows service mechanism.

## Context

The MCP daemon needs to start at boot (before user login), make network calls to local services, recover from crashes, and support per-user isolation on multi-user systems.

## Rationale

| Requirement | pywin32 Service | Task Scheduler (S4U) |
|-------------|----------------|----------------------|
| Network access | Full access | BLOCKED - S4U has no network |
| Recovery options | Granular (60s/120s/300s) | Limited |
| Boot-time start | SERVICE_AUTO_START | Login-time only |
| Per-user isolation | Dispatcher pattern | Possible but complex |

The critical factor is that S4U LogonType (Task Scheduler) cannot access the network, making it unsuitable for MCP servers.

## Implementation

- `daemon/windows_service.py`: Service class using `win32serviceutil.ServiceFramework`
- Uses `WindowsSelectorEventLoopPolicy` for non-main-thread async compatibility
- Service name: `claude-jsonl-mcp-daemon` (single, no per-user suffix)
- Service dispatches to `MultiUserDispatcher` for per-user worker management

## Alternatives Rejected

| Alternative | Reason |
|-------------|--------|
| S4U LogonType | No network access |
| NSSM | Abandoned since 2017, AV false positives |
| Task Scheduler only | No recovery options, login-time only |
