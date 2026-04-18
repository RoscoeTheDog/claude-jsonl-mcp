# Plan Update: Sync claude-jsonl-mcp infra layer with upstream daemon-service template

## What Changed

### Modified: C8 — `scripts/installer.py` — Installer Rotate Logs (~L57-L85)
- Previously: MISSING (medium) — described as a direct template port of `_rotate_logs()`
- Finding: `installer.py` lacks `_rotate_logs()`; `_log_file` at L56 opens with `mode='a'`, accumulating all historical install sessions indefinitely.
- Change: Implementation is a **project-specific adaptation**, not a direct template port. `_resolve_logs_dir()` from template `_core.py:331` does NOT exist in `installer.py` (Grep 0 matches) — the template pattern cannot be ported verbatim; function must operate directly on `_log_file` (L56). Explicit call site: first statement of `run_installation()` at L1097, before `logger.info()` at L1101. New risk: rotation scope is limited to the `scripts/` directory only; daemon `logs/` rotation requires a future shard.
- Impact: Operational hygiene — each install run starts with a fresh log; timestamped rotated filenames associate output with a specific attempt; 7-day purge prevents unbounded disk growth in CI/dev environments.

### Modified: C9 — `scripts/installer.py` — Installer Named Tuple Paths (L162-L310)
- Previously: MISSING (low) — described at summary level without code examples or caller migration guidance
- Finding: `get_paths()` at L285 (`def get_paths() -> Tuple[Path, Path, Path, Path]:`) returns a plain tuple; no `InstallerPaths` NamedTuple exists (Grep 0 matches); positional-unpack callers silently produce wrong values on field reorder.
- Change: (A) Add `InstallerPaths(NamedTuple)` with fields `shared_dir`, `user_dir`, `venv_path`, `config_dir` after `InstallerContext` class (~L210); add `NamedTuple` to `from typing import`; update `get_paths()` return type to `InstallerPaths`; migrate existing positional-unpack callers to named field access (e.g., `paths.venv_path`). (B) Add `_print_header(title, newline_before=True)` with `"="*48` borders inserted after `print_info()` in the printing utilities block — available for gradual adoption, no forced immediate caller migration.
- Impact: Maintainability — named field access is refactoring-safe; `_print_header()` standardizes installer visual output across `run_installation()`, `run_uninstall()`, and `run_test()`.

### Dropped
None.

## Status
C1:  `src/claude_jsonl_mcp/logging_setup.py` — USL Logging Setup ............. unchanged
C2:  `src/claude_jsonl_mcp/server.py` — Server Logging Wiring ................ unchanged
C3:  `src/claude_jsonl_mcp/server.py` — Windows Event Loop Policy ............. unchanged
C4:  `src/claude_jsonl_mcp/config.py` — Settings Extra Ignore ................. unchanged
C5:  `src/claude_jsonl_mcp/server.py` — Server Main Inner Split ............... unchanged
C6:  `src/claude_jsonl_mcp/server_entry.py` — Crash Protected Entry ........... unchanged
C7:  `src/claude_jsonl_mcp/paths.py` — Paths Ensure Dir Creators .............. unchanged
C8:  `scripts/installer.py` — Installer Rotate Logs ........................... MODIFIED
C9:  `scripts/installer.py` — Installer Named Tuple Paths ...................... MODIFIED
C10: `src/claude_jsonl_mcp/paths.py` — Paths Version File ...................... unchanged
C11: `src/claude_jsonl_mcp/__version__.py` — Version Module Introduce ........... unchanged

---

# Plan: Sync claude-jsonl-mcp infra layer with upstream daemon-service template

## Context
**Problem**: The claude-jsonl-mcp project's infra layer has diverged from the daemon-service template. `logging_setup.py` lacks USL patterns (`InterceptHandler`, request-ID correlation via `contextvars`, `drain_logs` on shutdown); `server.py` configures logging inline in `main()`, is missing `import asyncio` entirely, and the lifespan has no `try/finally` drain; `config.py` lacks forward-compat guarding for unknown config keys; and the paths/installer modules are missing standardized directory-creation helpers and log-rotation.

**Solution**: Apply eleven targeted infra changes in three phases — (1) critical bootstrap: `__version__.py` extraction, USL `logging_setup.py` rewrite, logging wiring and lifespan restructure in `server.py`, Windows event loop policy guard, and `extra="ignore"` in `config.py`; (2) crash-protected entry point and path helpers: `_main_inner()` split, new `server_entry.py`, `ensure_*_dir()` family in `paths.py`, and `_rotate_logs()` in the installer; (3) polish: `InstallerPaths` NamedTuple, `_print_header()`, and `get_version_file_path()` getter. All 9 domain MCP tools and JSONL parsing logic remain untouched; SSE transport on port 8422 is preserved.

