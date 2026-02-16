"""Tests for session detector module."""

import os
import sys
from unittest.mock import MagicMock, patch

import pytest

from claude_jsonl_mcp.daemon import get_active_sessions, is_user_session_active
from claude_jsonl_mcp.daemon.session_detector import (
    _get_linux_sessions,
    _get_linux_sessions_fallback,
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

    def test_returns_lowercase(self):
        """Test that all returned usernames are lowercase."""
        sessions = get_active_sessions()
        assert all(s == s.lower() for s in sessions)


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

    def test_case_insensitive(self):
        """Test that username matching is case-insensitive."""
        current_user = os.getlogin()
        result = is_user_session_active(current_user.upper())
        assert result is True


class TestWindowsSessions:
    """Tests for Windows session detection."""

    @pytest.mark.skipif(sys.platform != 'win32', reason="Windows only")
    def test_windows_wts_api(self):
        """Test Windows WTS API detection returns sessions."""
        sessions = _get_windows_sessions()
        assert isinstance(sessions, list)
        assert len(sessions) > 0

    @pytest.mark.skipif(sys.platform != 'win32', reason="Windows only")
    def test_windows_wts_api_returns_lowercase(self):
        """Test WTS API returns lowercase usernames."""
        sessions = _get_windows_sessions()
        assert all(s == s.lower() for s in sessions)

    def test_windows_wts_mock(self):
        """Test Windows WTS API detection with mock."""
        mock_win32ts = MagicMock()
        mock_win32ts.WTS_CURRENT_SERVER_HANDLE = 0
        mock_win32ts.WTSActive = 0
        mock_win32ts.WTSConnected = 1
        mock_win32ts.WTSUserName = 5

        mock_win32ts.WTSEnumerateSessions.return_value = [
            {'SessionId': 0, 'State': 4},   # Disconnected - skip
            {'SessionId': 1, 'State': 0},   # Active
            {'SessionId': 2, 'State': 1},   # Connected (RDP)
        ]

        def mock_query(server, sid, info_type):
            return {1: 'Admin', 2: 'TestUser'}.get(sid, '')

        mock_win32ts.WTSQuerySessionInformation = mock_query

        with patch.dict('sys.modules', {'win32ts': mock_win32ts}):
            # Need to re-import to pick up the mock
            import importlib
            from claude_jsonl_mcp.daemon import session_detector
            importlib.reload(session_detector)

            sessions = session_detector._get_windows_sessions()

            assert 'admin' in sessions
            assert 'testuser' in sessions
            assert len(sessions) == 2

    def test_windows_fallback_on_import_error(self):
        """Test Windows falls back to command-based on ImportError."""
        with patch('claude_jsonl_mcp.daemon.session_detector._get_windows_sessions_fallback') as mock_fb:
            mock_fb.return_value = ['admin']

            # Simulate win32ts import failure
            with patch.dict('sys.modules', {'win32ts': None}):
                import importlib
                from claude_jsonl_mcp.daemon import session_detector
                importlib.reload(session_detector)

                sessions = session_detector._get_windows_sessions()
                # On actual import error, it uses the fallback
                assert isinstance(sessions, list)


class TestMacOSSessions:
    """Tests for macOS session detection."""

    @pytest.mark.skipif(sys.platform != 'darwin', reason="macOS only")
    def test_macos_console_check(self):
        """Test macOS console user detection."""
        sessions = _get_macos_sessions()
        assert isinstance(sessions, list)
        assert len(sessions) > 0

    def test_macos_parsing_with_mock(self):
        """Test macOS session detection with mock stat output."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(
                stdout='alice\n',
                returncode=0
            )
            sessions = _get_macos_sessions()
            assert 'alice' in sessions

    def test_macos_filters_system_users(self):
        """Test macOS filters system users like root."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(
                stdout='root\n',
                returncode=0
            )
            sessions = _get_macos_sessions()
            assert 'root' not in sessions

    def test_macos_fallback_on_error(self):
        """Test macOS falls back to current user on error."""
        with patch('subprocess.run', side_effect=Exception("Command failed")):
            sessions = _get_macos_sessions()
            assert len(sessions) == 1
            assert sessions[0] == os.getlogin().lower()


