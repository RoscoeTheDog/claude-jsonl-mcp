# [TEMPLATE:FILE id=01KR6N6EX7DH34K5WJ7Q7MCHMT]
"""Service control tools and Server Tools submenu.

Provides start/stop/restart service commands, the status bar, the edit
config command, and the Server Tools submenu with its own event loop.

IMPORTANT: This file uses ONLY Python stdlib. No third-party imports.
"""
from __future__ import annotations

import os
import subprocess
import time

from installer._core import (
    APP_NAME,
    DEFAULT_PORT,
    SERVICE_NAME,
    Colors,
    _find_config_file,
    _print_header,
    _read_port_from_config,
    _resolve_venv_python,
    _run_bootstrap,
    _stop_server_processes,
    get_paths,
    is_macos,
    is_windows,
    print_error,
    print_info,
    print_ok,
    print_warn,
)
from installer._log_viewer import run_view_logs


# ============================================================
# Service Status Bar
# ============================================================


def _get_service_status() -> dict:
    """Query the service status for the status bar.

    Returns a dict with keys: state, pid, port.
    Designed to be fast (<200ms) and never raise.
    """
    status = {"state": "UNKNOWN", "pid": None, "port": None}

    # Get configured port
    try:
        paths = get_paths()
        status["port"] = _read_port_from_config(paths.config_dir)
    except Exception:
        status["port"] = DEFAULT_PORT

    # Query service state (platform-specific)
    if is_windows():
        try:
            result = subprocess.run(
                ["sc", "queryex", SERVICE_NAME],
                capture_output=True, text=True, timeout=5,
            )
            output = result.stdout + result.stderr
            if "does not exist" in output.lower():
                status["state"] = "NOT INSTALLED"
            elif "RUNNING" in output:
                status["state"] = "RUNNING"
                for line in output.splitlines():
                    if "PID" in line:
                        parts = line.split(":")
                        if len(parts) >= 2:
                            try:
                                pid = int(parts[1].strip())
                                if pid > 0:
                                    status["pid"] = pid
                            except ValueError:
                                pass
                        break
            elif "STOPPED" in output:
                status["state"] = "STOPPED"
            elif "STOP_PENDING" in output:
                status["state"] = "STOPPING"
            elif "START_PENDING" in output:
                status["state"] = "STARTING"
        except Exception:
            pass
    elif is_macos():
        try:
            result = subprocess.run(
                ["launchctl", "list", f"com.{APP_NAME}.daemon"],
                capture_output=True, text=True, timeout=5,
            )
            if result.returncode == 0:
                status["state"] = "RUNNING"
                parts = result.stdout.strip().split()
                if parts and parts[0] != "-":
                    try:
                        status["pid"] = int(parts[0])
                    except ValueError:
                        pass
            else:
                status["state"] = "NOT INSTALLED"
        except Exception:
            pass
    else:
        try:
            result = subprocess.run(
                ["systemctl", "--user", "is-active", f"{APP_NAME}-daemon"],
                capture_output=True, text=True, timeout=5,
            )
            state_str = result.stdout.strip()
            if state_str == "active":
                status["state"] = "RUNNING"
            elif state_str == "inactive":
                status["state"] = "STOPPED"
            else:
                status["state"] = state_str.upper() if state_str else "NOT INSTALLED"
        except Exception:
            pass

    return status


def _render_status_bar() -> None:
    """Print the service status bar. Used at the top of menu pages (not confirmations)."""
    status = _get_service_status()
    state = status["state"]
    pid = status["pid"]
    port = status["port"]

    if state == "RUNNING":
        color = Colors.GREEN
        detail_parts = []
        if pid:
            detail_parts.append(f"PID {pid}")
        if port:
            detail_parts.append(f"port {port}")
        detail = f" ({', '.join(detail_parts)})" if detail_parts else ""
    elif state == "STOPPED":
        color = Colors.YELLOW
        detail = ""
    elif state == "NOT INSTALLED":
        color = Colors.RED
        detail = ""
    else:
        color = Colors.DIM
        detail = ""

    print(f"  Service: {color}{state}{detail}{Colors.RESET}")


# ============================================================
# Service Control (canonical implementations)
# ============================================================


