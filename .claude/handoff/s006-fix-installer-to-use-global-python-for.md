# Session 006: Fix Installer to Use Global Python for Bootstrapping

**Status**: RESOLVED
**Created**: 2026-02-05 23:28
**Resolved**: 2026-02-06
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
- **FIXED**: Updated `step_create_venv()` to use `uv venv --python 3.12 --managed-python` instead of `sys.executable`

---

## Resolution

**Root Cause**: The installer was using `sys.executable` (the global Python running the installer) when creating the venv. This caused the venv's `pyvenv.cfg` to point to the wrong Python path.

**Solution**: Use uv's built-in Python version management with `--managed-python` flag:

```python
# Before (broken):
cmd = [str(ctx.uv_exe), "venv", str(venv_path), "--python", sys.executable]

# After (fixed):
cmd = [
    str(ctx.uv_exe),
    "venv",
    str(venv_path),
    "--python", "3.12",
    "--managed-python",
]
```

**How it works**:
1. Global Python (any 3.10+) runs `installer.py`
2. Installer downloads `uv` to `C:\ProgramData\Claude JSONL MCP\uv\`
3. `uv venv --python 3.12 --managed-python` creates venv:
   - Downloads Python 3.12 to uv's cache (`%APPDATA%\uv\python\`)
   - Creates venv at `%LOCALAPPDATA%\Claude JSONL MCP\venv\`
   - Venv's `pyvenv.cfg` points to uv's cached Python (not global)
4. Package installed into isolated venv

**Result**:
```
# pyvenv.cfg now correctly points to uv-managed Python:
home = C:\Users\Admin\AppData\Roaming\uv\python\cpython-3.12-windows-x86_64-none
implementation = CPython
uv = 0.10.0
version_info = 3.12.12
```

---

## Decisions Made

- **Use uv's shared Python cache**: Each MCP server venv references Python in uv's cache (`%APPDATA%\uv\python\`). This saves ~70MB per project while maintaining venv isolation for packages. If cache is corrupted, `uv python install 3.12` repairs it.

- **Vanilla stdlib only for installer.py**: Installer must work on any system with Python 3.10+ before packages are installed.

- **Three-stage architecture**:
  ```
  Stage 1 (Shell):              Stage 2 (Vanilla Python):        Stage 3 (Rich CLI):
  install.bat/.sh               scripts/installer.py             claude-jsonl-mcp setup
  (~40 lines)                   (stdlib only, ~750 lines)        (typer/rich, existing)
  1. Find any Python   --->     1. Download uv               --> 1. Generate config
  2. Call installer.py          2. Create venv (uv-managed)      2. Configure CLI
  3. Pause at end               3. Install package               3. Verify connectivity
                                4. Install service
  ```

---

## Files Modified

- `scripts/installer.py` - Fixed `step_create_venv()` to use `--managed-python`

---

## Verification

```bash
# Test venv creation
uv venv "$VENV_PATH" --python 3.12 --managed-python

# Verify pyvenv.cfg points to uv cache (not system Python)
cat "$VENV_PATH/pyvenv.cfg"
# home = C:\Users\Admin\AppData\Roaming\uv\python\cpython-3.12-windows-x86_64-none

# Verify Python works
"$VENV_PATH/Scripts/python.exe" --version
# Python 3.12.12

# Verify package installs
uv pip install -e "$PROJECT_ROOT" --python "$VENV_PYTHON"
python -c "import claude_jsonl_mcp; print('OK')"
# OK
```
