# [TEMPLATE:FILE id=01M4Q5S4WR7ZDGKQGKVG6DEEF3]
"""Test isolation from the live service: no test reads or writes the real config.

A daemon-service adopter often runs its service editable from the same tree its tests run
in. Every path getter (``infrastructure/paths.py``, ``config/config_init.py``) resolves the
config, data and log directories from the environment at call time -- LOCALAPPDATA,
APPDATA, PROGRAMDATA and USERPROFILE on Windows, HOME on macOS, the XDG variables on Linux.
So a test that reaches a real getter (a ``config init --force`` whose mock patched the
wrong name, say) writes the live service's config. One adopter's suite overwrote its live
config about forty times in one evening that way, and the API key and wallets in it were
lost.

This file lands at the PROJECT ROOT (``conftest.py`` beside ``pyproject.toml``), where
pytest loads it for every test under the root without any wiring, and where it does not
collide with the project's own ``tests/conftest.py``. Three parts:

1. ``pytest_configure`` points every root at a session scratch directory before collection,
   so a module that resolves a path at import time is redirected too.
2. ``_isolate_live_roots`` (autouse) points every root at the test's own ``tmp_path`` and
   drops any cached settings singleton, so a test cannot see the session's or the live
   service's settings.
3. ``pytest_sessionfinish`` compares the live config files, snapshotted when this file was
   imported, and fails the run naming every file a test changed.

A test that genuinely needs a real root sets it back itself from ``LIVE_ENV``
(``monkeypatch.setenv("HOME", LIVE_ENV["HOME"])``); git, for one, reads its global config
from HOME.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

# Every variable a path getter reads a root from.
ROOT_VARS = (
    "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "USERPROFILE", "HOME",
    "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME",
)

# Module attributes holding a cached Settings instance (config/settings.py,
# config/common/settings.py).
SETTINGS_CACHES = ("_settings", "_settings_cache")

# The real values, captured before anything is redirected (None = unset).
LIVE_ENV = {name: os.environ.get(name) for name in ROOT_VARS}

_ROOT = Path(__file__).resolve().parent
_session_scratch = None


def _app_name():
    """APP_NAME from the project's values module, loaded BY PATH; None when it is not found."""
    hits = sorted(set(_ROOT.glob("src/*/template_values.py")) | set(_ROOT.glob("*/src/template_values.py")))
    if len(hits) != 1:
        return None
    try:
        spec = importlib.util.spec_from_file_location("_conftest_template_values", hits[0])
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.APP_NAME
    except Exception:
        return None


def live_config_dirs(app_name, env=None):
    """Every place a path getter could resolve the live config to, from the REAL env."""
    env = LIVE_ENV if env is None else env
    home = Path(env.get("USERPROFILE") or env.get("HOME") or Path.home())
    xdg_config = Path(env.get("XDG_CONFIG_HOME") or home / ".config")
    dirs = []
    for var in ("LOCALAPPDATA", "PROGRAMDATA"):
        if env.get(var):
            dirs.append(Path(env[var]) / app_name / "config")
    dirs.append(home / "AppData" / "Local" / app_name / "config")
    dirs.append(xdg_config / app_name)
    dirs.append(xdg_config / app_name.lower())
    dirs.append(home / "Library" / "Preferences" / app_name)
    dirs.append(home / "Library" / "Application Support" / app_name / "config.json")
    return dirs


def snapshot(paths):
    """{file: (mtime_ns, sha256)} for every file at or under `paths`."""
    out = {}
    for base in paths:
        files = [base] if base.is_file() else (sorted(base.rglob("*")) if base.is_dir() else [])
        for f in files:
            try:
                if f.is_file():
                    out[str(f)] = (f.stat().st_mtime_ns, hashlib.sha256(f.read_bytes()).hexdigest())
            except OSError:
                continue
    return out


def changed_files(before, after):
    """Files added, removed or rewritten between two snapshots, sorted."""
    return sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))


_APP_NAME = _app_name()
_LIVE_DIRS = live_config_dirs(_APP_NAME) if _APP_NAME else []
_LIVE_BEFORE = snapshot(_LIVE_DIRS)


def _redirect(environ_set, base):
    """Point every root at a directory under `base` through `environ_set(name, value)`."""
    for name in ROOT_VARS:
        target = base / name.lower()
        target.mkdir(parents=True, exist_ok=True)
        environ_set(name, str(target))


def pytest_configure(config):
    global _session_scratch
    _session_scratch = Path(tempfile.mkdtemp(prefix="live-roots-"))
    _redirect(os.environ.__setitem__, _session_scratch)


def pytest_unconfigure(config):
    for name, value in LIVE_ENV.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    if _session_scratch is not None:
        shutil.rmtree(_session_scratch, ignore_errors=True)


@pytest.fixture(autouse=True)
def _isolate_live_roots(tmp_path, monkeypatch):
    """Every root under this test's tmp_path; every cached settings singleton dropped."""
    _redirect(monkeypatch.setenv, tmp_path / "_roots")
    for module in list(sys.modules.values()):
        namespace = getattr(module, "__dict__", None) or {}
        for attr in SETTINGS_CACHES:
            cached = namespace.get(attr)
            if cached is not None and type(cached).__name__ == "Settings":
                monkeypatch.setattr(module, attr, None)
    yield tmp_path / "_roots"


def pytest_sessionfinish(session, exitstatus):
    if not _LIVE_DIRS:
        return
    changed = changed_files(_LIVE_BEFORE, snapshot(_LIVE_DIRS))
    if not changed:
        return
    lines = ["[ERROR] the test run changed the LIVE config of %s:" % _APP_NAME]
    lines += ["  %s" % p for p in changed]
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    for line in lines:
        if reporter is not None:
            reporter.write_line(line, red=True)
        else:
            sys.stderr.write(line + "\n")
    session.exitstatus = pytest.ExitCode.TESTS_FAILED
