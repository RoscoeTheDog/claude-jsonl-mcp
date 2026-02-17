"""Tests for daemon/health.py - health checks and daemon status."""
from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, mock_open, patch

import pytest

from claude_jsonl_mcp.daemon.health import (
    _is_port_listening,
    check_health,
    get_daemon_status,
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

    def test_returns_false_when_port_closed(self):
        """Returns False when socket.connect_ex returns non-zero."""
        with patch('socket.socket') as mock_socket_cls:
            mock_sock = MagicMock()
            mock_sock.connect_ex.return_value = 111
            mock_socket_cls.return_value = mock_sock
            result = _is_port_listening('127.0.0.1', 8422)
        assert result is False

    def test_closes_socket_after_check(self):
        """Socket is always closed after check (context manager)."""
        with patch('socket.socket') as mock_socket_cls:
            mock_sock = MagicMock()
            mock_sock.connect_ex.return_value = 0
            mock_socket_cls.return_value = mock_sock
            _is_port_listening('127.0.0.1', 8422)
        mock_sock.close.assert_called_once()


class TestGetDaemonStatus:
    """Tests for get_daemon_status()."""

    def _make_mock_settings(self, port=8422, enabled=True):
        """Create a mock Settings object."""
        mock_settings = MagicMock()
        mock_settings.daemon.port = port
        mock_settings.daemon.enabled = enabled
        return mock_settings

    def test_returns_dict_with_required_keys(self):
        """get_daemon_status() returns dict with all required keys."""
        with patch('claude_jsonl_mcp.config.load_config') as mock_cfg:
            mock_cfg.return_value = self._make_mock_settings()
            with patch('claude_jsonl_mcp.daemon.health._is_port_listening', return_value=True):
                with patch('claude_jsonl_mcp.daemon.health.get_data_dir') as mock_dd:
                    mock_dd.return_value = Path('/fake/data')
                    result = get_daemon_status()

        assert 'state' in result
        assert 'port' in result
        assert 'enabled' in result
        assert 'pid' in result
        assert 'uptime' in result
        assert 'circuit_breaker' in result

    def test_state_running_when_port_listening(self):
        """state is 'running' when port is accepting connections."""
        with patch('claude_jsonl_mcp.config.load_config') as mock_cfg:
            mock_cfg.return_value = self._make_mock_settings(enabled=True)
            with patch('claude_jsonl_mcp.daemon.health._is_port_listening', return_value=True):
                with patch('claude_jsonl_mcp.daemon.health.get_data_dir') as mock_dd:
                    mock_dd.return_value = Path('/fake/data')
                    result = get_daemon_status()

        assert result['state'] == 'running'

    def test_state_stopped_when_port_not_listening(self):
        """state is 'stopped' when port is not accepting connections."""
        with patch('claude_jsonl_mcp.config.load_config') as mock_cfg:
            mock_cfg.return_value = self._make_mock_settings(enabled=True)
            with patch('claude_jsonl_mcp.daemon.health._is_port_listening', return_value=False):
                with patch('claude_jsonl_mcp.daemon.health.get_data_dir') as mock_dd:
                    mock_dd.return_value = Path('/fake/data')
                    result = get_daemon_status()

        assert result['state'] == 'stopped'

    def test_circuit_breaker_read_when_file_exists(self, tmp_path):
        """circuit_breaker is populated from file when it exists."""
        cb_data = {'consecutive_failures': 2, 'state': 'half-open'}
        cb_file = tmp_path / 'circuit_breaker_state.json'
        cb_file.write_text(json.dumps(cb_data), encoding='utf-8')

        with patch('claude_jsonl_mcp.config.load_config') as mock_cfg:
            mock_cfg.return_value = self._make_mock_settings()
            with patch('claude_jsonl_mcp.daemon.health._is_port_listening', return_value=False):
                with patch('claude_jsonl_mcp.daemon.health.get_data_dir', return_value=tmp_path):
                    result = get_daemon_status()

        assert result['circuit_breaker'] == cb_data

    def test_circuit_breaker_empty_when_file_missing(self, tmp_path):
        """circuit_breaker is empty dict when file does not exist."""
        with patch('claude_jsonl_mcp.config.load_config') as mock_cfg:
            mock_cfg.return_value = self._make_mock_settings()
            with patch('claude_jsonl_mcp.daemon.health._is_port_listening', return_value=False):
                with patch('claude_jsonl_mcp.daemon.health.get_data_dir', return_value=tmp_path):
                    result = get_daemon_status()

        assert result['circuit_breaker'] == {}

    def test_circuit_breaker_empty_when_file_invalid_json(self, tmp_path):
        """circuit_breaker is empty dict when file contains invalid JSON."""
        cb_file = tmp_path / 'circuit_breaker_state.json'
        cb_file.write_text('not valid json', encoding='utf-8')

        with patch('claude_jsonl_mcp.config.load_config') as mock_cfg:
            mock_cfg.return_value = self._make_mock_settings()
            with patch('claude_jsonl_mcp.daemon.health._is_port_listening', return_value=False):
                with patch('claude_jsonl_mcp.daemon.health.get_data_dir', return_value=tmp_path):
                    result = get_daemon_status()

        assert result['circuit_breaker'] == {}

    def test_handles_config_load_error(self):
        """get_daemon_status() handles config load errors gracefully."""
        with patch('claude_jsonl_mcp.config.load_config', side_effect=Exception("config error")):
            with patch('claude_jsonl_mcp.daemon.health._is_port_listening', return_value=False):
                with patch('claude_jsonl_mcp.daemon.health.get_data_dir') as mock_dd:
                    mock_dd.return_value = Path('/fake/data')
                    result = get_daemon_status()

        # Should return valid dict with defaults
        assert result['port'] == 8422
        assert 'state' in result

    def test_uses_username_for_config(self):
        """get_daemon_status() passes username to load_config."""
        with patch('claude_jsonl_mcp.config.load_config') as mock_cfg:
            mock_cfg.return_value = self._make_mock_settings()
            with patch('claude_jsonl_mcp.daemon.health._is_port_listening', return_value=False):
                with patch('claude_jsonl_mcp.daemon.health.get_data_dir') as mock_dd:
                    mock_dd.return_value = Path('/fake/data')
                    get_daemon_status(username='testuser')

        mock_cfg.assert_called_once_with('testuser')
