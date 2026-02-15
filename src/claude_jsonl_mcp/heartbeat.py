"""Heartbeat sidecar file utilities for session liveness detection.

This module reads and parses .heartbeat.jsonl files written by hook scripts
(heartbeat.ps1/heartbeat.sh) to provide Layer 2 activity signals that narrow
the uncertainty window when Layer 1 message-type heuristics report stale status.
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from loguru import logger


def get_heartbeat_path(encoded_project_dir: str) -> Path:
    """Construct the path to the .heartbeat.jsonl sidecar file.

    Args:
        encoded_project_dir: Encoded project directory name (e.g.,
            'C--Users-Admin-Documents-GitHub-claude-jsonl-mcp')

    Returns:
        Path object for the .heartbeat.jsonl file
    """
    return Path.home() / '.claude' / 'projects' / encoded_project_dir / '.heartbeat.jsonl'


def read_latest_heartbeat(
    session_id: str, encoded_project_dir: str
) -> dict | None:
    """Read the most recent heartbeat entry for a given session.

    Args:
        session_id: Session UUID to match
        encoded_project_dir: Encoded project directory name

    Returns:
        Dict with keys: ts (datetime), ev (str), sid (str), tool (str|None)
        Returns None if no matching entry found or file doesn't exist

    Example:
        >>> result = read_latest_heartbeat('abc-123', 'encoded-path')
        >>> if result:
        ...     print(result['ts'], result['ev'])
    """
    heartbeat_path = get_heartbeat_path(encoded_project_dir)

    # Prune old entries before reading (prune-on-read pattern)
    prune_old_entries(heartbeat_path)

    # Check if file exists
    if not heartbeat_path.exists():
        logger.debug(f"Heartbeat file not found: {heartbeat_path}")
        return None

    try:
        # Read all lines
        with heartbeat_path.open('r', encoding='utf-8') as f:
            lines = f.readlines()

        if not lines:
            logger.debug(f"Heartbeat file is empty: {heartbeat_path}")
            return None

        # Iterate from end to find last matching entry
        for line in reversed(lines):
            line = line.strip()
            if not line:
                continue

            try:
                entry = json.loads(line)

                # Check if session_id matches
                if entry.get('sid') != session_id:
                    continue

                # Parse timestamp (same pattern as session_reader.py:344)
                ts_str = entry.get('ts', '')
                try:
                    ts = datetime.fromisoformat(ts_str.replace('Z', '+00:00'))
                except (ValueError, AttributeError):
                    logger.warning(f"Failed to parse heartbeat timestamp: {ts_str}")
                    continue

                # Return matching entry
                return {
                    'ts': ts,
                    'ev': entry.get('ev', ''),
                    'sid': entry.get('sid', ''),
                    'tool': entry.get('tool'),
                }

            except json.JSONDecodeError:
                logger.warning(f"Failed to parse heartbeat line: {line[:100]}")
                continue

        # No matching entry found
        logger.debug(f"No heartbeat entry for session {session_id}")
        return None

    except (OSError, PermissionError) as e:
        logger.warning(f"Failed to read heartbeat file: {e}")
        return None


def prune_old_entries(
    heartbeat_path: Path, max_age_hours: int = 24, max_lines: int = 1000
) -> None:
    """Remove stale heartbeat entries to keep file size manageable.

    Args:
        heartbeat_path: Path to .heartbeat.jsonl file
        max_age_hours: Remove entries older than this (default: 24)
        max_lines: Keep only the last N lines (default: 1000)
    """
    # Return silently if file doesn't exist
    if not heartbeat_path.exists():
        logger.debug(f"Prune skipped - file not found: {heartbeat_path}")
        return

    try:
        # Read all lines
        with heartbeat_path.open('r', encoding='utf-8') as f:
            lines = f.readlines()

        if not lines:
            return

        # Parse timestamps and filter by age
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=max_age_hours)
        kept_lines = []

        for line in lines:
            line = line.strip()
            if not line:
                continue

            try:
                entry = json.loads(line)
                ts_str = entry.get('ts', '')
                ts = datetime.fromisoformat(ts_str.replace('Z', '+00:00'))

                # Keep if within max_age_hours
                if ts >= cutoff:
                    kept_lines.append(line + '\n')

            except (json.JSONDecodeError, ValueError, AttributeError):
                # Keep malformed lines to avoid data loss
                kept_lines.append(line + '\n')
                continue

        # Cap at max_lines (keep the last N entries)
        if len(kept_lines) > max_lines:
            kept_lines = kept_lines[-max_lines:]

        # Overwrite file with pruned content
        with heartbeat_path.open('w', encoding='utf-8') as f:
            f.writelines(kept_lines)

        logger.debug(
            f"Pruned heartbeat file: {len(lines)} -> {len(kept_lines)} lines"
        )

    except (OSError, PermissionError) as e:
        logger.warning(f"Failed to prune heartbeat file: {e}")
