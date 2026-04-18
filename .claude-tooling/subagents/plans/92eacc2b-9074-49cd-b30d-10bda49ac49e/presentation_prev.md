# Plan: Sync claude-jsonl-mcp infra layer with upstream daemon-service template

## Context

**Problem**: The claude-jsonl-mcp project's infra layer has diverged from the daemon-service template. Logging lacks USL patterns (`InterceptHandler`, request-ID correlation via `contextvars`, `drain_logs` on shutdown), the server configures logging inline in `main()` bypassing `setup_logging()`, the Windows event loop policy is set too late in the startup sequence, the settings module lacks forward-compat guarding for unknown config keys, and the paths/installer modules are missing standardized directory-creation helpers and log-rotation.

**Solution**: Apply eleven targeted infra changes in three phases — (1) logging and critical bootstrap: `__version__.py` extraction, USL `logging_setup.py` rewrite, logging wiring + drain in `server.py`, Windows event loop policy, and `extra="ignore"` in `config.py`; (2) crash-protected entry point and path helpers: `_main_inner()` split, new `server_entry.py`, `ensure_*_dir()` family in `paths.py`, and `_rotate_logs()` in the installer; (3) polish: `InstallerPaths` NamedTuple and `get_version_file_path()` getter. All 9 domain MCP tools and JSONL parsing logic remain untouched; SSE transport on port 8422 is preserved.

## Findings

| ID | Finding | Priority | Status | Confidence |
|----|---------|----------|--------|------------|
| C1 | Missing `InterceptHandler`, `drain_logs`, `new_request_context`; `setup_logging()` not idempotent | HIGH | DIVERGED | high |
| C2 | Inline `logger.add()` in `main()` bypasses `setup_logging()`; lifespan has no `drain_logs()` | HIGH | DIVERGED | high |
| C3 | No `WindowsSelectorEventLoopPolicy` at module scope; only set inside `SvcDoRun` (too late) | HIGH | MISSING | high |
| C11 | `__version__` inline in `__init__.py:3`; no dedicated `__version__.py` module | HIGH | NEW | high |
| C4 | `SettingsConfigDict` lacks `extra="ignore"`; unknown config keys cause `ValidationError` crash | MEDIUM | PARTIAL | high |
| C5 | Monolithic `main()` has no `_main_inner()` helper for crash-protected entry wrapping | MEDIUM | MISSING | high |
| C6 | `server_entry.py` absent; startup import errors are silent before loguru sinks are configured | MEDIUM | MISSING | high |
| C7 | `paths.py` has pure getters only; no `ensure_*_dir()` family or permission-mode constants | MEDIUM | PARTIAL | high |
| C8 | No `_rotate_logs()` in `installer.py`; old log files accumulate without rotation or pruning | MEDIUM | MISSING | high |
| C9 | `get_paths()` returns a plain tuple; positional unpacking callers break silently on reorder | LOW | MISSING | medium |
| C10 | No `get_version_file_path()` getter; upgrade detection has no standardized VERSION file location | LOW | MISSING | medium |

## Changes

### C1: `src/claude_jsonl_mcp/logging_setup.py` — Adopt USL patterns from template (L1-74)
- **Finding**: File contains only bare `setup_logging()` and `get_logger()`; missing `InterceptHandler`, `new_request_context()`, `drain_logs()`, and idempotency guard — stdlib logs from FastMCP/uvicorn are invisible in service context and the async queue is never flushed on shutdown.
- **Change**: Replace file body with USL pattern from template: add `InterceptHandler` (stdlib→loguru bridge installed on root logger), `_request_id` contextvar, `new_request_context()`/`get_request_id()`, `_patch_record()` loguru patcher, `drain_logs()`, `disable_logging()`/`enable_test_logging()`, and make `setup_logging()` idempotent via `_logging_configured` guard. Set `package_name="claude_jsonl_mcp"` and `console_domain_only=True` (default).
- **Impact**: Reliability — `drain_logs()` guarantees queue flush before process exit; `InterceptHandler` captures FastMCP/uvicorn logs in the file sink (currently lost to service-context stderr); `new_request_context()` enables per-tool-call log correlation for concurrent invocations.

