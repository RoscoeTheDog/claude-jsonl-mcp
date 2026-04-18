---
slug: crash-protected-entry
display_id: C6
file: src/claude_jsonl_mcp/server_entry.py
lines: ~L1-L96
phase: 2
confidence: high
depends_on: [server-main-inner-split]
shared_files:
  - src/claude_jsonl_mcp/server_entry.py
blind_spots:
  - "Bootstrap / dispatcher call sites that must be updated to use server_entry.main() instead of server.main()"
priority: medium
finding_status: missing
---
### C6: `src/claude_jsonl_mcp/server_entry.py` — Add crash-protected entry point (new file)

- **Currently**: `src/claude_jsonl_mcp/server_entry.py` does not exist (confirmed by Grep for `server_entry` returning 0 matches in `src/`). The daemon bootstrap and Windows service launch the server by importing `claude_jsonl_mcp.server` directly. If `server.py` itself fails to import (e.g., missing optional dependency, broken import chain after a code change), the error is silent — the service exits with no log record because loguru sinks are not yet configured when the import fails.

- **Change**: Create `src/claude_jsonl_mcp/server_entry.py` as a new file following the pattern at `resources/snippets/server/infrastructure/server_entry.py` (entire file, ~96 lines). Key structure:

  1. **`APP_NAME = "claude-jsonl-mcp"`** — module-level constant (fills `[APP_NAME]` placeholder).

  2. **`_get_crash_log_path() -> Path | None`** — stdlib-only (no package imports) best-effort crash log path resolver. Uses raw `os.environ` and platform detection to locate the platform-appropriate logs directory. Works even if `paths.py` itself fails to import. Returns `None` on any exception.

  3. **`_write_crash(crash_log, message)` → writes to both `crash.log` and `sys.stderr` (best-effort both).

  4. **`main() -> None`** — wraps `from claude_jsonl_mcp.server import _main_inner; _main_inner()` in a try/except that catches ALL exceptions (including `ImportError` from a broken `server.py`). On exception: calls `_write_crash()` and exits with code 1. Re-raises `SystemExit` so exit codes (e.g., 48 = port conflict) propagate correctly.

  After creating this file, update the service launch commands in `daemon/windows_service.py` and the dispatcher's subprocess launch to call:
  ```
  python -c "from claude_jsonl_mcp.server_entry import main; main()"
  ```
  instead of the current direct `server.main()` invocation. Update `pyproject.toml` to add an optional `server-entry` script entry point if needed.

  **Transitive dependency note**: `server_entry.py` imports `from claude_jsonl_mcp.server import _main_inner` (relative import from the same package). This import resolves correctly once C5 (server-main-inner-split) ships `_main_inner()`.

  **G1 transitive-dependency note (missing-source flag)**: `src/claude_jsonl_mcp/server_entry.py` is the file being CREATED by this shard — it does not pre-exist in the project. A G1 strict-rebuild check that flags `server_entry.py` as a missing source is expected and is a non-issue post-implementation: this shard IS the source that creates the file. The G1 flag resolves automatically once the shard is implemented. No additional prerequisite module is required beyond C5 (which creates `_main_inner()`).

- **Impact**: Reliability. Silent import-error crashes are the most insidious failure mode in a daemon context: the service dies, the SCM recovery kicks in, and nothing is logged. With `server_entry.py`, any crash during server startup writes a UTC-timestamped crash record to `logs/crash.log` with full traceback, even when loguru sinks are not yet configured.

#### Verification
1. Temporarily introduce a syntax error into `server.py` (e.g., remove an import); launch via `server_entry.main()`; confirm a crash record appears in `logs/crash.log`.
2. Restore the valid `server.py`; confirm the server starts normally via `server_entry.main()` with no crash.log entry.
3. Trigger a port-already-in-use (`sys.exit(48)`) scenario; confirm the exit code 48 propagates to the caller (not swallowed as a general exception).

#### Constraint compliance
- **Liveness**: template source is live `resources/snippets/server/infrastructure/server_entry.py` (read directly).
- **Property**: pure infra; no domain tool logic.
- **Scope**: new file in `src/claude_jsonl_mcp/` — a new file in an in-scope directory.
- **Anti-claim**: absence confirmed: Grep for `server_entry` in `src/` returned 0 matches; `server_entry.py` not in file tree from project-facts.json.
- **Reuse**: jsonl-mcp specific (`APP_NAME`, `[PACKAGE_NAME]` filled in for this project).
