---
slug: installer-named-tuple-paths
display_id: C9
file: scripts/installer.py
lines: L162-L310
phase: 3
confidence: medium
depends_on: []
shared_files:
  - scripts/installer.py
blind_spots:
  - "All call sites of InstallerContext path fields would need to be audited for correctness"
priority: low
finding_status: missing
---
### C9: `scripts/installer.py` — Add `InstallerPaths` NamedTuple and `_print_header()` helper

- **Currently**: `installer.py` does not have an `InstallerPaths` NamedTuple (Grep returned 0 matches). Path resolution is handled by `get_paths()` at L285 (`def get_paths() -> Tuple[Path, Path, Path, Path]:`) which returns a plain tuple. Callers that unpack the tuple positionally are fragile: a field reordering silently produces wrong values. The template's `_core.py` uses `InstallerPaths(NamedTuple)` at lines 197–226 to eliminate tuple-unpacking fragility.

  Additionally, `installer.py` is missing `_print_header(title, newline_before=True)` (template `_core.py` lines 91–97), which formats section separators as `"="*48` borders. The current installer inconsistently uses inline `print()` calls without a standard header format.

- **Change**:

  **Part A — `InstallerPaths` NamedTuple** (after `InstallerContext` class, ~line 210):
  ```python
  class InstallerPaths(NamedTuple):
      """Platform paths resolved by get_paths(). Named fields prevent tuple-unpacking fragility."""
      shared_dir: Path
      user_dir: Path
      venv_path: Path
      config_dir: Path
  ```
  Add `NamedTuple` to the `from typing import` line. Update `get_paths()` return type annotation to `InstallerPaths` and ensure it uses `InstallerPaths(...)` constructor. Callers that currently unpack a plain tuple positionally should be migrated to named field access (e.g., `paths.venv_path` instead of `paths[2]`).

  **Part B — `_print_header(title, newline_before=True)`** (~line 95 in the printing section):
  ```python
  def _print_header(title: str, newline_before: bool = True) -> None:
      """Print a standard section header with === borders."""
      if newline_before:
          print()
      print("=" * 48)
      print(f"  {title}")
      print("=" * 48)
  ```
  Insert after `print_info()` in the printing utilities block. No callers need immediate updates; this is a helper to be adopted as the installer is extended.

- **Impact**: Maintainability. The `InstallerPaths` NamedTuple makes `get_paths()` return values self-documenting and refactoring-safe — adding a new path field does not silently corrupt positional unpacking. `_print_header()` standardizes the interactive menu's visual output across `run_installation()`, `run_uninstall()`, and `run_test()` which currently mix ad-hoc formatting.

#### Verification
1. Verify `InstallerPaths` import at module level; confirm `get_paths()` returns an `InstallerPaths` instance with correct `.shared_dir`, `.user_dir`, `.venv_path`, `.config_dir` fields.
2. Access `get_paths().config_dir` in a test; confirm it matches the expected platform path.
3. Call `_print_header("Test Section")`; confirm the output matches `"="*48 / "  Test Section" / "="*48`.

#### Constraint compliance
- **Liveness**: template source `resources/snippets/scripts/installer/_core.py` lines 91–97 and 197–226; live.
- **Property**: installer infra only; MCP server and domain tools unaffected.
- **Scope**: `scripts/installer.py` is in-scope.
- **Anti-claim**: absence of `InstallerPaths` confirmed by Grep returning 0 matches; absence of `_print_header` confirmed by Grep returning 0 matches; `get_paths()` at L285 confirmed by Grep returning `L285: def get_paths() -> Tuple[Path, Path, Path, Path]:`.
- **Reuse**: jsonl-mcp specific.
