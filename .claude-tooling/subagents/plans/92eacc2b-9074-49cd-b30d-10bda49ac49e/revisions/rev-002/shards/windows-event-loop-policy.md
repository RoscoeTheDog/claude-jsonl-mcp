---
slug: windows-event-loop-policy
display_id: C3
file: src/claude_jsonl_mcp/server.py
lines: L1-L30
phase: 1
confidence: high
depends_on: [version-module-introduce]
shared_files:
  - src/claude_jsonl_mcp/server.py
blind_spots: []
priority: high
finding_status: missing
---
### C3: `src/claude_jsonl_mcp/server.py` — Add Windows event loop policy guard at module scope

- **Currently**: `server.py` (line 1–27) imports `asyncio` but never calls `asyncio.set_event_loop_policy()`. The Windows event loop policy is set only in `src/claude_jsonl_mcp/daemon/windows_service.py` line 172, inside the service class's `SvcDoRun` method — far too late for the MCP server process. The `anyio.run(_serve)` call at line 1777 will use Python's default `ProactorEventLoop` on Windows, which can produce `InvalidStateError` or signal-handler warnings when used with certain FastMCP/uvicorn socket operations.

- **Change**: Add the following block immediately after the imports and before any other module-level code in `server.py` (matching template `resources/snippets/server/mcp/server.py` lines 33–35):

  ```python
  # Windows: Use WindowsSelectorEventLoopPolicy to prevent ProactorEventLoop
  # issues. Must be set BEFORE importing fastmcp, which interacts with the
  # event loop at import time on some versions.
  if sys.platform == "win32":
      asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
  ```

  This must appear at module scope BEFORE the `from fastmcp import FastMCP` import line (currently line 17). Insert after the stdlib imports (line 15) and before the third-party imports block.

  Because `server.py` currently imports `sys` at line 6, no additional import is needed. `asyncio` is imported at line 5.

- **Impact**: Reliability on Windows. `ProactorEventLoop` uses IOCP (I/O Completion Ports), which can conflict with uvicorn's socket handling and cause cryptic `RuntimeError: Event loop is closed` or signal delivery issues during tests. `WindowsSelectorEventLoopPolicy` uses the selector-based event loop which is stable for synchronous socket operations and avoids the IOCP teardown hang documented in P12 (CLAUDE.md). Setting this at module scope rather than inside `SvcDoRun` covers all server launch paths: service context, CLI launch, and direct `python -m` invocation.

#### Verification
1. On Windows, launch the server via `python -m claude_jsonl_mcp` and confirm no `ProactorEventLoop` warnings in logs.
2. Run the pytest suite with `run_pytest.py`; confirm tests complete cleanly without the IOCP teardown hang.

#### Constraint compliance
- **Liveness**: template pattern sourced from live `resources/snippets/server/mcp/server.py` lines 33–35.
- **Property**: infra-only; no domain tool logic changed.
- **Scope**: `server.py` server bootstrap section.
- **Anti-claim**: absence of `WindowsSelectorEventLoop` in `server.py` confirmed by Grep returning 0 matches; presence confirmed in `windows_service.py` line 172, meaning the pattern exists in the project but at the wrong scope.
- **Reuse**: jsonl-mcp specific.
