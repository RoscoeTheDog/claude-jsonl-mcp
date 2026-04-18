---
slug: installer-rotate-logs
display_id: C8
file: scripts/installer.py
lines: ~L50-L85
phase: 2
confidence: high
depends_on: []
shared_files:
  - scripts/installer.py
blind_spots: []
priority: medium
finding_status: missing
---
### C8: `scripts/installer.py` — Add `_rotate_logs()` log-rotation helper

- **Currently**: `scripts/installer.py` (1666 lines) does not contain a `_rotate_logs` function (confirmed by Grep returning 0 matches). At install time, old log files from previous versions are left in place, mixing new-install log output with potentially years-old installer sessions. The installer has `_resolve_logs_dir()` (which locates the logs directory) but nothing that rotates or prunes files.

- **Change**: Port `_rotate_logs(max_age_days: int = 7) -> None` from template `resources/snippets/scripts/installer/_core.py` lines 439–488. Insert after the existing logging-setup block (after line ~85 in `installer.py`) as a module-level function.

  The function:
  1. Calls `_resolve_logs_dir()` (already present in `installer.py`) to locate the logs directory; returns early if not found.
  2. Rotates current `*.log` files by renaming with a `_{timestamp}` suffix (`YYYYMMDD_HHMMSS`), skipping already-rotated files (those whose stem contains 2+ underscores with a digit suffix).
  3. Purges rotated `*_*.log` and `*.log.gz` files older than `max_age_days`.
  4. Logs rotation and purge counts via the module-level `logger`.

  Call this at the top of `run_installation()` (line ~1097) after `print_step(1, ...)` to rotate logs as a version checkpoint before the installation begins.

  **Implementation note**: The function uses `datetime.datetime.now()` (not `datetime.now(timezone.utc)`) for log file timestamp comparison, consistent with the template. Log file modification times are read via `stat().st_mtime` (local time), so naive datetime comparison is correct here. This is intentional — this is a maintenance utility, not a business timestamp.

- **Impact**: Operational hygiene. Without log rotation, a repeat installer run appends to the same `installer.log` from the beginning of time. The rotated filename pattern (`installer_20260417_143022.log`) makes it easy to associate log output with a specific install attempt. The 7-day purge prevents unbounded disk growth on machines where the installer runs repeatedly (common in CI or dev environments).

#### Verification
1. Create a dummy `installer.log` in the logs directory; run the installer; confirm the dummy log is renamed to `installer_{timestamp}.log` and a fresh `installer.log` is started.
2. Create a rotated log with an mtime older than 7 days; run the installer; confirm the old file is purged.
3. Run the installer when no logs directory exists; confirm no error (function returns early).

#### Constraint compliance
- **Liveness**: template source `resources/snippets/scripts/installer/_core.py` lines 439–488 read directly; live.
- **Property**: installer-only infra; MCP server and domain tools unaffected.
- **Scope**: `scripts/installer.py` is in-scope.
- **Anti-claim**: absence of `_rotate_logs` in `scripts/installer.py` confirmed by Grep returning 0 matches.
- **Reuse**: jsonl-mcp specific.