### C2: `src/claude_jsonl_mcp/server.py` — Route logging through `setup_logging()` and add `drain_logs()` to lifespan (L1699-L1709)
- **Finding**: `main()` calls `logger.add()` inline, bypassing `logging_setup.setup_logging()` and skipping `InterceptHandler`, request-ID patching, and the idempotency guard. The lifespan `finally` block has no `drain_logs()` call, so the async queue is silently discarded on shutdown.
- **Change**: Replace the inline `logger.add()` block with `setup_logging(package_name="claude_jsonl_mcp", log_dir=logs_dir, service_mode=True)`. Add `drain_logs()` as the last statement in the lifespan `finally` block (after OTel receiver shutdown).
- **Impact**: Reliability — uvicorn/FastMCP internal logs captured in file sink; `_logging_configured` guard prevents duplicate sinks on re-entry; shutdown log messages (e.g., "OTel receiver stopped") no longer silently dropped.

### C3: `src/claude_jsonl_mcp/server.py` — Add Windows event loop policy guard at module scope (L1-L30)
- **Finding**: `server.py` never sets an event loop policy at module scope; `WindowsSelectorEventLoopPolicy` is only applied inside `SvcDoRun` in `windows_service.py`, which runs after the MCP server process has already started with the default `ProactorEventLoop`.
- **Change**: Insert `if sys.platform == "win32": asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())` after stdlib imports and before the `from fastmcp import FastMCP` import line. Both `sys` and `asyncio` are already imported.
- **Impact**: Reliability on Windows — prevents IOCP conflicts with uvicorn socket handling; covers all launch paths (Windows service, CLI, `python -m` invocation).

### C4: `src/claude_jsonl_mcp/config.py` — Add `extra="ignore"` to `SettingsConfigDict` (L103-L106)
- **Finding**: `SettingsConfigDict` lacks `extra="ignore"`; any unknown key in `config.json` (user comments without underscore prefix, future template sections) causes a Pydantic `ValidationError`, silently falling back to defaults since `load_json_config` swallows parse errors.
- **Change**: Add `extra="ignore"` to the `SettingsConfigDict(...)` call in `Settings`. The existing `env_prefix` and `env_nested_delimiter` fields are retained (intentional adopter choice documented in the `config.py` docstring).
- **Impact**: Robustness — unknown config keys discarded gracefully; config files updated by newer template versions load without crashing settings initialization.

### C5: `src/claude_jsonl_mcp/server.py` — Extract `_main_inner()` from `main()` (L1652-L1781)
- **Finding**: `main()` is a monolithic function; `server_entry.py` cannot wrap startup logic without re-entering `main()` directly (double-call on success) or silently failing on import error (the precise failure mode crash protection is meant to catch).
- **Change**: Move all startup logic into `_main_inner()`; keep `main()` as a thin wrapper calling `_main_inner()`. Preserve `if __name__ == "__main__": main()` guard unchanged. Add docstring noting `server_entry.main()` is preferred in daemon context.
- **Impact**: Enables C6 without any behavior change for existing callers — all current launch paths continue via `main() → _main_inner()`.

### C6: `src/claude_jsonl_mcp/server_entry.py` — Add crash-protected entry point (new file, ~L1-L96)
- **Finding**: `server_entry.py` does not exist; if `server.py` fails to import (broken import chain, missing dependency), the service exits silently with no log record because loguru sinks are not yet configured when the import fails.
- **Change**: Create new file with `APP_NAME = "claude-jsonl-mcp"`, stdlib-only `_get_crash_log_path()` and `_write_crash()`, and a `main()` that wraps `from claude_jsonl_mcp.server import _main_inner; _main_inner()` in a try/except catching all exceptions (re-raising `SystemExit` to preserve exit codes like 48 for port conflict). Update service launch commands to invoke `server_entry.main()`.
- **Impact**: Reliability — any startup crash writes a UTC-timestamped traceback to `logs/crash.log` even before loguru is configured; the SCM recovery loop now has a diagnostic trail.

### C7: `src/claude_jsonl_mcp/paths.py` — Add `ensure_*_dir()` creators and mode constants (L1-L28)
- **Finding**: `paths.py` exposes pure getters that correctly do not create directories, but callers throughout `server.py` and `daemon/bootstrap.py` inline `mkdir()` ad-hoc without applying platform-appropriate permissions to directories that may contain config secrets.
- **Change**: Add `import stat`, `SECURE_DIR_MODE` (0o700) and `DEFAULT_DIR_MODE` (0o755) constants, private `_ensure_directory(path, mode, secure)` helper, `ensure_config_dir()`/`ensure_logs_dir()`/`ensure_data_dir()`/`ensure_user_dir()`/`ensure_venv_dir()`, and `ensure_all_user_dirs() -> dict[str, Path]`. Update `__all__`.
- **Impact**: Security + consistency — config and user dirs get restrictive `0o700` permissions on Unix; daemon startup can call `ensure_all_user_dirs()` for one-shot directory setup.

