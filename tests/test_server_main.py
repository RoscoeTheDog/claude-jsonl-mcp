"""Tests for server.py main() entry point and /health endpoint."""

import time
from unittest.mock import MagicMock, patch

import pytest
from starlette.testclient import TestClient

from claude_jsonl_mcp import __version__
from claude_jsonl_mcp import server as server_module
from claude_jsonl_mcp.server import _health_handler, mcp


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_health_app():
    """Build a minimal Starlette test app exposing only /health."""
    from starlette.applications import Starlette
    from starlette.routing import Route

    app = Starlette(routes=[Route("/health", _health_handler)])
    return app


# ---------------------------------------------------------------------------
# AC-3.5: /health endpoint
# ---------------------------------------------------------------------------

class TestHealthEndpoint:
    """Covers AC-3.5: /health returns JSON with expected fields."""

    def setup_method(self):
        # Ensure uptime is positive by setting start time before each test.
        server_module._server_start_time = time.time() - 5.0

    def test_health_returns_200(self):
        """GET /health responds with HTTP 200."""
        client = TestClient(_make_health_app(), raise_server_exceptions=True)
        response = client.get("/health")
        assert response.status_code == 200

    def test_health_status_ok(self):
        """GET /health body contains status='ok'."""
        client = TestClient(_make_health_app())
        data = client.get("/health").json()
        assert data["status"] == "ok"

    def test_health_version_matches(self):
        """GET /health version field matches package __version__.

        Covers: test_health_version_matches / AC-3.5
        """
        client = TestClient(_make_health_app())
        data = client.get("/health").json()
        assert data["version"] == __version__

    def test_health_uptime_seconds_present(self):
        """GET /health includes uptime_seconds as a non-negative float."""
        client = TestClient(_make_health_app())
        data = client.get("/health").json()
        assert "uptime_seconds" in data
        assert isinstance(data["uptime_seconds"], (int, float))
        assert data["uptime_seconds"] >= 0

    def test_health_circuit_breaker_present(self):
        """GET /health includes circuit_breaker field (None when healthy, dict when degraded)."""
        client = TestClient(_make_health_app())
        data = client.get("/health").json()
        assert "circuit_breaker" in data
        # None when no CB state file exists, dict when circuit breaker is active
        assert data["circuit_breaker"] is None or isinstance(data["circuit_breaker"], dict)

    def test_health_all_required_fields(self):
        """GET /health contains all four required fields."""
        client = TestClient(_make_health_app())
        data = client.get("/health").json()
        assert set(data.keys()) >= {"status", "version", "uptime_seconds", "circuit_breaker"}


# ---------------------------------------------------------------------------
# AC-3.4: PID logging
# ---------------------------------------------------------------------------

class TestMainLogsPid:
    """Covers AC-3.4: main() logs startup message including PID via os.getpid()."""

    def test_main_logs_pid(self, tmp_path, monkeypatch):
        """main() logs a message containing the process PID."""
        import os

        logged_messages = []

        # Patch logger.info to capture calls instead of actually logging.
        monkeypatch.setattr(
            server_module.logger,
            "info",
            lambda msg, *a, **kw: logged_messages.append(str(msg)),
        )
        # Patch logger.add to prevent file handler creation.
        monkeypatch.setattr(server_module.logger, "add", lambda *a, **kw: None)

        # Stub out everything after logging setup so main() doesn't try to run a server.
        monkeypatch.setattr(server_module, "anyio", MagicMock())
        monkeypatch.setattr(server_module, "uvicorn", MagicMock())

        # Provide a minimal settings stub.
        fake_settings = MagicMock()
        fake_settings.daemon.host = "127.0.0.1"
        fake_settings.daemon.port = 8422
        fake_settings.daemon.transport = "sse"

        # Stub get_logs_dir to return a real temp directory.
        with patch("claude_jsonl_mcp.config.Settings", return_value=fake_settings), \
             patch("claude_jsonl_mcp.paths.get_logs_dir", return_value=tmp_path), \
             patch("claude_jsonl_mcp.server.socket.socket") as mock_sock_cls, \
             patch.object(server_module.mcp, "http_app", return_value=MagicMock()):
            mock_sock = MagicMock()
            mock_sock_cls.return_value = mock_sock
            mock_sock.bind.return_value = None

            server_module.main()

        pid_str = str(os.getpid())
        assert any(pid_str in msg for msg in logged_messages), (
            f"Expected PID {pid_str} in logged messages: {logged_messages}"
        )


