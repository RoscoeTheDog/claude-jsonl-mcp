"""Tests for the multi-user dispatcher module.

These tests mock Windows-specific APIs (pywin32) at the module level
within the dispatcher module so they work on Windows where real pywin32
is available.
"""

import asyncio
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Import the dispatcher module (requires Windows + pywin32)
pytestmark = pytest.mark.skipif(
    sys.platform != 'win32',
    reason="Dispatcher tests require Windows"
)


@pytest.fixture
def dispatcher_module():
    """Get the dispatcher module reference."""
    from claude_jsonl_mcp.daemon import dispatcher as disp_mod
    return disp_mod


@pytest.fixture
def dispatcher(dispatcher_module, tmp_path, monkeypatch):
    """Create a MultiUserDispatcher with mocked logging."""
    monkeypatch.setenv('PROGRAMDATA', str(tmp_path))
    d = dispatcher_module.MultiUserDispatcher()
    return d


class TestMultiUserDispatcher:
    """Tests for MultiUserDispatcher initialization and lifecycle."""

    def test_init_creates_empty_workers(self, dispatcher):
        """Dispatcher starts with no workers."""
        assert dispatcher.workers == {}
        assert dispatcher.running is True

    def test_init_creates_log_directory(self, dispatcher, tmp_path):
        """Dispatcher creates log directory on init."""
        log_dir = tmp_path / 'claude-jsonl-mcp' / 'logs'
        assert log_dir.exists()


class TestSessionLogon:
    """Tests for session logon handling."""

    def test_logon_creates_worker(self, dispatcher, dispatcher_module, monkeypatch):
        """Session logon for a new user creates a worker."""
        monkeypatch.setattr(
            dispatcher_module, '_get_username_for_session',
            lambda sid: 'alice'
        )
        mock_worker = dispatcher_module.UserWorker(username='alice', session_ids={1})
        monkeypatch.setattr(dispatcher, '_create_worker', lambda u, s: mock_worker)
        monkeypatch.setattr(dispatcher, '_start_worker', lambda w: None)

        dispatcher.on_session_logon(1)

        assert 'alice' in dispatcher.workers
        assert 1 in dispatcher.workers['alice'].session_ids

    def test_logon_adds_session_to_existing_worker(self, dispatcher, dispatcher_module, monkeypatch):
        """Second logon for same user adds session ID, doesn't create new worker."""
        monkeypatch.setattr(
            dispatcher_module, '_get_username_for_session',
            lambda sid: 'alice'
        )

        existing_worker = dispatcher_module.UserWorker(
            username='alice', session_ids={1}
        )
        dispatcher.workers['alice'] = existing_worker

        dispatcher.on_session_logon(2)

        assert len(dispatcher.workers) == 1
        assert 1 in dispatcher.workers['alice'].session_ids
        assert 2 in dispatcher.workers['alice'].session_ids

    def test_logon_skips_system_accounts(self, dispatcher, dispatcher_module, monkeypatch):
        """System accounts like SYSTEM and LOCAL SERVICE are ignored."""
        for account in ['SYSTEM', 'LOCAL SERVICE', 'NETWORK SERVICE', '']:
            monkeypatch.setattr(
                dispatcher_module, '_get_username_for_session',
                lambda sid, a=account: a
            )
            dispatcher.on_session_logon(99)
            assert len(dispatcher.workers) == 0

    def test_logon_skips_none_username(self, dispatcher, dispatcher_module, monkeypatch):
        """Session with no resolvable username is ignored."""
        monkeypatch.setattr(
            dispatcher_module, '_get_username_for_session',
            lambda sid: None
        )

        dispatcher.on_session_logon(1)
        assert len(dispatcher.workers) == 0


