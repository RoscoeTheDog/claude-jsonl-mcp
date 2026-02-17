"""Centralized logging setup using loguru with file rotation and context binding.

This module provides functions to configure loguru for consistent logging across
the claude-jsonl-mcp MCP server.
"""

from loguru import logger
import sys
from pathlib import Path
from typing import Optional


def setup_logging(log_level: str = "INFO", log_dir: Optional[Path] = None) -> None:
    """Configure loguru handlers for stderr and file output with rotation.

    Args:
        log_level: Logging level (default "INFO")
        log_dir: Directory for log files. If None, attempts to use get_logs_dir()
                 from paths module, falls back to .logs/ in current directory.
    """
    # Import get_logs_dir if available, otherwise use fallback
    resolved_log_dir: Path
    if log_dir is None:
        try:
            from .paths import get_logs_dir  # type: ignore[import-not-found]
            resolved_log_dir = get_logs_dir()
        except ImportError:
            # Fallback: use .logs directory in current working directory
            resolved_log_dir = Path.cwd() / ".logs"
    else:
        resolved_log_dir = log_dir

    # Create log directory if it doesn't exist
    resolved_log_dir.mkdir(parents=True, exist_ok=True)

    # Set log file path
    log_file = resolved_log_dir / "server.log"

    # Remove default loguru handler
    logger.remove()

    # Add stderr handler with colored format
    logger.add(
        sys.stderr,
        level=log_level,
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan> - <level>{message}</level>",
        colorize=True,
        enqueue=True
    )

    # Add file handler with rotation (10 MB, 7 days retention, gz compression)
    logger.add(
        log_file,
        level=log_level,
        rotation="10 MB",
        retention="7 days",
        compression="gz",
        serialize=True,
        diagnose=False,
        enqueue=True,
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name} - {message}"
    )


def get_logger(name: str):
    """Get a context-bound logger with the specified name.

    Args:
        name: Logger context name for filtering/identification

    Returns:
        Logger instance bound with the specified name context
    """
    return logger.bind(name=name)
