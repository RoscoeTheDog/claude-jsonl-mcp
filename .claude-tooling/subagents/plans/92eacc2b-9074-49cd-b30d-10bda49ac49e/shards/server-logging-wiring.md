---
slug: server-logging-wiring
display_id: C2
file: src/claude_jsonl_mcp/server.py
lines: L37-L80 (lifespan), L1699-L1709 (main)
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
### C2: `src/claude_jsonl_mcp/server.py` -- Route logging through `logging_setup.setup_logging()` and add `drain_logs()` to lifespan

- **Currently**:
  - `main()` (lines 1699-1709) configures logging by calling `logger.add(...)` inline, bypassing `logging_setup.setup_logging()` entirely and skipping: stdlib-to-loguru interception (`InterceptHandler`), request-ID patching, the domain-only console filter, and the `_logging_configured` idempotency guard.
  - `lifespan()` (lines 37-80, decorated with `@asynccontextmanager`) uses a **code-after-yield** structure: OTel startup code (lines 43-67) runs before `yield {"otel_receiver": receiver}` (line 70), and OTel shutdown code (lines 72-79) runs after the yield in plain function body -- NOT inside a `try:`/`finally:` block. The template's `_server_lifespan` (template server.py:110-147) uses `try: yield` / `finally:` exclusively. Because jsonl-mcp's lifespan has no `finally:` block, the async log queue is never flushed before process exit.

- **Change**:

  **Part A -- Replace inline `logger.add()` in `main()` with `setup_logging()` call** (lines 1699-1709):

  Replace the inline `logger.add(...)` block with:
  ```python
  from .logging_setup import setup_logging
  setup_logging(
      package_name="claude_jsonl_mcp",
      log_dir=logs_dir,
      service_mode=True,
  )
  ```
  The `service_mode=True` flag tells `setup_logging()` to skip the console sink when stderr is unavailable (matching the existing comment at that call site). Remove the entire inline `logger.add()` block.

  **Part B -- Restructure lifespan to try/finally and add `drain_logs()`** (lines 37-80):

  This is a two-step change, mirroring the template's `_server_lifespan` pattern (template server.py:110-147):

  **(b-i) Restructure**: The pre-yield OTel startup code (lines 43-67: `global _otel_receiver`, `receiver = None`, and the `if settings.otel.enabled:` block) stays ABOVE the new `try:` block, unchanged. Move the `yield {"otel_receiver": receiver}` (currently line 70) into a `try:` block. Move the post-yield OTel shutdown code (currently lines 72-79: `if receiver is not None: ...`) into the `finally:` block of that same `try:` statement. The yield value `{"otel_receiver": receiver}` is preserved as-is.

  **(b-ii) Add `drain_logs()`**: Add the following as the LAST statement inside the new `finally:` block, after the OTel receiver shutdown logic:
  ```python
  from .logging_setup import drain_logs
  drain_logs()
  ```
  This must be the last statement so OTel shutdown log messages (e.g., "OTel receiver stopped") are still captured before the queue is flushed. The template places `drain_logs()` in the same position (template server.py:145-146).

  The resulting lifespan shape mirrors template server.py:131-146:
  ```
  # startup code (pre-yield, unchanged lines 43-67)
  ...
  try:
      yield {"otel_receiver": receiver}      # was line 70
  finally:
      # OTel shutdown (was lines 72-79, moved inside finally:)
      if receiver is not None:
          ...
      from .logging_setup import drain_logs
      drain_logs()    # new -- last statement in finally
  ```

- **Impact**: Reliability + observability. After Part A: uvicorn and FastMCP internal logs will be captured in the log file via `InterceptHandler`; the `_logging_configured` guard prevents duplicate sinks if `setup_logging()` is called more than once. After Part B: the lifespan now always flushes the async log queue on shutdown, including on cancellation -- matching the template's "always-drain-logs-on-shutdown" guarantee.

- **Risks**: The code-after-yield-to-try/finally restructuring changes cancellation semantics. In the current code-after-yield form, the post-yield OTel shutdown code (lines 72-79) does NOT run if an exception propagates upward through the `async with` exit -- the generator is simply discarded. With `try: yield / finally:`, the `finally:` block ALWAYS runs, including on cancellation. This is the template's intended behavior and is the "always-drain-logs-on-shutdown" guarantee. The OTel shutdown's inner `try/except Exception` (lines 74-79) ensures that any `receiver.stop()` failure does not block the drain.

#### Verification
1. Run the service and inspect `logs/mcp_server.log` -- confirm uvicorn access log lines (e.g., `uvicorn.access`) appear in the log file.
2. Trigger a clean service shutdown; confirm OTel shutdown log messages appear in the log file and are not truncated.
3. Call `setup_logging()` twice (e.g., via `get_settings()` reload path); confirm no duplicate sinks are created (`_logging_configured` guard).

#### Constraint compliance
- **Liveness**: template lifespan pattern sourced from live `resources/snippets/server/mcp/server.py` lines 110-147 (`_server_lifespan` with try/finally); logging setup pattern from same file lines 50-72 and 144-146.
- **Property**: infra-only; domain tool bodies are untouched. OTel receiver shutdown logic is preserved, moved from post-yield into finally:.
- **Scope**: `src/claude_jsonl_mcp/server.py` bootstrap section is in-scope.
- **Anti-claim**: absence of `drain_logs` in server.py confirmed by Grep returning 0 matches; absence of `from.*logging_setup import` in server.py confirmed by Grep returning 0 matches; lifespan code-after-yield structure (no try/finally) confirmed by Read lines 38-80.
- **Reuse**: jsonl-mcp specific.