# ---------------------------------------------------------------------------
# AC-3.3: non-localhost security warning
# ---------------------------------------------------------------------------

class TestNonLocalhostWarning:
    """Covers AC-3.3: security warning when binding to non-localhost address."""

    def _run_main_with_host(self, host, monkeypatch, tmp_path):
        """Helper: run main() with a custom host, return (info_msgs, warning_msgs)."""
        info_msgs = []
        warning_msgs = []

        monkeypatch.setattr(
            server_module.logger, "info",
            lambda msg, *a, **kw: info_msgs.append(str(msg)),
        )
        monkeypatch.setattr(
            server_module.logger, "warning",
            lambda msg, *a, **kw: warning_msgs.append(str(msg)),
        )
        monkeypatch.setattr(server_module.logger, "add", lambda *a, **kw: None)
        monkeypatch.setattr(server_module, "anyio", MagicMock())
        monkeypatch.setattr(server_module, "uvicorn", MagicMock())

        fake_settings = MagicMock()
        fake_settings.daemon.host = host
        fake_settings.daemon.port = 8422
        fake_settings.daemon.transport = "sse"

        with patch("claude_jsonl_mcp.config.Settings", return_value=fake_settings), \
             patch("claude_jsonl_mcp.paths.get_logs_dir", return_value=tmp_path), \
             patch("claude_jsonl_mcp.server.socket.socket") as mock_sock_cls, \
             patch.object(server_module.mcp, "http_app", return_value=MagicMock()):
            mock_sock = MagicMock()
            mock_sock_cls.return_value = mock_sock
            mock_sock.bind.return_value = None

            server_module.main()

        return info_msgs, warning_msgs

    def test_non_localhost_emits_warning(self, tmp_path, monkeypatch):
        """A security warning is logged when host is 0.0.0.0."""
        _, warnings = self._run_main_with_host("0.0.0.0", monkeypatch, tmp_path)
        assert any("Security warning" in w for w in warnings), (
            f"Expected security warning, got: {warnings}"
        )

    def test_localhost_no_warning(self, tmp_path, monkeypatch):
        """No security warning is logged when host is 127.0.0.1."""
        _, warnings = self._run_main_with_host("127.0.0.1", monkeypatch, tmp_path)
        assert not any("Security warning" in w for w in warnings), (
            f"Unexpected security warning for localhost: {warnings}"
        )

    def test_localhost_name_no_warning(self, tmp_path, monkeypatch):
        """No security warning is logged when host is 'localhost'."""
        _, warnings = self._run_main_with_host("localhost", monkeypatch, tmp_path)
        assert not any("Security warning" in w for w in warnings)


# ---------------------------------------------------------------------------
# AC-3.1: file-based loguru logging via get_logs_dir()
# ---------------------------------------------------------------------------

class TestLoguruFileLogging:
    """Covers AC-3.1: main() calls logger.add() with a path under get_logs_dir()."""

    def test_loguru_file_configured(self, tmp_path, monkeypatch):
        """logger.add() is called with a path under get_logs_dir()."""
        add_calls = []

        monkeypatch.setattr(
            server_module.logger, "add",
            lambda path, **kw: add_calls.append(path),
        )
        monkeypatch.setattr(server_module.logger, "info", lambda *a, **kw: None)
        monkeypatch.setattr(server_module.logger, "warning", lambda *a, **kw: None)
        monkeypatch.setattr(server_module, "anyio", MagicMock())
        monkeypatch.setattr(server_module, "uvicorn", MagicMock())

        fake_settings = MagicMock()
        fake_settings.daemon.host = "127.0.0.1"
        fake_settings.daemon.port = 8422
        fake_settings.daemon.transport = "sse"

        with patch("claude_jsonl_mcp.config.Settings", return_value=fake_settings), \
             patch("claude_jsonl_mcp.paths.get_logs_dir", return_value=tmp_path), \
             patch("claude_jsonl_mcp.server.socket.socket") as mock_sock_cls, \
             patch.object(server_module.mcp, "http_app", return_value=MagicMock()):
            mock_sock = MagicMock()
            mock_sock_cls.return_value = mock_sock
            mock_sock.bind.return_value = None

            server_module.main()

        assert add_calls, "logger.add() was never called"
        log_path = str(add_calls[0])
        assert str(tmp_path) in log_path, (
            f"Expected log path under {tmp_path}, got: {log_path}"
        )
