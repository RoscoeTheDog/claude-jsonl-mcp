"""Session monitoring utilities for blocking wait and polling.

This module provides functionality to:
- Block until a session file shows new activity
- Poll for new entries in session files
- Track wait times and message counts
- Detect last tool used in session
"""

import asyncio
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional

from .session_reader import MessageType, parse_jsonl_file


@dataclass
class WaitResult:
    """Result of waiting for session activity.

    Attributes:
        waited_seconds: Time spent waiting in seconds
        status: 'active' if new messages detected, 'timeout' if timeout reached
        new_messages: Number of new messages detected
        last_tool: Name of the last tool used (if any)
    """
    waited_seconds: float
    status: Literal['active', 'timeout']
    new_messages: int
    last_tool: Optional[str] = None


class SessionMonitor:
    """Monitor a Claude Code session file for new activity.

    This class tracks the message count in a session file and can detect
    when new messages arrive.

    Attributes:
        session_path: Path to the JSONL session file
        initial_count: Number of messages when monitoring started
    """

    def __init__(self, session_path: Path):
        """Initialize the session monitor.

        Args:
            session_path: Path to the JSONL session file to monitor

        Raises:
            FileNotFoundError: If session file doesn't exist
        """
        if not session_path.exists():
            raise FileNotFoundError(f"Session file not found: {session_path}")

        self.session_path = session_path
        self.initial_count = self._count_messages()

    def _count_messages(self) -> int:
        """Count the number of messages in the session file.

        Returns:
            Number of messages in the file
        """
        try:
            messages = parse_jsonl_file(self.session_path)
            return len(messages)
        except Exception:
            return 0

    def _get_last_tool(self) -> Optional[str]:
        """Get the name of the last tool used in the session.

        Returns:
            Name of the last tool, or None if no tools used
        """
        try:
            messages = parse_jsonl_file(self.session_path)
            # Find last TOOL_USE message
            for msg in reversed(messages):
                if msg.type == MessageType.TOOL_USE and msg.tool_name:
                    return msg.tool_name
            return None
        except Exception:
            return None

    async def wait_for_new_messages(
        self,
        timeout_seconds: float = 30.0,
        min_messages: int = 1,
        poll_interval: float = 0.5
    ) -> WaitResult:
        """Wait for new messages to appear in the session file.

        This function polls the session file at regular intervals and returns
        when either new messages are detected or the timeout is reached.

        Args:
            timeout_seconds: Maximum time to wait in seconds (default: 30.0)
            min_messages: Minimum number of new messages to wait for (default: 1)
            poll_interval: Seconds between polls (default: 0.5)

        Returns:
            WaitResult with wait time, status, and message information

        Example:
            >>> monitor = SessionMonitor(Path("session.jsonl"))
            >>> result = await monitor.wait_for_new_messages(timeout_seconds=10)
            >>> print(f"Waited {result.waited_seconds}s, status: {result.status}")
        """
        start_time = time.monotonic()

        while True:
            elapsed = time.monotonic() - start_time

            # Check if timeout reached
            if elapsed >= timeout_seconds:
                return WaitResult(
                    waited_seconds=elapsed,
                    status='timeout',
                    new_messages=0,
                    last_tool=self._get_last_tool()
                )

            # Check for new messages
            current_count = self._count_messages()
            new_messages = current_count - self.initial_count

            if new_messages >= min_messages:
                return WaitResult(
                    waited_seconds=elapsed,
                    status='active',
                    new_messages=new_messages,
                    last_tool=self._get_last_tool()
                )

            # Wait before next poll
            await asyncio.sleep(poll_interval)


async def wait_for_activity(
    session_path: Path | str,
    timeout_seconds: float = 30.0,
    min_messages: int = 1,
    poll_interval: float = 0.5
) -> dict:
    """Wait for activity in a Claude Code session file.

    This is a convenience function that creates a SessionMonitor and waits
    for new messages. It's designed to be easily exposed as an MCP tool.

    Args:
        session_path: Path to the JSONL session file
        timeout_seconds: Maximum time to wait in seconds (default: 30.0)
        min_messages: Minimum number of new messages to wait for (default: 1)
        poll_interval: Seconds between polls (default: 0.5)

    Returns:
        Dictionary with:
            - waited_seconds: Time spent waiting
            - status: 'active' or 'timeout'
            - new_messages: Number of new messages detected
            - last_tool: Name of last tool used (or None)

    Raises:
        FileNotFoundError: If session file doesn't exist

    Example:
        >>> result = await wait_for_activity("session.jsonl", timeout_seconds=10)
        >>> if result['status'] == 'active':
        ...     print(f"Activity detected! {result['new_messages']} new messages")
    """
    path = Path(session_path)
    monitor = SessionMonitor(path)
    result = await monitor.wait_for_new_messages(
        timeout_seconds=timeout_seconds,
        min_messages=min_messages,
        poll_interval=poll_interval
    )

    return {
        'waited_seconds': result.waited_seconds,
        'status': result.status,
        'new_messages': result.new_messages,
        'last_tool': result.last_tool
    }
