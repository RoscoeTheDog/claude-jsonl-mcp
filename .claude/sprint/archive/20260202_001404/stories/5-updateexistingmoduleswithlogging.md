---
id: "5"
title: "Update existing modules with logging"
type: feature
status: queued
depends_on: ["3", "4"]
acceptance_criteria:
  - "AC-5.1: session_reader.py uses loguru instead of print() for warnings"
  - "AC-5.2: server.py uses loguru for all logging"
  - "AC-5.3: server.py imports settings from config module"
  - "AC-5.4: server.py uses settings.server.default_timeout_seconds"
  - "AC-5.5: Existing MCP tools continue to work unchanged"
  - "AC-5.6: No print statements remain for logging purposes"
---

## Description

Replace print-based logging with loguru throughout existing modules. Integrate configuration system into server.py.

## Implementation Notes

**session_reader.py changes:**
```python
# Replace:
print(f"Warning: ...", file=sys.stderr)
# With:
from loguru import logger
logger.warning(f"...")
```

**server.py changes:**
```python
from loguru import logger
from .config import Settings

settings = Settings()

# Use settings for timeouts
timeout = settings.server.default_timeout_seconds
poll_interval = settings.server.poll_interval

# Add logging
logger.info("Starting MCP server")
logger.debug(f"Reading session: {session_id}")
```

## Verification

```bash
# Existing tests should pass
uv run pytest tests/test_get_last_tool_call.py -v

# Manual test of MCP tools
uv run python -m claude_jsonl_mcp.server
```
