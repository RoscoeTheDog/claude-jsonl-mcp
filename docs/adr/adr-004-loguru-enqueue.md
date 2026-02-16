# ADR-004: Loguru enqueue=True

**Status**: Accepted
**Date**: 2025-12

## Decision

Use Loguru with `enqueue=True` for all file-based logging in service and daemon contexts.

## Context

The Windows service runs logging from multiple threads (service thread, dispatcher thread, worker monitoring). Standard logging can deadlock or corrupt log files in multi-threaded service contexts.

## Rationale

- `enqueue=True` routes all log writes through a thread-safe queue
- Prevents deadlocks when logging from signal handlers or service callbacks
- Async-safe: works correctly with asyncio event loops
- File rotation (`10 MB`, retention `3`) prevents unbounded log growth
- Consistent format across all components

## Implementation

- `dispatcher.py:L170-177`: Dispatcher logging with enqueue
- `server.py:L1643-1650`: Server logging with enqueue
- Both use identical format: `{time} | {level} | {name}:{function}:{line} | {message}`