class TestSessionLogoff:
    """Tests for session logoff handling."""

    def test_logoff_removes_last_session(self, dispatcher, dispatcher_module, monkeypatch):
        """Logoff of last session stops and removes worker."""
        monkeypatch.setattr(
            dispatcher_module, '_get_username_for_session',
            lambda sid: 'alice'
        )
        monkeypatch.setattr(dispatcher, '_stop_worker', lambda w: None)

        worker = dispatcher_module.UserWorker(username='alice', session_ids={1})
        dispatcher.workers['alice'] = worker

        dispatcher.on_session_logoff(1)

        assert 'alice' not in dispatcher.workers

    def test_logoff_keeps_worker_with_remaining_sessions(self, dispatcher, dispatcher_module, monkeypatch):
        """Logoff with remaining sessions just removes the session ID."""
        monkeypatch.setattr(
            dispatcher_module, '_get_username_for_session',
            lambda sid: 'alice'
        )

        worker = dispatcher_module.UserWorker(
            username='alice', session_ids={1, 2}
        )
        dispatcher.workers['alice'] = worker

        dispatcher.on_session_logoff(1)

        assert 'alice' in dispatcher.workers
        assert 1 not in dispatcher.workers['alice'].session_ids
        assert 2 in dispatcher.workers['alice'].session_ids

    def test_logoff_unknown_session_searches_workers(self, dispatcher, dispatcher_module, monkeypatch):
        """If username lookup fails, search workers by session ID."""
        monkeypatch.setattr(
            dispatcher_module, '_get_username_for_session',
            lambda sid: None
        )
        monkeypatch.setattr(dispatcher, '_stop_worker', lambda w: None)

        worker = dispatcher_module.UserWorker(username='alice', session_ids={5})
        dispatcher.workers['alice'] = worker

        dispatcher.on_session_logoff(5)

        assert 'alice' not in dispatcher.workers


class TestEnumerateExistingSessions:
    """Tests for enumerating existing sessions on startup."""

    def test_enumerate_finds_active_sessions(self, dispatcher, dispatcher_module, monkeypatch):
        """Enumerate finds users with active sessions (state=0)."""
        import win32ts

        monkeypatch.setattr(win32ts, 'WTSEnumerateSessions', lambda server: [
            {'SessionId': 1, 'State': 0},   # Active
            {'SessionId': 2, 'State': 4},   # Disconnected
        ])
        monkeypatch.setattr(win32ts, 'WTSQuerySessionInformation',
                            lambda server, sid, info_type: 'alice')

        monkeypatch.setattr(dispatcher, '_create_worker',
                            lambda u, s: dispatcher_module.UserWorker(username=u, session_ids={s}))
        monkeypatch.setattr(dispatcher, '_start_worker', lambda w: None)

        dispatcher._enumerate_existing_sessions()

        assert 'alice' in dispatcher.workers
        assert 1 in dispatcher.workers['alice'].session_ids

    def test_enumerate_skips_inactive_sessions(self, dispatcher, monkeypatch):
        """Sessions with non-zero state are skipped."""
        import win32ts

        monkeypatch.setattr(win32ts, 'WTSEnumerateSessions', lambda server: [
            {'SessionId': 1, 'State': 4},
            {'SessionId': 2, 'State': 5},
        ])

        dispatcher._enumerate_existing_sessions()

        assert len(dispatcher.workers) == 0

    def test_enumerate_handles_error(self, dispatcher, monkeypatch):
        """Enumerate handles WTS enumeration errors gracefully."""
        import win32ts

        monkeypatch.setattr(win32ts, 'WTSEnumerateSessions',
                            MagicMock(side_effect=Exception("WTS error")))

        dispatcher._enumerate_existing_sessions()
        assert len(dispatcher.workers) == 0


