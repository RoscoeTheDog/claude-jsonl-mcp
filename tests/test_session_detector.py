"""Tests for session detector module."""

import os
import sys
from unittest.mock import MagicMock, patch

import pytest

from claude_jsonl_mcp.daemon import get_active_sessions, is_user_session_active
from claude_jsonl_mcp.daemon.session_detector import (
    _get_linux_sessions,
    _get_macos_sessions,
    _get_windows_sessions,
)


class TestGetActiveSessions:
    """Tests for get_active_sessions function."""

    def test_returns_non_empty_list(self):
        """Test that get_active_sessions returns a non-empty list."""
        sessions = get_active_sessions()
        assert isinstance(sessions, list)
        assert len(sessions) > 0

    def test_returns_strings(self):
        """Test that get_active_sessions returns a list of strings."""
        sessions = get_active_sessions()
        assert all(isinstance(s, str) for s in sessions)


class TestIsUserSessionActive:
    """Tests for is_user_session_active function."""

    def test_current_user_is_active(self):
        """Test that current user is detected as active."""
        result = is_user_session_active()
        assert result is True

    def test_nonexistent_user_is_not_active(self):
        """Test that non-existent user is not detected as active."""
        result = is_user_session_active('NONEXISTENT_USER_12345')
        assert result is False

    def test_accepts_explicit_username(self):
        """Test that function accepts an explicit username."""
        current_user = os.getlogin()
        result = is_user_session_active(current_user)
        assert result is True


class TestWindowsSessions:
    """Tests for Windows session detection."""

    @pytest.mark.skipif(sys.platform != 'win32', reason="Windows only")
    def test_windows_query_session(self):
        """Test Windows query session parsing."""
        sessions = _get_windows_sessions()
        assert isinstance(sessions, list)
        assert len(sessions) > 0

    def test_windows_parsing_with_mock(self):
        """Test Windows session parsing with mock output."""
        mock_output = """SESSIONNAME       USERNAME                 ID  STATE   TYPE        DEVICE
 services                                    0  Disc
 console           Admin                     1  Active
>rdp-tcp#0         TestUser                  2  Active"""

        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(
                stdout=mock_output,
                returncode=0
            )
            sessions = _get_windows_sessions()

            # Should find sessions with 'Active' state
            assert 'console' in sessions or 'rdp-tcp#0' in sessions
            assert len(sessions) >= 1

    def test_windows_fallback_on_error(self):
        """Test Windows session detection falls back to current user on error."""
        with patch('subprocess.run', side_effect=Exception("Command failed")):
            sessions = _get_windows_sessions()
            assert len(sessions) == 1
            assert sessions[0] == os.getlogin()


class TestMacOSSessions:
    """Tests for macOS session detection."""

    @pytest.mark.skipif(sys.platform != 'darwin', reason="macOS only")
    def test_macos_who_command(self):
        """Test macOS who command parsing."""
        sessions = _get_macos_sessions()
        assert isinstance(sessions, list)
        assert len(sessions) > 0

    def test_macos_parsing_with_mock(self):
        """Test macOS session parsing with mock output."""
        mock_output = """user1    console  Jan 31 10:00
user2    ttys000  Jan 31 10:05
user1    ttys001  Jan 31 10:10"""

        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(
                stdout=mock_output,
                returncode=0
            )
            sessions = _get_macos_sessions()

            # Should deduplicate users
            assert 'user1' in sessions
            assert 'user2' in sessions
            assert len(sessions) == 2

    def test_macos_fallback_on_error(self):
        """Test macOS session detection falls back to current user on error."""
        with patch('subprocess.run', side_effect=Exception("Command failed")):
            sessions = _get_macos_sessions()
            assert len(sessions) == 1
            assert sessions[0] == os.getlogin()


class TestLinuxSessions:
    """Tests for Linux session detection."""

    @pytest.mark.skipif(sys.platform == 'win32' or sys.platform == 'darwin',
                        reason="Linux only")
    def test_linux_loginctl_command(self):
        """Test Linux loginctl command parsing."""
        sessions = _get_linux_sessions()
        assert isinstance(sessions, list)
        assert len(sessions) > 0

    def test_linux_loginctl_parsing_with_mock(self):
        """Test Linux loginctl parsing with mock output."""
        mock_output = """1 1000 user1 seat0
2 1001 user2 seat0
3 1000 user1"""

        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(
                stdout=mock_output,
                returncode=0
            )
            sessions = _get_linux_sessions()

            # Should deduplicate users
            assert 'user1' in sessions
            assert 'user2' in sessions
            assert len(sessions) == 2

    def test_linux_fallback_to_who(self):
        """Test Linux falls back to 'who' command when loginctl not found."""
        with patch('subprocess.run', side_effect=FileNotFoundError()):
            with patch('claude_jsonl_mcp.daemon.session_detector._get_macos_sessions') as mock_who:
                mock_who.return_value = ['user1', 'user2']
                sessions = _get_linux_sessions()

                assert sessions == ['user1', 'user2']
                mock_who.assert_called_once()

    def test_linux_fallback_on_error(self):
        """Test Linux session detection falls back to current user on error."""
        with patch('subprocess.run', side_effect=Exception("Command failed")):
            sessions = _get_linux_sessions()
            assert len(sessions) == 1
            assert sessions[0] == os.getlogin()


class TestIntegration:
    """Integration tests for session detection."""

    def test_verification_command(self):
        """Test the verification command from story spec."""
        # This matches the verification command:
        # python -c "from claude_jsonl_mcp.daemon import get_active_sessions; print(get_active_sessions())"
        from claude_jsonl_mcp.daemon import get_active_sessions

        sessions = get_active_sessions()
        assert isinstance(sessions, list)
        assert len(sessions) > 0
        assert all(isinstance(s, str) for s in sessions)
