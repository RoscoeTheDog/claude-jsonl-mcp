# ADR-008: Dynamic Port Fallback

**Status**: Superseded (2026-10-14) by the daemon-service 8.0.0 adoption: the server snippet's readiness gate refuses an occupied port with exit 48 and the dispatcher's backoff restarts it; clients are registered at a fixed port.
**Date**: 2026-02

## Decision

When the configured port is unavailable at server startup, automatically scan for the next available port in a 100-port range and write the actual port to a status file.

## Context

Port conflicts can occur when multiple instances start simultaneously, when a previous instance is still in TIME_WAIT, or when another application uses the same port. Previously, port conflicts caused a hard exit (code 48).

## Rationale

- Try configured port first (default: 8422)
- On EADDRINUSE, scan ports `configured+1` through `configured+100`
- Write actual bound port to `server_status.json` in logs directory
- Log the fallback prominently so operators can identify the actual port
- Exit only if no port in the entire range is available

## Implementation

- `server.py:main()`: Pre-flight bind check with fallback loop
- `server.py:_write_port_status()`: Writes `{"port": N, "status": "starting"}` to logs dir
- `cli/setup.py:find_available_port()`: Reusable port scanning utility (used at setup time)

## Trade-offs

- Dynamic ports complicate client discovery (Claude Code config points to fixed port)
- Mitigated by status file and prominent logging
- In practice, fallback is rare -- only triggers on actual conflict