class TestWorkerLifecycle:
    """Tests for worker creation, starting, and stopping."""

    def test_create_worker_sets_paths(self, dispatcher, dispatcher_module, monkeypatch):
        """_create_worker resolves profile and config paths."""
        import win32ts

        monkeypatch.setattr(win32ts, 'WTSQueryUserToken', lambda sid: 42)
        monkeypatch.setattr(
            dispatcher_module, '_get_user_profile_path',
            lambda u: Path('C:/Users/alice')
        )
        monkeypatch.setattr(
            dispatcher_module, 'get_user_config_file_path',
            lambda u: Path('C:/Users/alice/AppData/Local/claude-jsonl-mcp/config/config.json')
        )

        worker = dispatcher._create_worker('alice', 1)

        assert worker.username == 'alice'
        assert 1 in worker.session_ids
        assert worker.user_token == 42
        assert worker.profile_path == Path('C:/Users/alice')
        assert 'config.json' in str(worker.config_path)

    def test_start_worker_skips_disabled_daemon(self, dispatcher, dispatcher_module, monkeypatch):
        """_start_worker skips if daemon.enabled is False in user config."""
        from claude_jsonl_mcp.config import Settings

        mock_settings = MagicMock()
        mock_settings.daemon.enabled = False
        monkeypatch.setattr(Settings, 'from_file', classmethod(lambda cls, p: mock_settings))

        worker = dispatcher_module.UserWorker(
            username='alice',
            session_ids={1},
            user_token=42,
            config_path=Path('C:/fake/config.json'),
            profile_path=Path('C:/Users/alice'),
        )

        dispatcher._start_worker(worker)

        assert worker.process_handle is None
        assert worker.process_id is None

    def test_stop_worker_closes_handles(self, dispatcher, dispatcher_module, monkeypatch):
        """_stop_worker terminates process and closes handles."""
        import win32process
        import win32api

        terminate_mock = MagicMock()
        close_mock = MagicMock()
        monkeypatch.setattr(win32process, 'TerminateProcess', terminate_mock)
        monkeypatch.setattr(win32api, 'CloseHandle', close_mock)

        worker = dispatcher_module.UserWorker(
            username='alice',
            session_ids={1},
            user_token=100,
            process_handle=200,
            process_id=1234,
        )

        dispatcher._stop_worker(worker)

        terminate_mock.assert_called_once_with(200, 0)
        assert worker.process_handle is None
        assert worker.user_token is None

    def test_stop_all_workers(self, dispatcher, dispatcher_module, monkeypatch):
        """_stop_all_workers stops all workers and clears dict."""
        stopped = []
        monkeypatch.setattr(dispatcher, '_stop_worker', lambda w: stopped.append(w.username))

        dispatcher.workers['alice'] = dispatcher_module.UserWorker(
            username='alice', session_ids={1}
        )
        dispatcher.workers['bob'] = dispatcher_module.UserWorker(
            username='bob', session_ids={2}
        )

        dispatcher._stop_all_workers()

        assert len(stopped) == 2
        assert 'alice' in stopped
        assert 'bob' in stopped
        assert len(dispatcher.workers) == 0


class TestPollWorkers:
    """Tests for worker health polling."""

    def test_poll_restarts_crashed_worker(self, dispatcher, dispatcher_module, monkeypatch):
        """Poll detects exited process and restarts."""
        import win32process
        import win32api
        import win32ts

        monkeypatch.setattr(win32process, 'GetExitCodeProcess', lambda h: 1)
        monkeypatch.setattr(win32api, 'CloseHandle', lambda h: None)
        monkeypatch.setattr(win32ts, 'WTSQueryUserToken', lambda sid: 42)

        # Mock port check so it doesn't hit the real network
        monkeypatch.setattr(dispatcher, '_wait_for_port_release', lambda h, p: True)

        started = []
        monkeypatch.setattr(dispatcher, '_start_worker', lambda w: started.append(w.username))

        worker = dispatcher_module.UserWorker(
            username='alice',
            session_ids={1},
            user_token=100,
            process_handle=200,
            process_id=1234,
        )
        dispatcher.workers['alice'] = worker

        dispatcher._poll_workers()

        assert len(started) == 1
        assert started[0] == 'alice'
        assert worker.process_handle is None

    def test_poll_skips_healthy_worker(self, dispatcher, dispatcher_module, monkeypatch):
        """Poll does not restart a worker that is still running."""
        import win32process

        monkeypatch.setattr(win32process, 'GetExitCodeProcess', lambda h: 259)  # STILL_ACTIVE

        started = []
        monkeypatch.setattr(dispatcher, '_start_worker', lambda w: started.append(w.username))

        worker = dispatcher_module.UserWorker(
            username='alice',
            session_ids={1},
            user_token=100,
            process_handle=200,
            process_id=1234,
        )
        dispatcher.workers['alice'] = worker

        dispatcher._poll_workers()

        assert len(started) == 0


