---
slug: installer-rotate-logs
display_id: C8
file: scripts/installer.py
lines: ~L57-L85
phase: 2
confidence: high
depends_on: []
shared_files:
  - scripts/installer.py
blind_spots:
  - "On Windows the log file may be locked by the open stdlib FileHandler (mode='a'); the rename attempt is wrapped in try/except OSError — rotation is best-effort only"
priority: medium
finding_status: missing
---
### C8: `scripts/installer.py` — Add `_rotate_logs()` log-rotation helper (~L57-L85)

- **Currently**: `scripts/installer.py` (1666 lines) does not contain a `_rotate_logs` function (Grep → 0 matches). The logging setup at lines 50–78 initializes a stdlib `FileHandler` with `mode='a'` writing to `_log_file = _script_dir / "installer.log"` (L56), where `_script_dir = Path(__file__).parent.resolve()` (L55). Each new install run appends indefinitely to the same `installer.log` file, mixing output from all historical runs without any size bound or cleanup.

  There is no `_resolve_logs_dir()` in `scripts/installer.py` — that function exists only in the template's `_core.py:331` and is designed to resolve a platform-specific daemon logs directory (e.g., `%LOCALAPPDATA%\claude-jsonl-mcp\logs`). The project's installer log lives in the `scripts/` directory alongside `installer.py`, not in a daemon logs directory. The template's `_rotate_logs()` pattern cannot be ported verbatim; it must be adapted to operate on `_log_file` directly.

- **Change**: Add `_rotate_logs(max_age_days: int = 7) -> None` to `scripts/installer.py` after the logging-setup block (~line 85), as a module-level function. The function operates on the existing `_log_file` variable (L56):

  1. If `_log_file` does not exist, return immediately (no-op).
  2. Build timestamp: `ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")`.
  3. Rename `_log_file` to `_log_file.parent / f"installer_{ts}.log"`. Wrap in `try/except OSError` — best-effort (on Windows the file handle may still be open).
  4. Purge `installer_*.log` and `installer_*.log.gz` files in `_log_file.parent` whose `stat().st_mtime` is older than `max_age_days` days. Catch `OSError` per file.
  5. Log rotation and purge activity via the module-level `logger`; emit `print_info(...)` for any files purged.

  Use `import datetime` inline inside the function body, matching the template's `_rotate_logs` style at `_core.py:452`.

  **Call site**: Insert `_rotate_logs()` as the first statement inside `run_installation()` at L1097, before `logger.info(...)` at L1101. This ensures the rotation checkpoint fires before any new install log entries are written for the current run.

- **Risks**: Rotation operates only on `installer_*.log` and `installer_*.log.gz` files in `_log_file.parent` (the `scripts/` directory where `installer.py` lives). If the project later adopts a daemon-style `logs/` directory (platform-specific), a follow-up shard would extend rotation there.

- **Impact**: Operational hygiene. Without log rotation, repeat installer runs produce an ever-growing `installer.log` that mixes all historical sessions. The rotated filename pattern (`installer_20260417_143022.log`) associates log output with a specific install attempt. The 7-day purge prevents unbounded disk growth on machines where the installer runs repeatedly (CI or dev environments).

#### Verification
1. Create a dummy `installer.log` in `scripts/`; call `_rotate_logs()` directly; confirm the file is renamed to `installer_{timestamp}.log` and the function does not raise.
2. Create an `installer_20200101_000000.log` with an mtime older than 7 days; call `_rotate_logs()`; confirm the old file is purged.
3. Call `_rotate_logs()` when `_log_file` does not exist; confirm no error (function returns early).

#### Constraint compliance
- **Liveness**: rotation algorithm sourced from template `resources/snippets/scripts/installer/_core.py` lines 439–488 (Read confirmed). `_resolve_logs_dir()` from the template is NOT ported — confirmed absent from `scripts/installer.py` by Grep ("_resolve_logs_dir" in scripts/installer.py → 0 matches); exists only at template `_core.py:331`.
- **Property**: installer-only infra; MCP server and domain tools unaffected; all code is stdlib-only (`datetime`, `pathlib`).
- **Scope**: `scripts/installer.py` is in-scope.
- **Anti-claim**: absence of `_rotate_logs` confirmed by Grep → 0 matches; absence of `_resolve_logs_dir` in `scripts/installer.py` confirmed by Grep → 0 matches; existence of `_log_file` at L56 confirmed by Read `scripts/installer.py` L55–57.
- **Reuse**: jsonl-mcp specific.
