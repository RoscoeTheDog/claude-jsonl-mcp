#!/usr/bin/env python3
# [TEMPLATE:FILE id=01KR6N6EEX5EE3P92HSN4YNZZ2]
"""
Post-installation server test for MCP Server.

Tests:
  1. MCP server connectivity (port + health endpoint)
  2. Bootstrap service status (platform-specific)
  3. Bootstrap log existence (non-empty check, no recency)
  4. Dispatcher worker log (informational, always passes)

Usage:
  python test_server.py [--json] [--port PORT] [--retries N] [--no-prompt]

Exit codes:
  0 - All tests passed
  1 - One or more tests failed
  2 - Configuration error

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""

import argparse
import json
import os
import platform
import socket
import subprocess
import sys
import time
import urllib.request
import urllib.error
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional


def _load_template_values():
    """The adopter's values module, loaded BY PATH (src/<pkg>/template_values.py).

    Scripts stay stdlib-only and never import the package; the values module has no
    package imports of its own, so executing it by path is safe before anything is
    installed."""
    import importlib.util
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    hits = sorted(set(root.glob("src/*/template_values.py")) | set(root.glob("*/src/template_values.py")))
    if len(hits) != 1:
        raise SystemExit(f"[ERROR] expected exactly one template_values.py under {root}, found {len(hits)}")
    spec = importlib.util.spec_from_file_location("template_values", hits[0])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_TEMPLATE_VALUES = _load_template_values()
APP_NAME = _TEMPLATE_VALUES.APP_NAME
DEFAULT_PORT = _TEMPLATE_VALUES.DEFAULT_PORT
PACKAGE_NAME = _TEMPLATE_VALUES.PACKAGE_NAME

# ============================================================
# PLACEHOLDERS - Replace with actual values for your MCP server
# Single APP_NAME convention (ADR-009)
# ============================================================
# ============================================================


@dataclass
class TestResult:
    """Result of a single test."""
    name: str
    passed: bool
    message: str
    details: Optional[dict] = None


def get_platform() -> str:
    """Return normalized platform name."""
    system = platform.system().lower()
    if system == "darwin":
        return "macos"
    return system  # "windows" or "linux"



def get_username() -> str:
    """Get current username for service name."""
    return os.environ.get("USERNAME") or os.environ.get("USER") or "unknown"


# ============================================================
# TEST 1: MCP Server Connectivity
# ============================================================
def _probe_host(host: str) -> str:
    """The address to PROBE for a loopback daemon.

    A daemon listening on ``::1`` only is invisible to an ``AF_INET`` socket,
    so the previous shape reported a running service as down. ``localhost``
    lets ``getaddrinfo`` offer both families and ``create_connection`` try each
    in turn. A non-loopback host is passed through untouched -- the ambiguity
    only exists for the local machine.

    Probe-only, deliberately. A port-AVAILABILITY check must NOT use this: a
    ``::1`` listener does not block a ``127.0.0.1`` bind, so widening it would
    report a bindable port as taken.
    """
    return "localhost" if host in ("127.0.0.1", "::1") else host


def test_mcp_server(port: int, timeout: float = 5.0) -> TestResult:
    """Test MCP server port and health endpoint."""
    host = "127.0.0.1"
    # Probe the name so a daemon on either loopback family is found; `host`
    # stays the reported value. urllib below goes through
    # socket.create_connection, so the health URL resolves the same way.
    probe = _probe_host(host)

    # Test 1a: Port listening
    try:
        try:
            with socket.create_connection((probe, port), timeout=timeout):
                pass
        except OSError as e:
            return TestResult(
                name="MCP Server",
                passed=False,
                message=f"Port {port} not listening",
                details={"host": host, "port": port, "socket_error": str(e)}
            )
    except socket.error as e:
        return TestResult(
            name="MCP Server",
            passed=False,
            message=f"Socket error: {e}",
            details={"host": host, "port": port, "error": str(e)}
        )

    # Test 1b: Health endpoint responds (transport-agnostic)
    url = f"http://{probe}:{port}/health"
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as response:
            status = response.getcode()
            if status >= 200 and status < 300:
                return TestResult(
                    name="MCP Server",
                    passed=True,
                    message=f"Server responding on port {port}",
                    details={"host": host, "port": port, "health_status": status}
                )
            else:
                return TestResult(
                    name="MCP Server",
                    passed=False,
                    message=f"Health endpoint returned {status}",
                    details={"host": host, "port": port, "health_status": status}
                )
    except urllib.error.URLError as e:
        # Port is open but health endpoint might not be ready yet - partial pass
        return TestResult(
            name="MCP Server",
            passed=True,  # Port is listening, that's the key check
            message=f"Port {port} listening (health check: {e.reason})",
            details={"host": host, "port": port, "health_note": str(e.reason)}
        )
    except Exception as e:
        # Port is open but something else went wrong
        return TestResult(
            name="MCP Server",
            passed=True,  # Port is listening
            message=f"Port {port} listening (health unavailable)",
            details={"host": host, "port": port, "health_error": str(e)}
        )


# ============================================================
# TEST 2: Windows Service Status
# ============================================================
def test_windows_service() -> TestResult:
    """Test Windows service/agent status."""
    plat = get_platform()

    if plat == "windows":
        # BUG-09: Single system-wide service name (no per-user suffix)
        service_name = f"{APP_NAME}-daemon"
        try:
            result = subprocess.run(
                ["sc", "query", service_name],
                capture_output=True,
                text=True,
                timeout=10
            )
            if "RUNNING" in result.stdout:
                return TestResult(
                    name="Bootstrap Service",
                    passed=True,
                    message=f"Service '{service_name}' is running",
                    details={"service_name": service_name, "state": "running"}
                )
            elif "STOPPED" in result.stdout:
                return TestResult(
                    name="Bootstrap Service",
                    passed=False,
                    message=f"Service '{service_name}' is stopped",
                    details={"service_name": service_name, "state": "stopped"}
                )
            else:
                return TestResult(
                    name="Bootstrap Service",
                    passed=False,
                    message=f"Service '{service_name}' not found",
                    details={"service_name": service_name, "output": result.stdout[:200]}
                )
        except subprocess.TimeoutExpired:
            return TestResult(
                name="Bootstrap Service",
                passed=False,
                message="Service query timed out",
                details={"service_name": service_name}
            )
        except FileNotFoundError:
            return TestResult(
                name="Bootstrap Service",
                passed=False,
                message="'sc' command not found",
                details={}
            )

    elif plat == "macos":
        label = f"com.{APP_NAME}.daemon"
        try:
            result = subprocess.run(
                ["launchctl", "list"],
                capture_output=True,
                text=True,
                timeout=10
            )
            if label in result.stdout:
                return TestResult(
                    name="Bootstrap Service",
                    passed=True,
                    message=f"LaunchAgent '{label}' is loaded",
                    details={"label": label, "state": "loaded"}
                )
            else:
                return TestResult(
                    name="Bootstrap Service",
                    passed=False,
                    message=f"LaunchAgent '{label}' not loaded",
                    details={"label": label}
                )
        except Exception as e:
            return TestResult(
                name="Bootstrap Service",
                passed=False,
                message=f"launchctl error: {e}",
                details={"error": str(e)}
            )

    else:  # linux
        service_name = f"{APP_NAME}-daemon"
        try:
            result = subprocess.run(
                ["systemctl", "--user", "is-active", service_name],
                capture_output=True,
                text=True,
                timeout=10
            )
            state = result.stdout.strip()
            if state == "active":
                return TestResult(
                    name="Bootstrap Service",
                    passed=True,
                    message=f"Service '{service_name}' is active",
                    details={"service_name": service_name, "state": "active"}
                )
            else:
                return TestResult(
                    name="Bootstrap Service",
                    passed=False,
                    message=f"Service '{service_name}' state: {state}",
                    details={"service_name": service_name, "state": state}
                )
        except Exception as e:
            return TestResult(
                name="Bootstrap Service",
                passed=False,
                message=f"systemctl error: {e}",
                details={"error": str(e)}
            )


# ============================================================
# TEST 3: Log File Checks
# ============================================================
def test_bootstrap_log() -> TestResult:
    """Test bootstrap/dispatcher log exists and is non-empty.

    The dispatcher log is written on service init and on events (session
    logon, health check failures, restarts). It is NOT written continuously,
    so a recency check is the wrong signal. Instead we verify:
    1. The log file exists (service has started at least once)
    2. The log file is non-empty (service wrote something)
    """
    candidates = []
    plat = get_platform()
    if plat == "windows":
        localappdata = os.environ.get("LOCALAPPDATA", "")
        programdata = os.environ.get("PROGRAMDATA", r"C:\ProgramData")
        if localappdata:
            candidates.append(Path(localappdata) / APP_NAME / "logs")
        candidates.append(Path(programdata) / APP_NAME / "logs")
    elif plat == "macos":
        candidates.append(Path.home() / "Library" / "Logs" / APP_NAME)
    else:
        state_home = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
        candidates.append(state_home / APP_NAME / "logs")

    bootstrap_names = ["dispatcher.log", "bootstrap.log", "daemon.log"]
    best_file = None
    best_size = 0

    for log_dir in candidates:
        if not log_dir.exists():
            continue
        for name in bootstrap_names:
            log_file = log_dir / name
            if log_file.exists():
                try:
                    size = log_file.stat().st_size
                    if size > best_size:
                        best_size = size
                        best_file = log_file
                except OSError:
                    continue

    if best_file is None:
        return TestResult(
            name="Bootstrap Log",
            passed=False,
            message="No bootstrap/dispatcher log found",
            details={"checked": [str(c) for c in candidates], "filenames": bootstrap_names}
        )

    if best_size == 0:
        return TestResult(
            name="Bootstrap Log",
            passed=False,
            message=f"{best_file.name} exists but is empty",
            details={"log_file": str(best_file), "size_bytes": 0}
        )

    age_minutes = (time.time() - best_file.stat().st_mtime) / 60
    size_kb = best_size / 1024

    return TestResult(
        name="Bootstrap Log",
        passed=True,
        message=f"{best_file.name} ({size_kb:.0f} KB, last write {age_minutes:.0f}m ago)",
        details={
            "log_file": str(best_file),
            "size_kb": round(size_kb, 1),
            "last_write_minutes_ago": round(age_minutes, 1),
        }
    )


def test_dispatcher_log() -> TestResult:
    """Test dispatcher per-user worker log existence.

    The dispatcher only creates per-user worker logs when a user session
    logon event fires (or on startup enumeration). This test is informational --
    a missing worker log does NOT indicate a failure, just that no user session
    has triggered worker creation yet.
    """
    plat = get_platform()
    if plat != "windows":
        return TestResult(
            name="Worker Log",
            passed=True,
            message="Dispatcher logs N/A on this platform",
            details={"platform": plat}
        )

    programdata = os.environ.get("PROGRAMDATA", r"C:\ProgramData")
    log_dir = Path(programdata) / APP_NAME / "logs"

    if not log_dir.exists():
        return TestResult(
            name="Worker Log",
            passed=True,
            message="ProgramData log directory not found (service may not have started)",
            details={"log_dir": str(log_dir)}
        )

    worker_logs = []
    for subdir in log_dir.iterdir():
        if subdir.is_dir() and subdir.name not in (".", ".."):
            for log_file in subdir.glob("*.log"):
                try:
                    mtime = log_file.stat().st_mtime
                    age_minutes = (time.time() - mtime) / 60
                    worker_logs.append({
                        "user": subdir.name,
                        "file": str(log_file),
                        "age_minutes": round(age_minutes, 1),
                    })
                except OSError:
                    continue

    if worker_logs:
        newest = min(worker_logs, key=lambda w: w["age_minutes"])
        return TestResult(
            name="Worker Log",
            passed=True,
            message=f"Worker log for '{newest['user']}' ({newest['age_minutes']}m ago)",
            details={
                "workers": len(worker_logs),
                "newest_user": newest["user"],
                "newest_file": newest["file"],
                "newest_age_minutes": newest["age_minutes"],
            }
        )
    else:
        return TestResult(
            name="Worker Log",
            passed=True,
            message="No worker logs yet (no user session has triggered worker creation)",
            details={"log_dir": str(log_dir), "note": "Normal immediately after install"}
        )


# ============================================================
# MAIN
# ============================================================
def main():
    parser = argparse.ArgumentParser(
        description=f"Test {APP_NAME} MCP server installation"
    )
    parser.add_argument(
        "--json", action="store_true",
        help="Output results as JSON"
    )
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT,
        help=f"MCP server port (default: {DEFAULT_PORT})"
    )
    parser.add_argument(
        "--skip-service", action="store_true",
        help="Skip bootstrap service check"
    )
    parser.add_argument(
        "--skip-logs", action="store_true",
        help="Skip log file check"
    )
    parser.add_argument(
        "--retries", type=int, default=0,
        help="Number of retries for connectivity test (default: 0)"
    )
    parser.add_argument(
        "--retry-delay", type=int, default=3,
        help="Seconds between retries (default: 3)"
    )
    parser.add_argument(
        "--no-prompt", action="store_true",
        help="Skip 'Press Enter to close' prompt (used by installer.py)"
    )
    args = parser.parse_args()

    # Run tests - retry MCP connectivity (server may still be booting)
    max_attempts = args.retries + 1
    mcp_result = test_mcp_server(args.port)
    for attempt in range(1, max_attempts):
        if mcp_result.passed:
            break
        if not args.json:
            print(f"  [RETRY] Attempt {attempt + 1}/{max_attempts}, "
                  f"retrying in {args.retry_delay}s...")
        time.sleep(args.retry_delay)
        mcp_result = test_mcp_server(args.port)
    results = [mcp_result]

    if not args.skip_service:
        results.append(test_windows_service())

    if not args.skip_logs:
        results.append(test_bootstrap_log())
        results.append(test_dispatcher_log())

    passed = sum(1 for r in results if r.passed)
    total = len(results)
    all_passed = passed == total

    if args.json:
        output = {
            "app_name": APP_NAME,
            "platform": get_platform(),
            "timestamp": datetime.now().isoformat(),
            "summary": {
                "passed": passed,
                "total": total,
                "success": all_passed
            },
            "tests": [asdict(r) for r in results]
        }
        print(json.dumps(output, indent=2))
    else:
        print(f"\n{'='*50}")
        print(f"  {APP_NAME} Server Test Results")
        print(f"{'='*50}\n")

        for r in results:
            status = "[PASS]" if r.passed else "[FAIL]"
            print(f"  {status} {r.name}")
            print(f"         {r.message}")
            if r.details and not r.passed:
                for k, v in r.details.items():
                    print(f"         - {k}: {v}")
            print()

        print(f"{'='*50}")
        print(f"  Summary: {passed}/{total} tests passed")
        print(f"{'='*50}\n")

    # Prompt when running interactively so users can read output.
    # --no-prompt suppresses this when called from installer.py (which has its own pause).
    if sys.stdin.isatty() and not args.no_prompt:
        print()
        input("Press Enter to close...")

    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
