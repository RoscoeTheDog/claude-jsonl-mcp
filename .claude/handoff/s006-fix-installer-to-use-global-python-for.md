# Session 006: Fix Installer to Use Global Python for Bootstrapping

**Status**: ACTIVE
**Created**: 2026-02-05 23:28
**Objective**: Fix installer to use global Python for bootstrapping isolated venv

---

## Completed

- Refactored 686-line `install.bat` and 730-line `install.sh` into new architecture:
  - Created `scripts/installer.py` (~750 lines) - Core Python installer using **only stdlib**
  - Created `scripts/uninstaller.py` (~500 lines) - Core Python uninstaller using **only stdlib**
  - Rewrote `scripts/install.bat` (~40 lines) - Thin wrapper finding Python and calling installer.py
  - Rewrote `scripts/install.sh` (~35 lines) - Thin wrapper finding Python and calling installer.py
  - Rewrote `scripts/uninstall.bat` (~40 lines) - Thin wrapper for uninstaller.py
  - Rewrote `scripts/uninstall.sh` (~35 lines) - Thin wrapper for uninstaller.py
- Deleted redundant scripts: `setup-user.bat`, `setup-user.sh`
- Updated `tests/test_install_scripts.py` to test new architecture (35 tests pass)
- Added venv validation logic to detect corrupted venvs (missing base Python)

---

## Blocked

- **Venv creation still failing**: The installer creates a venv that references the wrong Python path
- **Root cause**: The installer uses `sys.executable` (the global Python) when creating the venv, but the venv's `pyvenv.cfg` ends up pointing to `C:\Users\Admin\bin` instead of the actual Python location
- **User clarification needed**: The installer should bootstrap an **isolated Python installation** (not just a venv of the global Python). The current design uses the global Python to create a venv, but the user wants a completely independent Python + venv installed to system locations.

---

## Next Steps

1. **Clarify architecture**: The installer should:
   - Use global Python (any 3.10+) ONLY for running `installer.py` itself
   - Download and install an **isolated/embedded Python** to `C:\ProgramData\Claude JSONL MCP\python\`
   - Download and install **uv** to `C:\ProgramData\Claude JSONL MCP\uv\`
   - Use the installed embedded Python + uv to create a venv at `%LOCALAPPDATA%\Claude JSONL MCP\venv\`
   - Install package dependencies into that venv

2. **Fix `step_create_venv`**:
   - Should NOT use `sys.executable` (the global Python running the installer)
   - Should use the embedded Python that was installed in `step_install_python` (new step needed)

3. **Add `step_install_python`**: New step to download embedded Python (similar to how uv is downloaded)
   - Windows: Download python-embed zip from python.org
   - macOS/Linux: Use standalone Python builds or pyenv

4. **Update paths**: Ensure venv references the embedded Python, not global

---

## Decisions Made

- **Vanilla stdlib only for installer.py**: Installer must work on any system with Python 3.10+ before packages are installed. Uses only: argparse, ctypes, json, os, platform, shutil, socket, subprocess, sys, tarfile, tempfile, textwrap, time, traceback, urllib.request, zipfile, pathlib, typing, venv

- **Three-stage architecture**:
  ```
  Stage 1 (Shell):              Stage 2 (Vanilla Python):        Stage 3 (Rich CLI):
  install.bat/.sh               scripts/installer.py             claude-jsonl-mcp setup
  (~40 lines)                   (stdlib only, ~750 lines)        (typer/rich, existing)
  1. Find any Python   --->     1. Download embedded Python  --> 1. Generate config
  2. Call installer.py          2. Download uv                   2. Configure CLI
  3. Pause at end               3. Create venv (with embedded)   3. Verify connectivity
                                4. Install package
                                5. Install service
  ```

- **All wrappers pause at end**: Users always see results before window closes

---

## Errors Resolved

- **Initial refactor complete but venv corrupted**: Detected venv pointing to non-existent `C:\Users\Admin\bin\python.exe`. Added `_validate_venv()` function that parses `pyvenv.cfg` and validates the base Python directory exists.

- **Test failures after refactor**: Tests expected old 600-line batch script patterns. Rewrote test file to test new architecture (thin wrappers + Python core).

---

## Context

**Files Modified/Created**:
- `scripts/installer.py` (NEW) - Core installer logic
- `scripts/uninstaller.py` (NEW) - Core uninstaller logic
- `scripts/install.bat` (REWRITTEN) - Thin wrapper
- `scripts/install.sh` (REWRITTEN) - Thin wrapper
- `scripts/uninstall.bat` (REWRITTEN) - Thin wrapper
- `scripts/uninstall.sh` (REWRITTEN) - Thin wrapper
- `scripts/setup-user.bat` (DELETED)
- `scripts/setup-user.sh` (DELETED)
- `tests/test_install_scripts.py` (REWRITTEN) - Tests for new architecture

**Documentation Referenced**:
- Plan in conversation: "Refactor Installer to Standalone Python (Vanilla Stdlib Only)"
- Existing `src/claude_jsonl_mcp/paths.py` for platform-specific paths

**Key Code Locations**:
- `scripts/installer.py:370-423` - `_validate_venv()` function
- `scripts/installer.py:426-490` - `step_create_venv()` - **NEEDS FIX**: should use embedded Python not sys.executable
- `scripts/installer.py:289-367` - `step_install_uv()` - Pattern to follow for `step_install_python()`

**Current Error**:
```
[6/9] Installing package...
    Installing from C:\Users\Admin\Documents\GitHub\claude-jsonl-mcp...
    [WARN] uv pip failed (error: Failed to inspect Python interpreter from provided path at `C:\Users\Admin\AppData\Local\Clau), using standard pip...
    [ERROR] Package installation failed
    Hint: did not find executable at 'C:\Users\Admin\bin\python.exe'
```

The venv's Python points to a non-existent path because `sys.executable` was used during venv creation but something went wrong with path resolution.
