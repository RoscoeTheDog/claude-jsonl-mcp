---
id: "4"
title: "Create logging setup module"
type: feature
status: queued
depends_on: ["1"]
acceptance_criteria:
  - "AC-4.1: logging_setup.py created at src/claude_jsonl_mcp/logging_setup.py"
  - "AC-4.2: setup_logging() configures loguru with file and stderr handlers"
  - "AC-4.3: Log files written to get_logs_dir()/server.log"
  - "AC-4.4: Log rotation configured (10MB, 5 backups)"
  - "AC-4.5: get_logger() returns context-bound logger"
  - "AC-4.6: Log level configurable via parameter"
---

## Description

Implement loguru configuration following snippets/common/logging_setup.py pattern. Provides centralized logging with file rotation and context binding.

## Implementation Notes

```python
from loguru import logger
from pathlib import Path

def setup_logging(log_level: str = "INFO", log_dir: Path | None = None) -> None:
    """Configure loguru handlers."""
    if log_dir is None:
        from .paths import get_logs_dir
        log_dir = get_logs_dir()

    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "server.log"

    # Remove default handler
    logger.remove()

    # Add stderr handler
    logger.add(
        sys.stderr,
        level=log_level,
        format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | {message}",
    )

    # Add file handler with rotation
    logger.add(
        log_file,
        level=log_level,
        rotation="10 MB",
        retention=5,
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} | {message}",
    )

def get_logger(name: str):
    """Get context-bound logger."""
    return logger.bind(name=name)
```

## Verification

```bash
uv run python -c "from claude_jsonl_mcp.logging_setup import setup_logging, get_logger; setup_logging(); log = get_logger('test'); log.info('Hello')"
```
