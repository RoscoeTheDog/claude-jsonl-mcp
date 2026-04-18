"""Tests for logging_setup.py - loguru configuration."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import call, patch

import pytest


class TestSetupLogging:
    """Tests for setup_logging()."""

    def test_calls_logger_remove(self, tmp_path):
        """setup_logging() calls logger.remove() to clear default handler."""
        with patch('claude_jsonl_mcp.logging_setup.logger') as mock_logger:
            from claude_jsonl_mcp.logging_setup import setup_logging
            setup_logging(log_dir=tmp_path)
        mock_logger.remove.assert_called_once()

    def test_adds_two_handlers(self, tmp_path):
        """setup_logging() adds stderr and file handlers."""
        with patch('claude_jsonl_mcp.logging_setup.logger') as mock_logger:
            from claude_jsonl_mcp.logging_setup import setup_logging
            setup_logging(log_dir=tmp_path)
        assert mock_logger.add.call_count == 2

    def test_stderr_handler_has_enqueue(self, tmp_path):
        """stderr handler is added with enqueue=True."""
        with patch('claude_jsonl_mcp.logging_setup.logger') as mock_logger:
            from claude_jsonl_mcp.logging_setup import setup_logging
            import sys
            setup_logging(log_dir=tmp_path)

        # First call is stderr handler
        first_call_kwargs = mock_logger.add.call_args_list[0][1]
        assert first_call_kwargs.get('enqueue') is True

    def test_file_handler_has_enqueue(self, tmp_path):
        """File handler is added with enqueue=True."""
        with patch('claude_jsonl_mcp.logging_setup.logger') as mock_logger:
            from claude_jsonl_mcp.logging_setup import setup_logging
            setup_logging(log_dir=tmp_path)

        # Second call is file handler
        second_call_kwargs = mock_logger.add.call_args_list[1][1]
        assert second_call_kwargs.get('enqueue') is True

    def test_file_handler_serialize_true(self, tmp_path):
        """File handler has serialize=True."""
        with patch('claude_jsonl_mcp.logging_setup.logger') as mock_logger:
            from claude_jsonl_mcp.logging_setup import setup_logging
            setup_logging(log_dir=tmp_path)

        second_call_kwargs = mock_logger.add.call_args_list[1][1]
        assert second_call_kwargs.get('serialize') is True

    def test_file_handler_diagnose_false(self, tmp_path):
        """File handler has diagnose=False."""
        with patch('claude_jsonl_mcp.logging_setup.logger') as mock_logger:
            from claude_jsonl_mcp.logging_setup import setup_logging
            setup_logging(log_dir=tmp_path)

        second_call_kwargs = mock_logger.add.call_args_list[1][1]
        assert second_call_kwargs.get('diagnose') is False

    def test_file_handler_retention_7_days(self, tmp_path):
        """File handler has retention='7 days'."""
        with patch('claude_jsonl_mcp.logging_setup.logger') as mock_logger:
            from claude_jsonl_mcp.logging_setup import setup_logging
            setup_logging(log_dir=tmp_path)

        second_call_kwargs = mock_logger.add.call_args_list[1][1]
        assert second_call_kwargs.get('retention') == '7 days'

    def test_file_handler_compression_gz(self, tmp_path):
        """File handler has compression='gz'."""
        with patch('claude_jsonl_mcp.logging_setup.logger') as mock_logger:
            from claude_jsonl_mcp.logging_setup import setup_logging
            setup_logging(log_dir=tmp_path)

        second_call_kwargs = mock_logger.add.call_args_list[1][1]
        assert second_call_kwargs.get('compression') == 'gz'

    def test_file_handler_rotation_10mb(self, tmp_path):
        """File handler has rotation='10 MB'."""
        with patch('claude_jsonl_mcp.logging_setup.logger') as mock_logger:
            from claude_jsonl_mcp.logging_setup import setup_logging
            setup_logging(log_dir=tmp_path)

        second_call_kwargs = mock_logger.add.call_args_list[1][1]
        assert second_call_kwargs.get('rotation') == '10 MB'

    def test_log_dir_created(self, tmp_path):
        """setup_logging() creates log directory if it does not exist."""
        log_dir = tmp_path / 'nested' / 'logs'
        assert not log_dir.exists()
        with patch('claude_jsonl_mcp.logging_setup.logger'):
            from claude_jsonl_mcp.logging_setup import setup_logging
            setup_logging(log_dir=log_dir)
        assert log_dir.exists()

    def test_log_level_passed_to_handlers(self, tmp_path):
        """Log level is passed to file handler (USL: file at level, console at console_level)."""
        with patch('claude_jsonl_mcp.logging_setup.logger') as mock_logger:
            from claude_jsonl_mcp.logging_setup import setup_logging
            setup_logging(level='DEBUG', console_level='DEBUG', log_dir=tmp_path)

        for call_args in mock_logger.add.call_args_list:
            assert call_args[1].get('level') == 'DEBUG'


class TestGetLogger:
    """Tests for get_logger()."""

    def test_returns_bound_logger(self):
        """get_logger() returns a logger bound with the given name."""
        with patch('claude_jsonl_mcp.logging_setup.logger') as mock_logger:
            mock_bound = object()
            mock_logger.bind.return_value = mock_bound
            from claude_jsonl_mcp.logging_setup import get_logger
            result = get_logger('test-name')

        mock_logger.bind.assert_called_once_with(name='test-name')
        assert result is mock_bound
