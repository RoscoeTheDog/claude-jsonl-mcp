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



    def test_creates_dotclaude_directory(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        dot_claude = tmp_path / ".claude"
        assert not dot_claude.exists()
        ccc.register_in_manifest("svc", "/c.json", default_port=9)
        assert dot_claude.is_dir()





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


    def test_idempotent_when_no_manifest(self, tmp_path, monkeypatch):
        _patch_home(monkeypatch, tmp_path)
        # Should not raise even if file doesn't exist
        ccc.deregister_from_manifest("svc")