## Findings

| ID | Finding | Priority | Status | Confidence |
|----|---------|----------|--------|------------|
| C1 | Missing `InterceptHandler`, `drain_logs`, `new_request_context`; `setup_logging()` not idempotent | HIGH | DIVERGED | high |
| C2 | Inline `logger.add()` in `main()` bypasses `setup_logging()`; lifespan lacks try/finally and `drain_logs()` | HIGH | DIVERGED | high |
| C3 | `import asyncio` absent from `server.py`; `WindowsSelectorEventLoopPolicy` never set at module scope | HIGH | MISSING | high |
| C11 | `__version__` defined inline in `__init__.py:3`; no dedicated `__version__.py` module exists | HIGH | NEW | high |
| C4 | `SettingsConfigDict` lacks `extra="ignore"`; unknown config keys cause silent `ValidationError` fallback | MEDIUM | PARTIAL | high |
| C5 | Monolithic `main()` has no `_main_inner()` helper; crash-protected entry wrapping impossible | MEDIUM | MISSING | high |
| C6 | `server_entry.py` absent; startup import errors are silent before loguru sinks are configured | MEDIUM | MISSING | high |
| C7 | `paths.py` has pure getters only; no `ensure_*_dir()` family or permission-mode constants | MEDIUM | PARTIAL | high |
| C8 | No `_rotate_logs()` in `installer.py`; log file accumulates all historical install sessions | MEDIUM | MISSING | high |
| C9 | `get_paths()` at L285 returns a plain tuple; positional callers break silently on field reorder | LOW | MISSING | medium |
| C10 | No `get_version_file_path()` getter; upgrade detection has no standardized VERSION file location | LOW | MISSING | medium |

## Changes

### C1: `src/claude_jsonl_mcp/logging_setup.py` — Adopt USL patterns from template (L1-74)
- **Finding**: File contains only bare `setup_logging()` and `get_logger()`. Missing: `InterceptHandler` (stdlib→loguru bridge), `new_request_context()`/`get_request_id()` (request-ID correlation via `contextvars`), `drain_logs()` (flush async queue on shutdown), `disable_logging()`/`enable_test_logging()`, module-level state guards (`_logging_configured`, handler IDs), and `CONSOLE_FORMAT`/`CONSOLE_FORMAT_VERBOSE` constants. `setup_logging()` is not idempotent and always adds a new stderr sink on each call.
- **Change**: Replace file body with USL pattern from template: add `_request_id` contextvar, `new_request_context()`/`get_request_id()`, `_patch_record()` loguru patcher (injects `request_id`, promotes original stdlib logger name into record), `InterceptHandler` installed on root stdlib logger via `logging.basicConfig(handlers=[InterceptHandler()], level=0, force=True)`, richer `setup_logging()` signature with `_logging_configured` idempotency guard, `drain_logs()`, and `disable_logging()`/`enable_test_logging()`. Set `package_name="claude_jsonl_mcp"`, `console_domain_only=True`.
- **Impact**: Reliability — `drain_logs()` guarantees async queue flush before process exit; `InterceptHandler` captures FastMCP/uvicorn logs in the file sink (currently lost to service-context stderr); `new_request_context()` enables per-tool-call log correlation for concurrent invocations.

### C2: `src/claude_jsonl_mcp/server.py` — Route logging through `setup_logging()` and add `drain_logs()` to lifespan (L37-L80, L1699-L1709)
- **Finding**: `main()` (lines 1699-1709) calls `logger.add()` inline, bypassing `setup_logging()` entirely and skipping `InterceptHandler`, request-ID patching, and the `_logging_configured` idempotency guard. `lifespan()` (lines 37-80) uses code-after-yield with no `try/finally` block — post-yield OTel shutdown runs only on clean exit (skipped on cancellation) and the async log queue is never flushed.
- **Change**: (A) Replace inline `logger.add()` block in `main()` with `setup_logging(package_name="claude_jsonl_mcp", log_dir=logs_dir, service_mode=True)`. (B) Restructure lifespan: pre-yield OTel startup code (lines 43-67) stays unchanged above a new `try:` block; move `yield {"otel_receiver": receiver}` into `try:`; move post-yield OTel shutdown (lines 72-79) into the `finally:` block; add `drain_logs()` as the last statement in `finally:` (after OTel receiver shutdown, so shutdown log messages are captured before the flush).
- **Impact**: Reliability — uvicorn/FastMCP logs captured in file sink via `InterceptHandler`; `_logging_configured` guard prevents duplicate sinks; the `try/finally` restructuring guarantees log flush on both clean shutdown and cancellation (the current code-after-yield is silently skipped on cancellation).

