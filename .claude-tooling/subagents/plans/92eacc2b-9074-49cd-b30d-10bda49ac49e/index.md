# Plan: Sync claude-jsonl-mcp infra layer with upstream daemon-service template

## Context
**Problem**: The claude-jsonl-mcp project was built from the daemon-service template but its infra layer has diverged. Logging lacks USL (Unified Structured Logging) with request-ID correlation, stdlib interception, and drain-on-shutdown; the server has no crash-protected entry point; the settings module exposes env var overrides the template deliberately excludes; the paths module lacks the `ensure_*_dir()` family and mode constants; and the installer lacks log-rotation and NamedTuple path stability helpers.
**Solution**: Adopt six targeted infra changes in three phases: (1) enhance `logging_setup.py` with USL patterns (`InterceptHandler`, `new_request_context`, `drain_logs`) and wire `server.py` to use them; (2) add Windows event loop policy to `server.py` and `extra="ignore"` to `config.py`; (3) add `ensure_*_dir()` creators and mode constants to `paths.py`, add `_rotate_logs()` to the installer, and add a crash-protected `server_entry.py`. All 9 domain MCP tools and JSONL parsing logic remain untouched; SSE transport on port 8422 is preserved.

## Status
C1:  `src/claude_jsonl_mcp/logging_setup.py` -- Usl Logging Setup .. unchanged
C2:  `src/claude_jsonl_mcp/server.py` -- Server Logging Wiring .. unchanged
C3:  `src/claude_jsonl_mcp/server.py` -- Windows Event Loop Policy .. unchanged
C4:  `src/claude_jsonl_mcp/config.py` -- Settings Extra Ignore .. unchanged
C5:  `src/claude_jsonl_mcp/server.py` -- Server Main Inner Split .. unchanged
C6:  `src/claude_jsonl_mcp/server_entry.py` -- Crash Protected Entry .. unchanged
C7:  `src/claude_jsonl_mcp/paths.py` -- Paths Ensure Dir Creators .. unchanged
C8:  `scripts/installer.py` -- Installer Rotate Logs ........ MODIFIED
C9:  `scripts/installer.py` -- Installer Named Tuple Paths .. MODIFIED
C10:  `src/claude_jsonl_mcp/paths.py` -- Paths Version File .. unchanged
C11:  `src/claude_jsonl_mcp/__version__.py` -- Version Module Introduce .. unchanged

## Manifest
See: `manifest.json`
