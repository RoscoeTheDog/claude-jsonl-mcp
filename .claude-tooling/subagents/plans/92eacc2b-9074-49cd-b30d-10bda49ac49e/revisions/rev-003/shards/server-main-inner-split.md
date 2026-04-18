---
slug: server-main-inner-split
display_id: C5
file: src/claude_jsonl_mcp/server.py
lines: L1652-L1781
phase: 2
confidence: high
depends_on: [server-logging-wiring, version-module-introduce]
shared_files:
  - src/claude_jsonl_mcp/server.py
blind_spots:
  - "Callers of server.main() via CLI or bootstrap that would be unaffected since main() wrapper is preserved"
priority: medium
finding_status: missing
---
### C5: `src/claude_jsonl_mcp/server.py` — Extract `_main_inner()` from `main()` for crash-protected entry point

- **Currently**: `server.py:main()` (lines 1652–1781) is a monolithic function that: sets `_server_start_time`, loads `Settings`, configures logging, performs the port pre-flight check, and enters `anyio.run(_serve)`. There is no `_main_inner()` helper. This means the crash-protected entry point pattern from the template (`server_entry.py`) cannot wrap `_main_inner()` without importing the full `server.py` module — which is itself the failure mode that crash protection is designed to catch.

- **Change**: Refactor `main()` to delegate all startup logic to `_main_inner()`, keeping `main()` as a thin wrapper:

  ```python
  def _main_inner() -> None:
      """Server startup logic (called by server_entry.py's crash wrapper).
      
      Separated from main() so server_entry.py can wrap just this call
      without a duplicate entry point.
      """
      global _server_start_time
      _server_start_time = time.time()
      # ... all current main() body goes here ...

  def main() -> None:
      """Run the MCP server using configured transport.
      
      For service/daemon context, prefer server_entry.main() which adds
      crash protection around import errors that would otherwise be silent.
      """
      _main_inner()
  ```

  The split point exactly mirrors `resources/snippets/server/mcp/server.py` lines 206–239 (template). The `main()` docstring should note that `server_entry.main()` is preferred in daemon context. All existing logic, the uvicorn setup, port fallback, `anyio.run(_serve)` — stays inside `_main_inner()` unchanged.

  The `if __name__ == "__main__": main()` guard at line 1780–1781 stays as-is.

- **Impact**: Enables crash-protected entry point (C6). Without `_main_inner()`, `server_entry.py` would have to call `main()` directly, which re-enters `main()` via a double-call if the module loaded successfully, or silently fails if the module import itself fails (the failure mode that motivates crash protection). No behavior change for any existing launch path — all callers of `server.main()` continue to work identically.

#### Verification
1. Run `python -m claude_jsonl_mcp` — server starts normally via `main() → _main_inner()`.
2. Run `claude-jsonl-mcp` CLI command — still starts normally.
3. After adding `server_entry.py` (C6), confirm the service launches via `server_entry.main()` and logs appear in crash.log only when there is an actual crash.

#### Constraint compliance
- **Liveness**: template pattern sourced from live `resources/snippets/server/mcp/server.py` lines 206–239.
- **Property**: infra scaffolding change only; tool bodies, lifespan domain logic, and uvicorn setup unchanged.
- **Scope**: `server.py` bootstrap section.
- **Anti-claim**: absence of `_main_inner` in `server.py` confirmed by Grep returning 0 matches.
- **Reuse**: jsonl-mcp specific.