### C3: `src/claude_jsonl_mcp/server.py` — Add `import asyncio` and Windows event loop policy guard at module scope (L1-L30)
- **Finding**: `import asyncio` is absent from `server.py` (Grep 0 matches). `WindowsSelectorEventLoopPolicy` is set only inside `SvcDoRun` in `windows_service.py:172` — too late for CLI or direct `python -m` invocations, which start with the default `ProactorEventLoop` on Windows.
- **Change**: (a) Insert `import asyncio` before `import json` in the stdlib imports block (alphabetical order). (b) After the stdlib imports block and before third-party imports, add `if sys.platform == "win32": asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())`. `sys` is already imported; no additional import required.
- **Impact**: Reliability on Windows — prevents IOCP conflicts with uvicorn socket handling; covers all launch paths (service, CLI, `python -m`); eliminates the IOCP teardown hang documented in P12 (CLAUDE.md).

### C4: `src/claude_jsonl_mcp/config.py` — Add `extra="ignore"` to `SettingsConfigDict` (L103-L106)
- **Finding**: `SettingsConfigDict` at lines 103-106 lacks `extra="ignore"`. Any unknown key in `config.json` (e.g., an unguarded user comment key, a future template section) causes a Pydantic `ValidationError` that `load_json_config` swallows silently — falling back to defaults without notification.
- **Change**: Add `extra="ignore"` to `SettingsConfigDict(...)`. Retain existing `env_prefix='CLAUDE_JSONL_MCP_'` and `env_nested_delimiter='__'` (intentional adopter choice, orthogonal to this fix). The merge in `load_json_config:131` already passes all keys; `extra="ignore"` is the model-level gate (ADR-019 compliance).
- **Impact**: Robustness — unknown config keys are discarded gracefully; config files updated by newer template versions load without crashing settings initialization.

### C5: `src/claude_jsonl_mcp/server.py` — Extract `_main_inner()` from `main()` (L1652-L1781)
- **Finding**: `main()` (lines 1652-1781) is monolithic with no `_main_inner()` helper (Grep 0 matches). `server_entry.py` cannot wrap startup logic without re-entering `main()` directly (double-call on success) or silently failing on import error — the precise failure mode crash protection is meant to catch.
- **Change**: Move all startup logic into `_main_inner()`; keep `main()` as a thin wrapper: `def main(): _main_inner()`. Preserve `if __name__ == "__main__": main()` guard unchanged. Add docstring noting `server_entry.main()` is preferred in daemon context.
- **Impact**: Enables C6 without behavior change for any existing caller — all current launch paths continue via `main() → _main_inner()`.

### C6: `src/claude_jsonl_mcp/server_entry.py` — Add crash-protected entry point (new file, ~L1-L96)
- **Finding**: `server_entry.py` does not exist (Grep 0 matches in `src/`). If `server.py` fails to import, the service exits silently with no log record because loguru sinks are not yet configured when the import error occurs.
- **Change**: Create new file with: `APP_NAME = "claude-jsonl-mcp"`, stdlib-only `_get_crash_log_path()` (platform-aware, reads `os.environ` directly — no package imports, works even if `paths.py` fails to import), `_write_crash()` (writes to both `crash.log` and `sys.stderr`, best-effort both), and `main()` wrapping `from claude_jsonl_mcp.server import _main_inner; _main_inner()` in a try/except that re-raises `SystemExit` to preserve exit codes (e.g., 48 for port conflict). Update `daemon/windows_service.py` and dispatcher subprocess launch to invoke `server_entry.main()`.
- **Impact**: Reliability — any startup crash writes a UTC-timestamped traceback to `logs/crash.log` before loguru is configured; the SCM recovery loop now has a diagnostic trail for silent exit failures.

