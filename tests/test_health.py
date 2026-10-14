"""Tests for daemon/health.py - health checks and daemon status."""
from __future__ import annotations

from unittest.mock import MagicMock, patch


from claude_jsonl_mcp.observability.health import (
    _is_port_listening,
)


class TestIsPortListening:
    """Tests for _is_port_listening() helper."""

    def test_returns_true_when_port_open(self):
        """Returns True when socket.connect_ex returns 0."""
        with patch('socket.socket') as mock_socket_cls:
            mock_sock = MagicMock()
            mock_sock.connect_ex.return_value = 0
            mock_socket_cls.return_value = mock_sock
            result = _is_port_listening('127.0.0.1', 8422)
        assert result is True