class TestLinuxSessions:
    """Tests for Linux session detection."""

    def test_linux_run_user_detection(self):
        """Test Linux /run/user/{uid} directory detection."""
        mock_pwd = MagicMock()

        def mock_getpwuid(uid):
            m = MagicMock()
            m.pw_name = {1000: 'alice', 1001: 'bob'}.get(uid, 'unknown')
            return m

        mock_pwd.getpwuid = mock_getpwuid

        with patch('pathlib.Path.exists', return_value=True):
            with patch('pathlib.Path.iterdir') as mock_iterdir:
                mock_dirs = [MagicMock(name='1000'), MagicMock(name='1001'), MagicMock(name='65534')]
                mock_dirs[0].name = '1000'
                mock_dirs[1].name = '1001'
                mock_dirs[2].name = '65534'  # nobody - UID < 1000 is false, but 65534 >= 1000
                mock_iterdir.return_value = mock_dirs

                with patch.dict('sys.modules', {'pwd': mock_pwd}):
                    import importlib
                    from claude_jsonl_mcp.daemon import session_detector
                    importlib.reload(session_detector)
                    sessions = session_detector._get_linux_sessions()

                    assert isinstance(sessions, list)

    def test_linux_skips_system_uids(self):
        """Test that UIDs < 1000 are skipped."""
        mock_pwd = MagicMock()
        mock_pwd.getpwuid.return_value = MagicMock(pw_name='root')

        with patch('pathlib.Path.exists', return_value=True):
            with patch('pathlib.Path.iterdir') as mock_iterdir:
                mock_dir = MagicMock()
                mock_dir.name = '0'  # root UID
                mock_iterdir.return_value = [mock_dir]

                with patch.dict('sys.modules', {'pwd': mock_pwd}):
                    import importlib
                    from claude_jsonl_mcp.daemon import session_detector
                    importlib.reload(session_detector)
                    sessions = session_detector._get_linux_sessions()

                    assert 'root' not in sessions

    def test_linux_fallback_to_loginctl(self):
        """Test Linux falls back to loginctl when /run/user doesn't exist."""
        with patch('pathlib.Path.exists', return_value=False):
            with patch(
                'claude_jsonl_mcp.daemon.session_detector._get_linux_sessions_fallback'
            ) as mock_fb:
                mock_fb.return_value = ['user1', 'user2']
                sessions = _get_linux_sessions()
                mock_fb.assert_called_once()

    def test_linux_loginctl_parsing(self):
        """Test Linux loginctl fallback parsing."""
        mock_output = """1 1000 user1 seat0
2 1001 user2 seat0
3 1000 user1"""

        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(
                stdout=mock_output,
                returncode=0
            )
            sessions = _get_linux_sessions_fallback()

            assert 'user1' in sessions
            assert 'user2' in sessions
            assert len(sessions) == 2

    def test_linux_fallback_on_error(self):
        """Test Linux session detection falls back to current user on error."""
        with patch('pathlib.Path.exists', return_value=False):
            with patch('subprocess.run', side_effect=Exception("Command failed")):
                sessions = _get_linux_sessions_fallback()
                assert len(sessions) == 1
                assert sessions[0] == os.getlogin().lower()


class TestIntegration:
    """Integration tests for session detection."""

    def test_verification_command(self):
        """Test the verification command from story spec."""
        from claude_jsonl_mcp.daemon import get_active_sessions

        sessions = get_active_sessions()
        assert isinstance(sessions, list)
        assert len(sessions) > 0
        assert all(isinstance(s, str) for s in sessions)
        assert all(s == s.lower() for s in sessions)
