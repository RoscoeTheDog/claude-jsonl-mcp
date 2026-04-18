---
slug: usl-logging-setup
display_id: C1
file: src/claude_jsonl_mcp/logging_setup.py
lines: L1-74
phase: 1
confidence: high
depends_on: []
shared_files:
  - src/claude_jsonl_mcp/logging_setup.py
blind_spots: []
priority: high
finding_status: diverged
---
### C1: `src/claude_jsonl_mcp/logging_setup.py` — Adopt USL patterns from template (full file rewrite)

- **Currently**: `logging_setup.py` (lines 1–74) contains only `setup_logging(log_level, log_dir)` and `get_logger(name)`. The file lacks: `InterceptHandler` (stdlib→loguru bridge), `new_request_context()` / `get_request_id()` (request-ID correlation via contextvars), `drain_logs()` (flush async queue on shutdown), `reconfigure_logging()` (runtime level change), `disable_logging()` / `enable_test_logging()` (test helpers), module-level state guards (`_logging_configured`, `_console_handler_id`, `_file_handler_id`), and the `CONSOLE_FORMAT` / `CONSOLE_FORMAT_VERBOSE` constants. The current `setup_logging()` is not idempotent and always adds a new stderr sink even when called multiple times.

- **Change**: Replace the body of `logging_setup.py` with the pattern from template `resources/snippets/server/observability/logging_setup.py`. Key additions:

  1. **`_request_id` contextvar** (line 50 in template): `contextvars.ContextVar("request_id", default="")` — enables causal chain tracing across async tool calls.

  2. **`new_request_context() -> str`** (line 55 in template): Generates a 12-char hex UUID, sets it on `_request_id`. Call this at MCP tool entry points so all log records in one tool call share the same `request_id`.

  3. **`get_request_id() -> str`** (line 69 in template): Returns current request ID (empty string if not set).

  4. **`_patch_record(record: dict) -> None`** (line 74 in template): Loguru patcher that (a) injects `request_id` from the contextvar into every record's `extra`, (b) promotes the original stdlib logger name to top-level `record["name"]` so intercepted logs show their real origin (e.g., `uvicorn.access`, `httpx._client`) rather than the `InterceptHandler` frame.

  5. **`InterceptHandler(logging.Handler)`** (line 98 in template): Bridges stdlib `logging` (used by FastMCP, uvicorn, httpx) into loguru, preserving level, caller location, and exception info. Installed on the root stdlib logger via `logging.basicConfig(handlers=[InterceptHandler()], level=0, force=True)` in `setup_logging()`.

  6. **`setup_logging(...)` richer signature** (line 166 in template): Add parameters `console_level`, `log_to_console`, `log_to_file`, `log_file`, `log_dir`, `console_domain_only`, `colorize`, `diagnose`, `verbose_console`, `rotation`, `retention`, `service_mode`. Make the function idempotent: tear down all existing sinks (via `logger.remove()`) before rebuilding. Add `_logging_configured` guard.

  7. **`drain_logs() -> None`** (line 340 in template): Calls `await logger.complete()` to flush the `enqueue=True` async queue. Handles both running-loop and no-loop contexts. Called by `server.py`'s lifespan `finally` block to ensure no log messages are lost on shutdown.

  8. **`disable_logging()` / `enable_test_logging(level)`** (lines 360–379 in template): Test helpers. `disable_logging()` removes all sinks; `enable_test_logging()` configures console-only output.

  When adapting, keep `package_name` defaulting to `"claude_jsonl_mcp"` (fill the `[PACKAGE_NAME]` placeholder). The `console_domain_only=True` default is important: it keeps uvicorn access logs out of stderr while still capturing them in the JSONL file sink.

- **Impact**: Reliability. Once `drain_logs()` is called at lifespan shutdown, the `enqueue=True` async queue is guaranteed flushed before the process exits — currently no shutdown drain occurs. `InterceptHandler` ensures FastMCP internal logs and uvicorn request logs are captured in the file sink (currently they write to stdlib stderr and are invisible when the process runs as a Windows service). `new_request_context()` enables per-tool-call log correlation, critical for debugging concurrent tool invocations.

#### Verification
1. After adopting, start the service and call any MCP tool; confirm `logs/mcp_server.log` has JSONL records with `request_id` fields populated.
2. Call `disable_logging()` in a pytest fixture; confirm no file-sink activity during tests.
3. Force a shutdown mid-request; confirm the log file is not truncated (drain_logs() ensured flush).

#### Constraint compliance
- **Liveness**: template `resources/snippets/server/observability/logging_setup.py` read directly; live as of session date.
- **Property**: infra-only (logging configuration); 9 domain tools unaffected.
- **Scope**: `src/claude_jsonl_mcp/logging_setup.py` is explicitly in-scope.
- **Anti-claim**: absence of `drain_logs`, `InterceptHandler`, `new_request_context` confirmed by Grep returning 0 matches in `src/`.
- **Reuse**: concrete adoption recommendation for jsonl-mcp specifically.
