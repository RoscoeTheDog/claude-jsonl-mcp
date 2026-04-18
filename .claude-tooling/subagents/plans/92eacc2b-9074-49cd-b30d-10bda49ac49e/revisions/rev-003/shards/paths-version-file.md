---
slug: paths-version-file
display_id: C10
file: src/claude_jsonl_mcp/paths.py
lines: ~L280-L285
phase: 3
confidence: medium
depends_on: [paths-ensure-dir-creators]
shared_files:
  - src/claude_jsonl_mcp/paths.py
blind_spots:
  - "Companion version_file.py snippet from template is not adopted here; caller must implement version read/write"
priority: low
finding_status: missing
---
### C10: `src/claude_jsonl_mcp/paths.py` — Add `get_version_file_path()` getter

- **Currently**: `src/claude_jsonl_mcp/paths.py` does not contain `get_version_file_path()` (confirmed by Grep for `get_version_file_path` returning 0 matches). The template's `paths.py` exports this getter (lines 327–337) alongside `get_config_file_path()` — they form a pair: config path is for runtime settings, version path is for upgrade detection. Without a standardized path, code that needs to write or read the installed version (e.g., for upgrade-vs-fresh-install detection in the installer) invents its own ad-hoc path.

- **Change**: Add after `get_config_file_path()` in `paths.py`:

  ```python
  def get_version_file_path() -> Path:
      """Get platform-appropriate VERSION file path.

      The VERSION file holds the installed package version as a single-line
      semver string. Read/written at install time to support upgrade detection.

      Returns:
          Path to VERSION file (not created automatically).
      """
      return get_install_dir() / 'VERSION'
  ```

  Also add `'get_version_file_path'` to `__all__`.

  This is a pure getter (no side effects, no directory creation) — consistent with the module's existing contract "not created automatically". The installer is responsible for writing the file; server startup is responsible for reading it when it needs to detect version changes.

- **Impact**: Enables upgrade detection. The installer can write `get_version_file_path().write_text(version)` at install completion, and the dispatcher or bootstrap can compare the installed version against the package's `__version__` to detect stale installs and prompt re-installation. Currently there is no standardized location for this file.

#### Verification
1. Call `get_version_file_path()` on Windows; confirm it returns `%LOCALAPPDATA%\Programs\claude-jsonl-mcp\VERSION`.
2. Call `get_version_file_path()` on Linux; confirm it returns `~/.local/bin/claude-jsonl-mcp/VERSION`.
3. Confirm calling the getter does NOT create any directories or files (pure getter contract).

#### Constraint compliance
- **Liveness**: template source `resources/snippets/server/infrastructure/paths.py` lines 327–337; live.
- **Property**: infra-only (path getter); domain tools unaffected.
- **Scope**: `src/claude_jsonl_mcp/paths.py` is in-scope.
- **Anti-claim**: absence of `get_version_file_path` confirmed by Grep returning 0 matches in `src/claude_jsonl_mcp/paths.py`.
- **Reuse**: jsonl-mcp specific.