class TestConfigReload:
    """Tests for config file change detection."""

    def test_config_change_triggers_restart(self, dispatcher, dispatcher_module, monkeypatch, tmp_path):
        """Config file mtime change triggers worker restart."""
        config_file = tmp_path / 'config.json'
        config_file.write_text('{"daemon": {"enabled": true}}')

        worker = dispatcher_module.UserWorker(
            username='alice',
            session_ids={1},
            user_token=100,
            config_path=config_file,
            config_mtime=0.0,
            process_handle=200,
            process_id=1234,
        )

        monkeypatch.setattr(dispatcher, '_stop_worker', lambda w: None)
        started = []
        monkeypatch.setattr(dispatcher, '_start_worker', lambda w: started.append(w.username))

        dispatcher._check_config_reload(worker)

        assert len(started) == 1
        assert started[0] == 'alice'

    def test_no_config_change_no_restart(self, dispatcher, dispatcher_module, tmp_path):
        """No config file change means no restart."""
        config_file = tmp_path / 'config.json'
        config_file.write_text('{"daemon": {"enabled": true}}')

        current_mtime = config_file.stat().st_mtime

        worker = dispatcher_module.UserWorker(
            username='alice',
            session_ids={1},
            config_path=config_file,
            config_mtime=current_mtime,
            process_handle=200,
        )

        # _check_config_reload should not trigger restart
        # If it tried, it would call _stop_worker/_start_worker which aren't mocked
        # and would try win32 APIs - the test passes silently if no restart
        dispatcher._check_config_reload(worker)

    def test_missing_config_skipped(self, dispatcher, dispatcher_module):
        """Missing config file is silently skipped."""
        worker = dispatcher_module.UserWorker(
            username='alice',
            session_ids={1},
            config_path=Path('C:/nonexistent/config.json'),
        )

        dispatcher._check_config_reload(worker)


class TestUserWorkerDataclass:
    """Tests for the UserWorker dataclass."""

    def test_default_values(self, dispatcher_module):
        """UserWorker has sensible defaults."""
        worker = dispatcher_module.UserWorker(username='test')
        assert worker.username == 'test'
        assert worker.session_ids == set()
        assert worker.user_token is None
        assert worker.config_path is None
        assert worker.config_mtime is None
        assert worker.profile_path is None
        assert worker.process_handle is None
        assert worker.process_id is None
        assert worker.stderr_file is None

    def test_session_id_tracking(self, dispatcher_module):
        """Session IDs can be added and removed."""
        worker = dispatcher_module.UserWorker(username='test', session_ids={1, 2})
        assert len(worker.session_ids) == 2

        worker.session_ids.add(3)
        assert 3 in worker.session_ids

        worker.session_ids.discard(1)
        assert 1 not in worker.session_ids
        assert len(worker.session_ids) == 2


class TestGetUsernameForSession:
    """Tests for the _get_username_for_session helper."""

    def test_returns_username(self, dispatcher_module, monkeypatch):
        """Returns username for valid session."""
        import win32ts
        monkeypatch.setattr(win32ts, 'WTSQuerySessionInformation',
                            lambda server, sid, info: 'alice')

        result = dispatcher_module._get_username_for_session(1)
        assert result == 'alice'

    def test_returns_none_on_empty(self, dispatcher_module, monkeypatch):
        """Returns None for empty username."""
        import win32ts
        monkeypatch.setattr(win32ts, 'WTSQuerySessionInformation',
                            lambda server, sid, info: '')

        result = dispatcher_module._get_username_for_session(1)
        assert result is None

    def test_returns_none_on_error(self, dispatcher_module, monkeypatch):
        """Returns None when WTS query fails."""
        import win32ts
        monkeypatch.setattr(win32ts, 'WTSQuerySessionInformation',
                            MagicMock(side_effect=Exception("WTS error")))

        result = dispatcher_module._get_username_for_session(1)
        assert result is None