### C7: `src/claude_jsonl_mcp/paths.py` — Add `ensure_*_dir()` creators and permission-mode constants (L1-L28)
- **Finding**: `paths.py` exposes pure getters only; callers in `server.py:1700` and `daemon/bootstrap.py` inline `mkdir()` ad-hoc without applying platform-appropriate permissions to directories that may contain config secrets. The module also lacks `import stat` and the `SECURE_DIR_MODE`/`DEFAULT_DIR_MODE` constants the template provides.
- **Change**: Add `import stat`, `SECURE_DIR_MODE = stat.S_IRWXU` (0o700) and `DEFAULT_DIR_MODE` (0o755) constants, private `_ensure_directory(path, mode, secure)` helper (creates with `mkdir(parents=True, exist_ok=True)`, calls `chmod` on non-Windows, swallows `OSError` from chmod), `ensure_config_dir()`, `ensure_logs_dir()`, `ensure_data_dir()`, `ensure_user_dir()`, `ensure_venv_dir()`, and `ensure_all_user_dirs() -> dict[str, Path]`. Update `__all__`.
- **Impact**: Security + consistency — config and user dirs get restrictive `0o700` permissions on Unix; daemon startup can call `ensure_all_user_dirs()` for one-shot directory setup; ad-hoc `mkdir()` callers in `server.py` and `bootstrap.py` can be migrated to the standard helpers.

### C8: `scripts/installer.py` — Add `_rotate_logs()` log-rotation helper (~L57-L85)
- **Finding**: `installer.py` lacks `_rotate_logs()` (Grep 0 matches). `_log_file` at L56 opens with `mode='a'`, accumulating all historical install sessions indefinitely. The template's `_resolve_logs_dir()` from `_core.py:331` does NOT exist in `installer.py` (Grep 0 matches) — the template pattern cannot be ported verbatim and must be adapted to operate directly on `_log_file`.
- **Change**: Add `_rotate_logs(max_age_days=7)` after the logging-setup block (~L85), operating directly on `_log_file` (L56): (1) early-return if file absent; (2) rename to `installer_{YYYYMMDD_HHMMSS}.log` wrapped in `try/except OSError` (best-effort — Windows file handle may still be open); (3) purge `installer_*.log` and `installer_*.log.gz` files older than 7 days, catching `OSError` per file. Call as first statement of `run_installation()` at L1097, before `logger.info()` at L1101. Uses inline `import datetime` (stdlib only). Note: rotation scope is limited to `scripts/` directory; daemon `logs/` rotation is a future shard.
- **Impact**: Operational hygiene — each install run gets a fresh log; timestamped rotated filenames associate output with a specific install attempt; 7-day purge prevents unbounded disk growth in CI/dev environments.

### C9: `scripts/installer.py` — Add `InstallerPaths` NamedTuple and `_print_header()` helper (L162-L310)
- **Finding**: `get_paths()` at L285 (`def get_paths() -> Tuple[Path, Path, Path, Path]:`) returns a plain tuple; no `InstallerPaths` NamedTuple exists (Grep 0 matches); positional-unpack callers silently produce wrong values if a field is reordered.
- **Change**: (A) Add `InstallerPaths(NamedTuple)` with fields `shared_dir`, `user_dir`, `venv_path`, `config_dir` after `InstallerContext` class (~L210); add `NamedTuple` to `from typing import`; update `get_paths()` return type to `InstallerPaths`; migrate existing positional-unpack callers to named field access (e.g., `paths.venv_path`). (B) Add `_print_header(title, newline_before=True)` with `"="*48` borders after `print_info()` in the printing utilities block — available for gradual adoption, no immediate forced migration of callers.
- **Impact**: Maintainability — named field access (`paths.venv_path`) is refactoring-safe; `_print_header()` standardizes installer visual output across all interactive entry points.

### C10: `src/claude_jsonl_mcp/paths.py` — Add `get_version_file_path()` getter (~L280-L285)
- **Finding**: `get_version_file_path()` absent from `paths.py` (Grep 0 matches). Code needing upgrade detection invents ad-hoc VERSION file locations without a standardized contract; no companion to `get_config_file_path()` exists.
- **Change**: Add `get_version_file_path() -> Path` returning `get_install_dir() / 'VERSION'` (pure getter, no directory creation, consistent with module contract). Add `'get_version_file_path'` to `__all__`. Depends on C7 for updated `__all__` structure.
- **Impact**: Enables standardized upgrade detection — installer writes `get_version_file_path().write_text(version)` at completion; dispatcher or bootstrap compares installed version against `__version__` to detect stale installs and prompt re-installation.

