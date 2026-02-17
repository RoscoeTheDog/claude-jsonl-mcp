"""Tests for scripts/configure_claude_code.py."""

import json
from pathlib import Path

import pytest

import scripts.configure_claude_code as ccc


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _patch_home(monkeypatch, tmp_path: Path) -> Path:
    """Redirect Path.home() to tmp_path so tests never touch real config."""
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    return tmp_path


# ---------------------------------------------------------------------------
# configure_claude_code / add_mcp_server
# ---------------------------------------------------------------------------


class TestConfigureClaudeCode:
    def test_writes_sse_config(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        ccc.add_mcp_server(port=8422, venv_path=None)
        config_file = tmp_path / ".claude.json"
        assert config_file.exists()
        config = json.loads(config_file.read_text(encoding="utf-8"))
        assert config["mcpServers"]["claude-jsonl-mcp"]["type"] == "sse"
        assert "8422" in config["mcpServers"]["claude-jsonl-mcp"]["url"]

    def test_custom_port(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        ccc.add_mcp_server(port=9000, venv_path=None)
        config = json.loads((tmp_path / ".claude.json").read_text(encoding="utf-8"))
        assert "9000" in config["mcpServers"]["claude-jsonl-mcp"]["url"]

    def test_does_not_overwrite_existing(self, tmp_path, monkeypatch, capsys):
        _patch_home(monkeypatch, tmp_path)
        ccc.add_mcp_server(port=8422, venv_path=None)
        ccc.add_mcp_server(port=8422, venv_path=None)
        # Second call should warn but not crash
        captured = capsys.readouterr()
        assert "already configured" in captured.out


# ---------------------------------------------------------------------------
# get_manifest_path
# ---------------------------------------------------------------------------


class TestGetManifestPath:
    def test_returns_correct_path(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        result = ccc.get_manifest_path()
        assert result == tmp_path / ".claude" / "mcp-daemons.json"


# ---------------------------------------------------------------------------
# register_in_manifest
# ---------------------------------------------------------------------------


class TestRegisterInManifest:
    def test_creates_manifest_if_missing(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        ccc.register_in_manifest("my-daemon", "/some/config.json", default_port=1234)
        manifest_path = tmp_path / ".claude" / "mcp-daemons.json"
        assert manifest_path.exists()
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert "my-daemon" in data
        assert data["my-daemon"]["defaultPort"] == 1234
        assert data["my-daemon"]["configPath"] == "/some/config.json"
        assert data["my-daemon"]["host"] == "127.0.0.1"
        assert data["my-daemon"]["urlPath"] == "/sse"

    def test_upserts_existing_entry(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        ccc.register_in_manifest("svc", "/old.json", default_port=100)
        ccc.register_in_manifest("svc", "/new.json", default_port=200)
        data = json.loads(
            (tmp_path / ".claude" / "mcp-daemons.json").read_text(encoding="utf-8")
        )
        assert data["svc"]["defaultPort"] == 200
        assert data["svc"]["configPath"] == "/new.json"

    def test_preserves_other_entries(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        ccc.register_in_manifest("alpha", "/a.json", default_port=1)
        ccc.register_in_manifest("beta", "/b.json", default_port=2)
        data = json.loads(
            (tmp_path / ".claude" / "mcp-daemons.json").read_text(encoding="utf-8")
        )
        assert "alpha" in data
        assert "beta" in data

    def test_creates_dotclaude_directory(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        dot_claude = tmp_path / ".claude"
        assert not dot_claude.exists()
        ccc.register_in_manifest("svc", "/c.json", default_port=9)
        assert dot_claude.is_dir()

    def test_custom_host_and_url_path(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        ccc.register_in_manifest(
            "svc", "/c.json", default_port=9, host="0.0.0.0", url_path="/events"
        )
        data = json.loads(
            (tmp_path / ".claude" / "mcp-daemons.json").read_text(encoding="utf-8")
        )
        assert data["svc"]["host"] == "0.0.0.0"
        assert data["svc"]["urlPath"] == "/events"

    def test_handles_corrupt_json_gracefully(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        dot_claude = tmp_path / ".claude"
        dot_claude.mkdir(parents=True)
        (dot_claude / "mcp-daemons.json").write_text("not json", encoding="utf-8")
        # Should not raise
        ccc.register_in_manifest("svc", "/c.json", default_port=9)
        data = json.loads(
            (dot_claude / "mcp-daemons.json").read_text(encoding="utf-8")
        )
        assert "svc" in data

    def test_default_port_is_8422(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        ccc.register_in_manifest("svc", "/c.json")
        data = json.loads(
            (tmp_path / ".claude" / "mcp-daemons.json").read_text(encoding="utf-8")
        )
        assert data["svc"]["defaultPort"] == 8422


# ---------------------------------------------------------------------------
# deregister_from_manifest
# ---------------------------------------------------------------------------


class TestDeregisterFromManifest:
    def test_removes_entry(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        ccc.register_in_manifest("svc", "/c.json", default_port=9)
        ccc.deregister_from_manifest("svc")
        data = json.loads(
            (tmp_path / ".claude" / "mcp-daemons.json").read_text(encoding="utf-8")
        )
        assert "svc" not in data

    def test_idempotent_when_entry_missing(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        ccc.register_in_manifest("other", "/o.json", default_port=1)
        # Should not raise
        ccc.deregister_from_manifest("svc")
        data = json.loads(
            (tmp_path / ".claude" / "mcp-daemons.json").read_text(encoding="utf-8")
        )
        assert "other" in data

    def test_idempotent_when_no_manifest(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        # Should not raise even if file doesn't exist
        ccc.deregister_from_manifest("svc")

    def test_preserves_other_entries(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        ccc.register_in_manifest("alpha", "/a.json", default_port=1)
        ccc.register_in_manifest("beta", "/b.json", default_port=2)
        ccc.deregister_from_manifest("alpha")
        data = json.loads(
            (tmp_path / ".claude" / "mcp-daemons.json").read_text(encoding="utf-8")
        )
        assert "alpha" not in data
        assert "beta" in data

    def test_file_preserved_when_empty(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        ccc.register_in_manifest("svc", "/c.json", default_port=9)
        ccc.deregister_from_manifest("svc")
        manifest_path = tmp_path / ".claude" / "mcp-daemons.json"
        # File still exists with empty dict
        assert manifest_path.exists()
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert data == {}