class TestDispatcherRunLoop:
    """Tests for the async run loop."""

    def test_run_stops_on_running_false(self, dispatcher, monkeypatch):
        """Run loop exits when running is set to False."""
        call_count = 0

        def mock_poll():
            nonlocal call_count
            call_count += 1
            if call_count >= 2:
                dispatcher.running = False

        monkeypatch.setattr(dispatcher, '_poll_workers', mock_poll)
        monkeypatch.setattr(dispatcher, '_enumerate_existing_sessions', lambda: None)
        monkeypatch.setattr(dispatcher, '_stop_all_workers', lambda: None)

        asyncio.run(dispatcher.run())

        assert call_count >= 2
        assert dispatcher.running is False


class TestPortReleasePollInterval:
    """Tests for PORT_RELEASE_POLL_INTERVAL constant."""

    def test_constant_exists(self, dispatcher_module):
        """PORT_RELEASE_POLL_INTERVAL constant is defined."""
        assert hasattr(dispatcher_module, 'PORT_RELEASE_POLL_INTERVAL')

    def test_constant_value(self, dispatcher_module):
        """PORT_RELEASE_POLL_INTERVAL is 0.5 seconds."""
        assert dispatcher_module.PORT_RELEASE_POLL_INTERVAL == 0.5

    def test_wait_for_port_release_uses_constant(self, dispatcher, dispatcher_module, monkeypatch):
        """_wait_for_port_release uses PORT_RELEASE_POLL_INTERVAL, not a hardcoded value."""
        sleep_calls = []
        monkeypatch.setattr(dispatcher_module.time, 'sleep',
                            lambda s: sleep_calls.append(s))
        monkeypatch.setattr(dispatcher, '_check_port_available',
                            lambda h, p: (False, None))

        dispatcher._wait_for_port_release('127.0.0.1', 8422)

        assert all(s == dispatcher_module.PORT_RELEASE_POLL_INTERVAL for s in sleep_calls)


