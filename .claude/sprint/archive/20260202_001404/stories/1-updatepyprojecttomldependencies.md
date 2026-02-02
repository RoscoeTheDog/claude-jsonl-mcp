---
id: "1"
title: "Update pyproject.toml dependencies"
type: feature
status: queued
depends_on: []
acceptance_criteria:
  - "AC-1.1: Dependencies added to pyproject.toml (pydantic>=2.0, pydantic-settings>=2.0, typer[all]>=0.9, loguru>=0.7, tenacity>=8.0, httpx>=0.24, python-dotenv>=1.0, rich>=13.0, pywin32>=306 for win32)"
  - "AC-1.2: uv sync completes without errors"
  - "AC-1.3: All new imports resolve correctly in Python REPL"
  - "AC-1.4: project.scripts updated to claude-jsonl-mcp = claude_jsonl_mcp.cli:app"
---

## Description

Add daemon infrastructure dependencies to pyproject.toml following the daemon-service template pattern. Update the CLI entry point to use the typer-based CLI.

## Implementation Notes

- Add to `[project.dependencies]`:
  - pydantic>=2.0
  - pydantic-settings>=2.0
  - typer[all]>=0.9
  - loguru>=0.7
  - tenacity>=8.0
  - httpx>=0.24
  - python-dotenv>=1.0
  - rich>=13.0
  - pywin32>=306; sys_platform == 'win32'

- Add to `[project.optional-dependencies].dev`:
  - psutil>=5.9

- Update `[project.scripts]`:
  - claude-jsonl-mcp = "claude_jsonl_mcp.cli:app"

## Verification

```bash
uv sync
uv run python -c "import pydantic, typer, loguru, tenacity, httpx, dotenv, rich; print('OK')"
```
