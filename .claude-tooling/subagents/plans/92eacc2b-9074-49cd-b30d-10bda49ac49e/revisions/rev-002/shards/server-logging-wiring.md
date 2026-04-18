---
slug: server-logging-wiring
display_id: C2
file: src/claude_jsonl_mcp/server.py
lines: L1699-L1709
phase: 1
confidence: high
depends_on: [usl-logging-setup, version-module-introduce]
shared_files:
  - src/claude_jsonl_mcp/server.py
  - src/claude_jsonl_mcp/logging_setup.py
blind_spots: []
priority: high
finding_status: diverged
---
### C2: `src/claude_jsonl_mcp/server.py` — Route logging through `logging_setup.setup_logging()` and add `drain_logs()` to lifespan

- **Currently**: `main()` (lines 1699–1709) configures logging by calling `logger.add(...)` inline:
  ```python
  logger.add(
      logs_dir / "mcp_server.log",
      rotation="10 MB", retention=3,
      format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level:<8} | ...",
      level="DEBUG", enqueue=True,
  )
  ```
  This bypasses `logging_setup.setup_logging()` entirely and skips: stdlib-to-loguru interception (`InterceptHandler`), request-ID patching, the domain-only console filter, and the `_logging_configured` idempotency guard. Additionally, the lifespan `finally` block (lines 71–79) does not call `drain_logs()`, so the enqueue=True async queue is never flushed before process exit.

- **Change**:

  **Part A — Replace inline `logger.add()` in `main()` with `setup_logging()` call** (lines 1699–1709 in server.py):

  ```python
  from .logging_setup import setup_logging
  setup_logging(
      package_name="claude_jsonl_mcp",
      log_dir=logs_dir,
      service_mode=True,  # suppress console when stderr unavailable
  )
  ```

  Remove the inline `logger.add()` block. The `service_mode=True` flag tells `setup_logging()` to skip the console sink when stdout is unavailable (matching the existing comment "Configure file-based logging so output is captured even when stderr is not visible").

  **Part B — Add `drain_logs()` call in the lifespan `finally` block** (after line 79, inside `finally:`):

  The `lifespan()` async context manager's `finally` block currently only stops the OTel receiver. Add at the end of the `finally` block:
  ```python
  from .logging_setup import drain_logs
  drain_logs()
  ```

  This must be the last statement in `finally` so cleanup actions (e.g., stopping the OTel receiver) are still logged before the queue drains. The template's pattern (`server.py` lines 144–146) places `drain_logs()` as the last statement in the lifespan shutdown scope, outside any adopter-owned marker region.

- **Impact**: Reliability + observability. After this change: uvicorn and FastMCP internal logs will be captured in the JSONL log file via `InterceptHandler` (they currently go to stdlib stderr, invisible in service context). The `_logging_configured` guard prevents duplicate sinks if `setup_logging()` is called more than once during process lifetime. `drain_logs()` ensures the 10-second window of log records emitted during OTel receiver shutdown is not silently dropped.

#### Verification
1. Run the service and inspect `logs/mcp_server.log` — confirm uvicorn access log lines (e.g., `uvicorn.access`) appear in the JSONL file.
2. Trigger a clean service shutdown; confirm the shutdown log messages (e.g., "OTel receiver stopped") appear in the log file and are not truncated.
3. Call `setup_logging()` twice (e.g., via `get_settings()` reload path); confirm no duplicate sinks are created.

#### Constraint compliance
- **Liveness**: template pattern sourced from live `resources/snippets/server/mcp/server.py` lines 51–72 and 144–146.
- **Property**: call-site update only — tool bodies are untouched. `lifespan()` change adds `drain_logs()` after the adopter-owned OTel shutdown, not inside it.
- **Scope**: `src/claude_jsonl_mcp/server.py` bootstrap section is in-scope.
- **Anti-claim**: absence of `drain_logs` in server.py confirmed by Grep returning 0 matches; absence of `from.*logging_setup import` in server.py confirmed by Grep returning 0 matches.
- **Reuse**: jsonl-mcp specific.