def run_start_service() -> int:
    """Start the daemon service. Canonical start implementation.

    The bootstrap CLI may return non-zero even when the service starts
    successfully (Windows SCM starts asynchronously). If the CLI reports
    failure, we do a quick health check before declaring actual failure.
    """
    import socket

    venv_python = _resolve_venv_python()
    if venv_python is None:
        print_error(f"{APP_NAME} is not installed. Run Install first.")
        return 1

    print_info("Starting service...")
    ok, output = _run_bootstrap(venv_python, "start", timeout=60)
    if ok:
        print_ok("Service started")
        return 0

    # CLI reported failure — but the service may have started anyway.
    # Wait briefly and check if it's actually listening.
    time.sleep(3)
    try:
        paths = get_paths()
        port = _read_port_from_config(paths.config_dir)
    except Exception:
        port = DEFAULT_PORT

    try:
        # `localhost`, not the literal: a daemon on the IPv6 loopback is
        # invisible to an AF_INET socket and would read as "failed to start".
        with socket.create_connection(("localhost", port), timeout=2):
            pass
        # Service is actually running despite CLI error
        print_ok("Service started")
        return 0
    except (ConnectionRefusedError, TimeoutError, OSError):
        print_warn(f"Service start failed: {output[:200]}")
        return 1


def run_stop_service() -> int:
    """Stop the daemon service. Canonical stop implementation.

    Used by: step_install_service, run_uninstall, run_restart_service,
    server tools menu. Single source of truth for stopping.
    """
    print_info("Stopping service...")
    _stop_server_processes()

    venv_python = _resolve_venv_python()
    if venv_python is not None:
        _run_bootstrap(venv_python, "stop")

    print_ok("Service stopped")
    return 0


def run_restart_service() -> int:
    """Restart the daemon service (stop + start).

    Reuses the same stop/start primitives as step_install_service.
    """
    _print_header(f"{APP_NAME} Service Restart")

    venv_python = _resolve_venv_python()
    if venv_python is None:
        print_error(f"{APP_NAME} is not installed. Run Install first.")
        return 1

    exit_code = run_stop_service()
    if exit_code != 0:
        return exit_code

    time.sleep(1)

    exit_code = run_start_service()
    if exit_code != 0:
        return exit_code

    print()
    print_ok("Service restarted successfully")
    return 0


def run_edit_config() -> int:
    """Open the config file in the system default text editor."""
    paths = get_paths()
    config_dir = paths.config_dir

    config_file = _find_config_file(config_dir)

    if config_file is None:
        print_error(f"No config file found in {config_dir}")
        print_info("Run Install first, or create one manually at:")
        print_info(f"  {config_dir / 'config.json'}")
        return 1

    print_info(f"Config: {config_file}")

    try:
        if is_windows():
            os.startfile(str(config_file))
        elif is_macos():
            subprocess.Popen(["open", "-t", str(config_file)])
        else:
            editor = os.environ.get("EDITOR", "nano")
            subprocess.run([editor, str(config_file)])
            return 0  # Terminal editors block, no extra message needed

        print_ok("Config file opened in editor")
        print_info("Edit, save, and close the editor when done.")
        return 0
    except Exception as e:
        print_error(f"Could not open editor: {e}")
        print_info(f"Open manually: {config_file}")
        return 1


# ============================================================
# Server Tools Submenu
# ============================================================


def _run_server_tools() -> None:
    """Server tools submenu with its own event loop.

    Executes actions inline and returns to this submenu after each,
    rather than bouncing back to the root menu.
    """
    while True:
        print()
        print("  " + "-" * 44)
        print("  Server Tools")
        print("  " + "-" * 44)
        _render_status_bar()
        print("  " + "-" * 44)
        print()
        print(f"    {Colors.BOLD}1{Colors.RESET}) Start Service")
        print(f"    {Colors.BOLD}2{Colors.RESET}) Stop Service")
        print(f"    {Colors.BOLD}3{Colors.RESET}) Restart Service    (stop + start)")
        print(f"    {Colors.BOLD}4{Colors.RESET}) Test Server        (verify connectivity)")
        print(f"    {Colors.BOLD}5{Colors.RESET}) Edit Server Config (open in text editor)")
        print(f"    {Colors.BOLD}6{Colors.RESET}) View Logs          (tail recent output)")
        print(f"    {Colors.BOLD}7{Colors.RESET}) Back")
        print()

        choice = input("  Enter choice (1-7): ").strip()

        if choice == "7":
            return

        # View Logs has its own internal loop, no pause needed after
        if choice == "6":
            run_view_logs()
            continue

        if choice == "1":
            run_start_service()
        elif choice == "2":
            run_stop_service()
        elif choice == "3":
            run_restart_service()
        elif choice == "4":
            # Import here to avoid circular imports
            from installer._steps import run_test
            run_test(port=DEFAULT_PORT)
        elif choice == "5":
            run_edit_config()
        else:
            print(f"  {Colors.RED}Invalid choice. Please enter 1-7.{Colors.RESET}")
            continue

        # Pause so user can read output, then redraw server tools menu
        input("\n  Press Enter to return to server tools...")
