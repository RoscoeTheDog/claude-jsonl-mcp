# ADR-002: Config-Based Daemon Control

**Status**: Accepted
**Date**: 2025-12

## Decision

Control daemon start/stop via `daemon.enabled` in config.json rather than service start/stop commands.

## Context

Starting/stopping a Windows service requires admin privileges. Users need a way to enable/disable their MCP server without elevation.

## Rationale

- Config file changes don't require admin privileges
- Atomic state: `enabled: true/false` is unambiguous
- Supports remote control (edit config file, daemon polls and reacts)
- Per-user: each user has their own config.json with independent `enabled` flag
- The bootstrap/dispatcher polls for config changes every 3 seconds (`config_poll_seconds`)

## Implementation

- `config.py`: `DaemonConfig.enabled` field (default: `True`)
- `daemon/bootstrap.py`: Polls config, starts/stops server based on `enabled`
- `daemon/dispatcher.py`: `_start_worker()` checks `settings.daemon.enabled` before spawning
- `cli/config.py`: CLI commands to toggle enabled status
