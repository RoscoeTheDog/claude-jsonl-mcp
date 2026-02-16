# ADR-007: WTS API Session Detection

**Status**: Accepted
**Date**: 2026-02

## Decision

Use WTS API (win32ts) for Windows session detection, /dev/console for macOS, and /run/user/{uid} for Linux. Avoid subprocess-based detection.

## Context

Session detection runs on a 3-5 second polling interval. Subprocess-based detection (query session, loginctl, who) spawns a process and parses human-readable text output on every poll.

## Rationale

### Windows (WTS API via win32ts)
- Structured data with explicit state enums (no text parsing)
- RDP-aware: handles WTSConnected state for reconnected sessions
- No subprocess overhead (~0ms vs ~50ms per poll)
- Locale-independent (query session output varies by Windows language)
- Zero new dependencies: pywin32 already required for Windows service

### Linux (/run/user/{uid})
- Pure filesystem check, no subprocess spawn
- systemd-logind backed: authoritative source for session state
- ~1ms vs ~50ms for loginctl subprocess
- Falls back to loginctl/who on non-systemd systems

### macOS (/dev/console ownership)
- stat on /dev/console gives current GUI user
- Filters system users (root, _windowserver, loginwindow)

## Implementation

- `daemon/session_detector.py`: Platform-dispatched detection
- Fallback chain: WTS API -> query session (Windows), /run/user -> loginctl -> who (Linux)
- All usernames normalized to lowercase for consistent matching
