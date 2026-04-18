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
### C3: `src/claude_jsonl_mcp/server.py` -- Add `import asyncio` and Windows event loop policy guard at module scope

- **Currently**: `server.py` lines 1-30: the stdlib import block contains `json`, `os`, `re`, `socket`, `sys`, `time` (lines 3-8) -- `import asyncio` is **absent** from the entire file (confirmed by Grep "import asyncio" in server.py returning 0 matches). Without `import asyncio`, the Windows event loop policy guard cannot be inserted. Additionally, `asyncio.set_event_loop_policy()` is never called at module scope in server.py. The Windows event loop policy is set only in `src/claude_jsonl_mcp/daemon/windows_service.py` line 172, inside the `SvcDoRun` method -- far too late for the MCP server process launched via other paths. The `anyio.run(_serve)` call will use Python's default `ProactorEventLoop` on Windows, which can produce `InvalidStateError` or signal-handler warnings with certain FastMCP/uvicorn socket operations.

- **Change**: This is a two-part change, matching the template `resources/snippets/server/mcp/server.py` lines 22 and 34-35:

  **(a) Add `import asyncio`** to the stdlib imports block. Insert it BEFORE `import json` (current line 3), maintaining alphabetical order (`asyncio` precedes `json`). Template source: template server.py:22. After insertion, the stdlib block becomes:
  ```
  import asyncio    # NEW -- inserted before import json
  import json       # was line 3
  import os         # was line 4
  import re         # was line 5
  import socket     # was line 6
  import sys        # was line 7
  import time       # was line 8
  ```

  **(b) Add the Windows event loop policy guard** at module scope, immediately after the stdlib imports and before the third-party imports block (before `import anyio`, which is currently at line 15 and will shift to line 16 after the asyncio insertion). Template source: template server.py:34-35. Insert:
  ```python
  # Windows: Use WindowsSelectorEventLoopPolicy to prevent ProactorEventLoop
  # issues. Must be set BEFORE importing fastmcp, which interacts with the
  # event loop at import time and hangs with ProactorEventLoop on some versions.
  if sys.platform == "win32":
      asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
  ```
  `sys` is already imported (line 7, shifting to line 8 after asyncio insertion) -- no additional import needed for `sys`.

- **Impact**: Reliability on Windows. `ProactorEventLoop` uses IOCP (I/O Completion Ports), which can conflict with uvicorn's socket handling and cause cryptic `RuntimeError: Event loop is closed` or signal delivery issues during tests. `WindowsSelectorEventLoopPolicy` uses the selector-based event loop which is stable for synchronous socket operations and avoids the IOCP teardown hang documented in P12 (CLAUDE.md). Setting this at module scope rather than inside `SvcDoRun` covers all server launch paths: service context, CLI launch, and direct `python -m` invocation.

#### Verification
1. On Windows, launch the server via `python -m claude_jsonl_mcp` and confirm no `ProactorEventLoop` warnings in logs.
2. Run the pytest suite with `run_pytest.py`; confirm tests complete cleanly without the IOCP teardown hang.

#### Constraint compliance
- **Liveness**: template pattern sourced from live `resources/snippets/server/mcp/server.py` lines 22 (`import asyncio`) and lines 34-35 (policy guard).
- **Property**: infra-only; no domain tool logic changed.
- **Scope**: `server.py` server bootstrap section.
- **Anti-claim**: absence of `import asyncio` in server.py confirmed by Grep "import asyncio" in server.py → 0 matches; absence of `WindowsSelectorEventLoopPolicy` in server.py confirmed by Grep "WindowsSelectorEventLoop|set_event_loop_policy" in server.py → 0 matches; presence of policy confirmed at `windows_service.py:172` by Grep.
- **Reuse**: jsonl-mcp specific.
