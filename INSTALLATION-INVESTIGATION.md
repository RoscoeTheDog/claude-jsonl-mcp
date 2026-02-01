# Installation Investigation Report

**Date**: 2026-01-31
**Investigator**: Claude Orchestrator

## Summary

The sprint stories did NOT include an "easy installer UX experience" story. The plan document (`claude-jsonl-mcp-plan.md`) mentions MCP configuration snippets but no dedicated installation tooling.

## What EXISTS

### Package Structure (Correct)
```
src/
  claude_jsonl_mcp/
    __init__.py
    __main__.py       # For python -m execution
    server.py         # FastMCP server with tools
    session_monitor.py
    session_reader.py
```

### pyproject.toml (Correct)
- Has `[project.scripts]` entry: `claude-jsonl-mcp = "claude_jsonl_mcp.server:main"`
- Proper build system (hatchling)
- Dependencies declared (mcp>=1.0.0, fastmcp>=0.1.0)

### Current Installation Method
```bash
# Option 1: Install in editable mode
pip install -e .

# Option 2: Build and install
pip install .

# Option 3: Use uv
uv sync
uv run python -m claude_jsonl_mcp.server
```

## What is MISSING

### 1. README.md
- No README file exists
- Should include installation instructions
- Should include MCP configuration examples

### 2. Install Script (scripts/install.sh or similar)
- No automated installer
- User must manually:
  1. Clone repo
  2. Install dependencies
  3. Configure MCP settings

### 3. MCP Configuration Helper
- No tool to auto-add to `~/.claude.json` or `~/.config/claude/claude_desktop_config.json`
- Plan mentions two config snippets but no automation

### 4. Verification/Test Script
- Module not installed in test environment (`ModuleNotFoundError`)
- No `scripts/test-install.sh` or similar

## Plan Document References

From `claude-jsonl-mcp-plan.md` lines 319-344:
```
### MCP Configuration

Add to `~/.config/claude/claude_desktop_config.json` (or equivalent):

{
  "mcpServers": {
    "jsonl": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/claude-jsonl-mcp", "python", "-m", "claude_jsonl_mcp.server"]
    }
  }
}
```

This is documentation, not automation.

## Sprint Stories Analysis

| Story | Title | Installation Related? |
|-------|-------|----------------------|
| 1 | Project Setup | Dependencies only |
| 2 | Session Reader Module | No |
| 3-8 | Tool Implementations | No |
| 9 | MCP Server Entry Point | Entry point, no installer |

**No story was created for "easy installer UX experience".**

## Recommendations

To fulfill an "easy installer" requirement, the following should be added:

1. **README.md** with quick-start instructions
2. **scripts/install.sh** that:
   - Installs the package
   - Offers to configure MCP settings
   - Verifies installation
3. **Makefile** with targets: `install`, `configure-mcp`, `test`, `uninstall`
4. **A new sprint story** if this is a required feature

## Test Failure Root Cause

The Gate 3 test failure (`ModuleNotFoundError: No module named 'claude_jsonl_mcp'`) occurred because:
- Tests import from `claude_jsonl_mcp`
- Package was never installed (`pip install -e .` or `uv sync`)
- This is an environment setup issue, not a code bug