### C8: `scripts/installer.py` — Add `_rotate_logs()` log-rotation helper (~L50-L85)
- **Finding**: `installer.py` has no `_rotate_logs()` function; repeated installs append to the same log file indefinitely, mixing output from all previous sessions.
- **Change**: Port `_rotate_logs(max_age_days=7)` from template: renames current `*.log` files with `_{YYYYMMDD_HHMMSS}` suffix (skipping already-rotated files), purges rotated files and `*.log.gz` files older than 7 days. Call at the top of `run_installation()` after `print_step(1, ...)`.
- **Impact**: Operational hygiene — each install run gets a fresh log; timestamped rotated filenames associate output with a specific install attempt; 7-day purge prevents unbounded disk growth in CI/dev environments.

### C9: `scripts/installer.py` — Add `InstallerPaths` NamedTuple and `_print_header()` helper (L162-L310)
- **Finding**: `get_paths()` returns a plain tuple; callers that unpack positionally silently produce wrong values if a field is reordered. No standard section header formatter — `run_installation()`, `run_uninstall()`, and `run_test()` use ad-hoc `print()` calls.
- **Change**: Add `InstallerPaths(NamedTuple)` with fields `shared_dir`, `user_dir`, `venv_path`, `config_dir`; update `get_paths()` return type to `InstallerPaths`. Add `_print_header(title, newline_before=True)` printing `"="*48` borders.
- **Impact**: Maintainability — named field access (`paths.venv_path`) is refactoring-safe; `_print_header()` standardizes installer visual output.

### C10: `src/claude_jsonl_mcp/paths.py` — Add `get_version_file_path()` getter (~L280-L285)
- **Finding**: No `get_version_file_path()` in `paths.py`; code needing upgrade detection (installer, dispatcher bootstrap) invents ad-hoc VERSION file locations without a standardized contract.
- **Change**: Add `get_version_file_path() -> Path` returning `get_install_dir() / 'VERSION'` (pure getter, no directory creation, consistent with existing module contract). Add to `__all__`. Depends on C7 (`paths-ensure-dir-creators`) for updated `__all__` structure.
- **Impact**: Enables standardized upgrade detection — installer writes `get_version_file_path().write_text(version)` at completion; dispatcher compares against `__version__` to detect stale installs.

### C11: `src/claude_jsonl_mcp/__version__.py` — Extract version string into dedicated module (~L1-L2)
- **Finding**: `__version__ = "0.1.0"` is defined inline in `__init__.py:3`; no `__version__.py` module causes G1 transitive-import ambiguity and forces build tools to execute the full `__init__.py` to read the version string.
- **Change**: Create `src/claude_jsonl_mcp/__version__.py` with `__version__ = "0.1.0"`. Update `__init__.py:3` to `from .__version__ import __version__`. Existing `cli/__init__.py:5` (`from .. import __version__`) is unaffected.
- **Impact**: Packaging clarity — G1 import ambiguity resolved; build tools and installer scripts can read the version with minimal package side-effects; matches modern Python packaging convention.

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
1. After C1+C2: start the service, call any MCP tool, inspect `logs/mcp_server.log` — confirm JSONL records include `request_id` fields and `uvicorn.access` lines appear in the file sink.
2. After C2: trigger a clean service shutdown; confirm shutdown messages (e.g., "OTel receiver stopped") appear in the log file and are not truncated.
3. After C3: run `run_pytest.py` on Windows; confirm tests complete without IOCP teardown hang.
4. After C4: add `"future_feature": {"enabled": true}` to `config.json`; confirm `Settings()` loads without `ValidationError`.
5. After C6: temporarily introduce a syntax error in `server.py`, launch via `server_entry.main()`; confirm a UTC-timestamped crash record appears in `logs/crash.log`. Restore valid `server.py`; confirm server starts normally with no crash.log entry.
6. After C7: call `ensure_all_user_dirs()` from a test; on Linux/macOS verify config dir has mode `0o700` and logs dir has mode `0o755`; on Windows verify dirs are created without error.
7. After C8: create a dummy `installer.log`, run the installer; confirm the dummy is renamed `installer_{timestamp}.log` and a fresh `installer.log` is started.
8. After C11: `python -c "from claude_jsonl_mcp.__version__ import __version__; print(__version__)"` prints `0.1.0`; `from claude_jsonl_mcp.cli import app` produces no `ImportError`.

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
