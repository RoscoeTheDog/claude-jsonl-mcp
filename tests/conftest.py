"""Project test fixtures (the root conftest.py is the daemon-service isolation snippet)."""

import pytest


@pytest.fixture(autouse=True)
def _reset_app_settings(monkeypatch):
    """Drop the domain AppSettings singleton between tests.

    The root conftest clears cached singletons whose type is named `Settings`; the
    domain cache in claude_jsonl_mcp.app_settings holds an `AppSettings`, so it is
    reset here instead.
    """
    import claude_jsonl_mcp.app_settings as app_settings

    monkeypatch.setattr(app_settings, "_app_settings", None)
    yield
