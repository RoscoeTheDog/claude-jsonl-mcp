---
slug: paths-ensure-dir-creators
display_id: C7
file: src/claude_jsonl_mcp/paths.py
lines: L1-L28
phase: 2
confidence: high
depends_on: []
shared_files:
  - src/claude_jsonl_mcp/paths.py
blind_spots: []
priority: medium
finding_status: partial
---
### C7: `src/claude_jsonl_mcp/paths.py` — Add `ensure_*_dir()` creators and permission-mode constants

- **Currently**: `paths.py` (lines 1–472) contains pure getter functions (`get_config_dir()`, `get_logs_dir()`, `get_data_dir()`, etc.) that correctly do NOT create directories — matching the template's contract comment "not created automatically; callers should call path.mkdir(...)". However, the template additionally provides a standardized `ensure_*_dir()` family that encapsulates directory creation with appropriate permissions (secure `0o700` for config/user dirs, permissive `0o755` for data/logs). Without these helpers, callers inline `mkdir()` ad-hoc throughout the codebase (e.g., `server.py:1700 logs_dir.mkdir(parents=True, exist_ok=True)` and `src/claude_jsonl_mcp/daemon/bootstrap.py`) without applying platform-appropriate permissions.

  The template's `paths.py` also exports two constants: `SECURE_DIR_MODE = stat.S_IRWXU` (0o700) and `DEFAULT_DIR_MODE = stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH` (0o755), and an `__all__` list that explicitly declares the public surface area.

  **Target-side provenance**: `paths.py` docstring (line 5–6) says "functions for locating configuration, data, logs, and installation directories" — no contract phrase preventing additions. The module currently lacks `import stat` (used by the template for `S_IRWXU`, `S_IRGRP`, etc.).

- **Change**: Add the following to `paths.py`:

  1. **`import stat`** — at the top of the file alongside existing `import os`, `import sys`.

  2. **`SECURE_DIR_MODE` and `DEFAULT_DIR_MODE` constants** — as defined in template `paths.py` lines 68–75. Place after `APP_NAME` assignment.

  3. **`_ensure_directory(path, mode=None, secure=False) -> Path`** — low-level private helper (template lines 432–478). Creates directory with `mkdir(parents=True, exist_ok=True)`, then calls `path.chmod(mode)` on non-Windows. Swallows `OSError` from `chmod` (filesystem compatibility). Already-existing directories are left alone (chmod not applied). Returns the same path for chaining.

  4. **`ensure_config_dir() -> Path`** — calls `_ensure_directory(get_config_dir(), secure=True)`. Secure 0o700 (config may contain secrets).

  5. **`ensure_logs_dir() -> Path`** — calls `_ensure_directory(get_logs_dir(), secure=False)`. Permissive 0o755.

  6. **`ensure_data_dir() -> Path`** — calls `_ensure_directory(get_data_dir(), secure=False)`.

  7. **`ensure_user_dir() -> Path`** — calls `_ensure_directory(get_user_dir(), secure=True)`.

  8. **`ensure_venv_dir() -> Path`** — calls `_ensure_directory(get_venv_dir(), secure=False)`.

  9. **`ensure_all_user_dirs() -> dict[str, Path]`** — calls all of the above and returns a dict mapping name → created path. Used in daemon startup for one-line directory setup (template lines 538–563).

  10. **Update `__all__`** — add the new names to the existing `__all__` list (currently lines 12–26).

  The template also exports `get_version_file_path()` which is not present in the jsonl-mcp `paths.py`. This is deferred to C10 (polish phase) because it requires a companion `version_file.py` snippet for the full pattern.

- **Impact**: Consistency + security. Ad-hoc `mkdir()` calls throughout `server.py` and `src/claude_jsonl_mcp/daemon/bootstrap.py` don't apply `0o700` permissions to directories that may contain config secrets. With `ensure_config_dir()` and `ensure_user_dir()`, these paths get restrictive permissions on Unix, consistent with the template's security policy.

#### Verification
1. Call `ensure_all_user_dirs()` from a test; verify all five directories are created.
2. On Linux/macOS: verify config dir has mode `0o700`, logs dir has mode `0o755`.
3. On Windows: verify dirs are created without error (chmod is skipped).
4. Update `server.py:main()` (line 1700) to call `ensure_logs_dir()` instead of `logs_dir.mkdir(parents=True, exist_ok=True)`.

#### Constraint compliance
- **Liveness**: template source `resources/snippets/server/infrastructure/paths.py` lines 415–563 read directly; live.
- **Property**: infra-only (path utilities); domain tools unaffected.
- **Scope**: `src/claude_jsonl_mcp/paths.py` is in-scope.
- **Anti-claim**: absence of `ensure_logs_dir`, `SECURE_DIR_MODE`, `DEFAULT_DIR_MODE` confirmed by Grep returning 0 matches against `src/claude_jsonl_mcp/paths.py`.
- **Reuse**: jsonl-mcp specific.