class TestCircuitBreakerStatePersistence:
    """Tests for circuit breaker state persistence methods."""

    def test_write_circuit_breaker_state_creates_file(
        self, dispatcher, dispatcher_module, monkeypatch, tmp_path
    ):
        """_write_circuit_breaker_state writes JSON to user log directory."""
        import json as json_mod

        monkeypatch.setattr(dispatcher_module, 'get_user_logs_dir',
                            lambda username: tmp_path / username / 'logs')

        worker = dispatcher_module.UserWorker(
            username='alice',
            consecutive_failures=3,
            next_restart_at=1000.0,
        )

        dispatcher._write_circuit_breaker_state(worker)

        state_path = tmp_path / 'alice' / 'logs' / 'circuit_breaker_state.json'
        assert state_path.exists()

        state = json_mod.loads(state_path.read_text(encoding='utf-8'))
        assert state['username'] == 'alice'
        assert state['consecutive_failures'] == 3
        assert state['next_restart_at'] == 1000.0
        assert 'last_failure_time' in state
        assert 'backoff_seconds' in state

    def test_write_circuit_breaker_state_creates_directory(
        self, dispatcher, dispatcher_module, monkeypatch, tmp_path
    ):
        """_write_circuit_breaker_state creates log directory if missing."""
        log_dir = tmp_path / 'new_user' / 'logs'
        monkeypatch.setattr(dispatcher_module, 'get_user_logs_dir',
                            lambda username: log_dir)
        assert not log_dir.exists()

        worker = dispatcher_module.UserWorker(
            username='new_user',
            consecutive_failures=1,
        )

        dispatcher._write_circuit_breaker_state(worker)

        assert log_dir.exists()

    def test_clear_circuit_breaker_state_removes_file(
        self, dispatcher, dispatcher_module, monkeypatch, tmp_path
    ):
        """_clear_circuit_breaker_state deletes the state JSON file."""
        log_dir = tmp_path / 'alice' / 'logs'
        log_dir.mkdir(parents=True)
        state_path = log_dir / 'circuit_breaker_state.json'
        state_path.write_text('{}', encoding='utf-8')

        monkeypatch.setattr(dispatcher_module, 'get_user_logs_dir',
                            lambda username: log_dir)

        worker = dispatcher_module.UserWorker(username='alice')

        dispatcher._clear_circuit_breaker_state(worker)

        assert not state_path.exists()

    def test_clear_circuit_breaker_state_no_error_if_missing(
        self, dispatcher, dispatcher_module, monkeypatch, tmp_path
    ):
        """_clear_circuit_breaker_state does not raise if file doesn't exist."""
        log_dir = tmp_path / 'alice' / 'logs'
        monkeypatch.setattr(dispatcher_module, 'get_user_logs_dir',
                            lambda username: log_dir)

        worker = dispatcher_module.UserWorker(username='alice')

        # Must not raise even though the file and directory don't exist
        dispatcher._clear_circuit_breaker_state(worker)

    def test_poll_workers_writes_state_on_failure(
        self, dispatcher, dispatcher_module, monkeypatch
    ):
        """_poll_workers calls _write_circuit_breaker_state after recording failure."""
        import win32process
        import win32api
        import win32ts

        monkeypatch.setattr(win32process, 'GetExitCodeProcess', lambda h: 1)
        monkeypatch.setattr(win32api, 'CloseHandle', lambda h: None)
        monkeypatch.setattr(win32ts, 'WTSQueryUserToken', lambda sid: 42)
        monkeypatch.setattr(dispatcher, '_wait_for_port_release', lambda h, p: True)
        monkeypatch.setattr(dispatcher, '_start_worker', lambda w: None)

        write_calls = []
        monkeypatch.setattr(dispatcher, '_write_circuit_breaker_state',
                            lambda w: write_calls.append(w.username))

        worker = dispatcher_module.UserWorker(
            username='alice',
            session_ids={1},
            user_token=100,
            process_handle=200,
            process_id=1234,
        )
        dispatcher.workers['alice'] = worker

        dispatcher._poll_workers()

        assert len(write_calls) == 1
        assert write_calls[0] == 'alice'

    def test_poll_workers_clears_state_on_recovery(
        self, dispatcher, dispatcher_module, monkeypatch
    ):
        """_poll_workers calls _clear_circuit_breaker_state when worker recovers."""
        import win32process

        monkeypatch.setattr(win32process, 'GetExitCodeProcess', lambda h: 259)  # STILL_ACTIVE

        clear_calls = []
        monkeypatch.setattr(dispatcher, '_clear_circuit_breaker_state',
                            lambda w: clear_calls.append(w.username))

        worker = dispatcher_module.UserWorker(
            username='alice',
            session_ids={1},
            user_token=100,
            process_handle=200,
            process_id=1234,
            started_at=0.0,  # force past grace period
            consecutive_failures=3,
        )
        dispatcher.workers['alice'] = worker

        # Mock port listening as healthy
        monkeypatch.setattr(dispatcher, '_is_port_listening', lambda h, p: True)

        from claude_jsonl_mcp.config import Settings
        mock_settings = MagicMock()
        mock_settings.daemon.host = '127.0.0.1'
        mock_settings.daemon.port = 8422
        worker.config_path = MagicMock()
        monkeypatch.setattr(Settings, 'from_file', classmethod(lambda cls, p: mock_settings))

        dispatcher._poll_workers()

        assert len(clear_calls) == 1
        assert clear_calls[0] == 'alice'