### C11: `src/claude_jsonl_mcp/__version__.py` — Extract version string into dedicated module (~L1-L2)
- **Finding**: `__version__ = "0.1.0"` defined inline in `__init__.py:3`; `__version__.py` does not exist (Glob 0 results). Causes G1 transitive-import ambiguity for `from .. import __version__` in `cli/__init__.py:5` and forces build tools to execute the full `__init__.py` to read the version string.
- **Change**: Create `src/claude_jsonl_mcp/__version__.py` with `__version__ = "0.1.0"`. Update `__init__.py:3` to `from .__version__ import __version__`. Existing `cli/__init__.py:5` (`from .. import __version__`) is unaffected — it imports the re-exported attribute from the package namespace.
- **Impact**: Packaging clarity — G1 import ambiguity resolved; build tools and installer scripts can read the version with minimal package side-effects; matches modern Python packaging convention used by setuptools and hatch.

## Status
C1:  `src/claude_jsonl_mcp/logging_setup.py` — USL Logging Setup ............. DIVERGED (high)
C2:  `src/claude_jsonl_mcp/server.py` — Server Logging Wiring ................ DIVERGED (high)
C3:  `src/claude_jsonl_mcp/server.py` — Windows Event Loop Policy ............. MISSING (high)
C4:  `src/claude_jsonl_mcp/config.py` — Settings Extra Ignore ................. PARTIAL (medium)
C5:  `src/claude_jsonl_mcp/server.py` — Server Main Inner Split ............... MISSING (medium)
C6:  `src/claude_jsonl_mcp/server_entry.py` — Crash Protected Entry ........... MISSING (medium)
C7:  `src/claude_jsonl_mcp/paths.py` — Paths Ensure Dir Creators .............. PARTIAL (medium)
C8:  `scripts/installer.py` — Installer Rotate Logs ........................... MISSING (medium)
C9:  `scripts/installer.py` — Installer Named Tuple Paths ...................... MISSING (low)
C10: `src/claude_jsonl_mcp/paths.py` — Paths Version File ...................... MISSING (low)
C11: `src/claude_jsonl_mcp/__version__.py` — Version Module Introduce ........... NEW (high)

## Verification
1. After C1+C2: start the service, call any MCP tool, inspect `logs/mcp_server.log` — confirm JSONL records include `request_id` fields and `uvicorn.access` lines appear in the file sink (not just stderr).
2. After C2 lifespan restructure: trigger a clean service shutdown; confirm OTel shutdown messages (e.g., "OTel receiver stopped") appear in the log file and are not truncated.
3. After C2 lifespan restructure: trigger a cancellation scenario; confirm the `finally:` block executes and `drain_logs()` runs (the current code-after-yield is silently skipped on cancellation).
4. After C3: run `run_pytest.py` on Windows; confirm tests complete without IOCP teardown hang.
5. After C4: add `"future_feature": {"enabled": true}` to `config.json`; confirm `Settings()` loads successfully without `ValidationError`.
6. After C6: temporarily introduce a syntax error in `server.py`, launch via `server_entry.main()`; confirm a UTC-timestamped crash record appears in `logs/crash.log`. Restore valid `server.py`; confirm server starts normally with no crash.log entry. Trigger `sys.exit(48)` scenario; confirm exit code 48 propagates to caller.
7. After C7: call `ensure_all_user_dirs()` from a test; on Linux/macOS verify config dir has mode `0o700` and logs dir has mode `0o755`; on Windows verify dirs are created without error.
8. After C8: create a dummy `installer.log` in `scripts/`, call `_rotate_logs()` directly; confirm renamed to `installer_{timestamp}.log`; create a file with mtime older than 7 days and confirm it is purged; call when `_log_file` absent and confirm no error (early return).
9. After C9: confirm `get_paths()` returns an `InstallerPaths` instance; access `paths.config_dir` and `paths.venv_path` and confirm values match platform expectation.
10. After C11: `python -c "from claude_jsonl_mcp.__version__ import __version__; print(__version__)"` prints `0.1.0`; `from claude_jsonl_mcp.cli import app` produces no `ImportError`.

## Execution Order
**Phase 1** (critical bootstrap — no dependencies outside this phase):
- C11 first (depended on by C2, C3, C5)
- C1 next (depended on by C2)
- C2, C3, C4 in any order after C11+C1

**Phase 2** (entry point + path helpers — after Phase 1):
- C5 before C6 (C6 imports `_main_inner()` from C5)
- C7 independent of C5/C6 (can run in parallel)
- C8 independent (no cross-dependencies)

**Phase 3** (polish — after Phase 2):
- C7 before C10 (C10 depends on C7's `__all__` update)
- C9 independent
