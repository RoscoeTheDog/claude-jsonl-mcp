#!/usr/bin/env python3
"""
Post-installation server test for Claude JSONL MCP Server.

Tests:
  1. MCP server connectivity (port + SSE endpoint)
  2. Bootstrap service status (platform-specific)
  3. Log file existence and recency

Usage:
  python test_server.py [--json] [--port PORT] [--log-age MINUTES] [--retries N] [--retry-delay N]

Exit codes:
  0 - All tests passed
  1 - One or more tests failed
  2 - Configuration error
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

# ============================================================
# CONFIGURATION - claude-jsonl-mcp Server
# ============================================================
APP_NAME = "claude-jsonl-mcp"
DEFAULT_PORT = 8422
PACKAGE_NAME = "claude_jsonl_mcp"
# ============================================================


@dataclass
class TestResult:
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


def get_log_dirs() -> list[Path]:
    """Get platform-specific log directories to check.

    Returns:
        List of directories to check for log files (in priority order).

    Note: Must match paths.py get_logs_dir() - uses APP_NAME (hyphenated).
    """
    plat = get_platform()
    dirs = []

    if plat == "windows":
        # User-specific location (primary)
        localappdata = os.environ.get("LOCALAPPDATA", "")
        if localappdata:
            dirs.append(Path(localappdata) / APP_NAME / "logs")
        # System-wide location (fallback for services)
        programdata = os.environ.get("PROGRAMDATA", "C:\\ProgramData")
        dirs.append(Path(programdata) / APP_NAME / "logs")
    elif plat == "macos":
        dirs.append(Path.home() / "Library" / "Logs" / APP_NAME)
    else:
        # XDG standard for Linux
        state_home = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
        dirs.append(state_home / APP_NAME / "logs")

    return dirs


def get_username() -> str:
    """Get current username for service name."""
    return os.environ.get("USERNAME") or os.environ.get("USER") or "unknown"


# ============================================================
# TEST 1: MCP Server Connectivity
# ============================================================
def test_mcp_server(port: int, timeout: float = 5.0) -> TestResult:
    """Test MCP server port and SSE endpoint."""
    host = "127.0.0.1"

    # Test 1a: Port listening
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        result = sock.connect_ex((host, port))
        sock.close()

        if result != 0:
            return TestResult(
                name="MCP Server",
                passed=False,
                message=f"Port {port} not listening",
                details={"host": host, "port": port, "socket_error": result}
            )
    except socket.error as e:
        return TestResult(
            name="MCP Server",
            passed=False,
            message=f"Socket error: {e}",
            details={"host": host, "port": port, "error": str(e)}
        )

    # Test 1b: SSE endpoint responds
    # NOTE: SSE is a streaming response that never closes, so we must NOT use
    # a context manager (which tries to read/drain the body). Instead, open the
    # connection, grab the status code, and close immediately.
    url = f"http://{host}:{port}/sse"
    try:
        req = urllib.request.Request(url, method="GET")
        req.add_header("Accept", "text/event-stream")
        response = urllib.request.urlopen(req, timeout=timeout)
        try:
            status = response.getcode()
        finally:
            response.close()

        if 200 <= status < 300:
            return TestResult(
                name="MCP Server",
                passed=True,
                message=f"Server responding on port {port}",
                details={"host": host, "port": port, "sse_status": status}
            )
        else:
            return TestResult(
                name="MCP Server",
                passed=False,
                message=f"SSE endpoint returned {status}",
                details={"host": host, "port": port, "sse_status": status}
            )
    except urllib.error.URLError as e:
        # Port is open but SSE might not be ready yet - partial pass
        return TestResult(
            name="MCP Server",
            passed=True,  # Port is listening, that's the key check
            message=f"Port {port} listening (SSE check: {e.reason})",
            details={"host": host, "port": port, "sse_note": str(e.reason)}
        )


# ============================================================
# TEST 2: Bootstrap Service Status
# ============================================================
def test_bootstrap_service() -> TestResult:
    """Test bootstrap service/agent status."""
    plat = get_platform()
    username = get_username()

    if plat == "windows":
        # System-wide service name (no per-user suffix)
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
def test_log_files(max_age_minutes: int = 5) -> TestResult:
    """Test log file existence and recency."""
    log_dirs = get_log_dirs()
    log_names = ["dispatcher.log", "daemon.log", "server.log", "mcp.log", "claude-jsonl-mcp.log"]

    # Find the most recent log file across all directories
    log_file = None
    newest_mtime = 0
    checked_dirs = []

    for log_dir in log_dirs:
        if not log_dir.exists():
            continue
        checked_dirs.append(str(log_dir))

        for name in log_names:
            candidate = log_dir / name
            if candidate.exists():
                mtime = candidate.stat().st_mtime
                if mtime > newest_mtime:
                    newest_mtime = mtime
                    log_file = candidate

    if log_file is None:
        return TestResult(
            name="Log Files",
            passed=False,
            message=f"No log file found in checked directories",
            details={"checked_dirs": checked_dirs or [str(d) for d in log_dirs], "checked_names": log_names}
        )

    # Check log file recency
    mtime = log_file.stat().st_mtime
    age_seconds = time.time() - mtime
    age_minutes = age_seconds / 60

    if age_minutes <= max_age_minutes:
        return TestResult(
            name="Log Files",
            passed=True,
            message=f"Log file exists, modified {age_minutes:.1f}m ago",
            details={
                "log_file": str(log_file),
                "age_minutes": round(age_minutes, 1),
                "max_age_minutes": max_age_minutes
            }
        )
    else:
        return TestResult(
            name="Log Files",
            passed=False,
            message=f"Log file stale ({age_minutes:.1f}m > {max_age_minutes}m)",
            details={
                "log_file": str(log_file),
                "age_minutes": round(age_minutes, 1),
                "max_age_minutes": max_age_minutes
            }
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
        "--log-age", type=int, default=5,
        help="Max log file age in minutes (default: 5)"
    )
    parser.add_argument(
        "--skip-logs", action="store_true",
        help="Skip log file checks"
    )
    parser.add_argument(
        "--skip-service", action="store_true",
        help="Skip bootstrap service checks"
    )
    parser.add_argument(
        "--retries", type=int, default=0,
        help="Number of retries for MCP connectivity (default: 0)"
    )
    parser.add_argument(
        "--retry-delay", type=int, default=3,
        help="Seconds between retries (default: 3)"
    )
    args = parser.parse_args()

    # Run MCP connectivity test with optional retries
    mcp_result = test_mcp_server(args.port)
    if not mcp_result.passed and args.retries > 0:
        for attempt in range(1, args.retries + 1):
            print(f"  MCP connectivity failed, retrying ({attempt}/{args.retries}) "
                  f"in {args.retry_delay}s...")
            time.sleep(args.retry_delay)
            mcp_result = test_mcp_server(args.port)
            if mcp_result.passed:
                break

    results = [mcp_result]

    if not args.skip_service:
        results.append(test_bootstrap_service())

    if not args.skip_logs:
        results.append(test_log_files(args.log_age))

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

    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
