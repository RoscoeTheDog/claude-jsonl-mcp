---
slug: version-module-introduce
display_id: C11
file: src/claude_jsonl_mcp/__version__.py
lines: ~L1-L2
phase: 1
confidence: high
depends_on: []
shared_files:
  - src/claude_jsonl_mcp/__version__.py
  - src/claude_jsonl_mcp/__init__.py
blind_spots: []
priority: high
finding_status: new
---
### C11: `src/claude_jsonl_mcp/__version__.py` — Extract version string into dedicated module

- **Currently**: `src/claude_jsonl_mcp/__init__.py:3` defines `__version__ = "0.1.0"` as an inline attribute. `src/claude_jsonl_mcp/cli/__init__.py:5` imports it via `from .. import __version__` — an attribute import resolved against the package `__init__.py` at runtime. A strict G1 transitive-import checker flags the absence of a corresponding `__version__.py` module file (G1 resolves `from . import X` by looking for `X.py`), even though the attribute import resolves correctly at runtime without a dedicated file.

  Additionally, the template's `resources/snippets/server/infrastructure/cli/__init__.py:49` uses the pattern `from [PACKAGE_NAME] import __version__` for the version command, which the adopter population typically satisfies by providing a dedicated `__version__.py` module rather than an inline attribute in `__init__.py`. A separate module also allows installers and build tools (e.g., `scripts/build_installer.py:58` which reads `__version__`) to import the version without executing the rest of `__init__.py`.

  `src/claude_jsonl_mcp/__version__.py` does not exist (Glob returning 0 results confirmed this; project-facts.json file tree contains no `__version__.py` entry).

- **Change**: Create `src/claude_jsonl_mcp/__version__.py` (new file, ~2 lines):
  ```python
  # Single source of truth for the package version string.
  __version__ = "0.1.0"
  ```
  Update `src/claude_jsonl_mcp/__init__.py` line 3 to re-export from the new module:
  ```python
  from .__version__ import __version__
  ```
  The existing `cli/__init__.py:5` (`from .. import __version__`) continues to work unchanged — it imports the `__version__` attribute from the package's `__init__.py`, which now re-exports it from `__version__.py`. All callers are unaffected.

  This is phase 1 (no depends_on) so it can ship before any server.py changes (C2, C3, C5) that import from the package namespace.

- **Impact**: Packaging clarity. `__version__.py` as a dedicated module eliminates the G1 transitive-import ambiguity for `from .. import __version__` throughout the project. It matches modern Python packaging convention (used by `setuptools`, `hatch`, and similar tools). Build and installer scripts that need the version string can import it with minimal package side-effects.

#### Verification
1. `python -c "from claude_jsonl_mcp import __version__; print(__version__)"` → prints `0.1.0`.
2. `python -c "from claude_jsonl_mcp.__version__ import __version__; print(__version__)"` → prints `0.1.0`.
3. `from claude_jsonl_mcp.cli import app` → no ImportError; CLI version command still prints `claude-jsonl-mcp 0.1.0`.

#### Constraint compliance
- **Liveness**: pattern `from [PACKAGE_NAME] import __version__` confirmed live in template `resources/snippets/server/infrastructure/cli/__init__.py:49` (Grep verified).
- **Property**: packaging infra only; no domain tool logic changed.
- **Scope**: `src/claude_jsonl_mcp/__init__.py` is in-scope infra; `__version__.py` is a new infrastructure file in the same package.
- **Anti-claim**: absence of `__version__.py` confirmed by Glob returning 0 results; current inline `__version__` attribute in `__init__.py:3` confirmed by Read.
- **Reuse**: jsonl-mcp specific (version string `"0.1.0"` must be updated to match `pyproject.toml` version).
