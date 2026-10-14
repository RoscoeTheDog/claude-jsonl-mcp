# [TEMPLATE:FILE id=01KR6N6ENT44CRGGHPVNVHMSNG]
"""
Service configuration templates for different platforms.

Provides template generation for Linux systemd unit files and macOS launchd
plist files. Windows Task Scheduler XML removed per template v1.43.0 --
Windows uses pywin32 Windows Service only.

Complementary to the static `systemd.service` / `launchd.plist` files in
this directory: those are for manual install (copy-edit-install); the
functions here are for installers that need to write customized unit
files at install-time (e.g. with a discovered Python path, dynamic
service name, or log path derived from paths.py).
"""

import sys
from pathlib import Path
from typing import Optional
from ..template_values import APP_NAME


def get_systemd_unit(
    service_name: str,
    description: str,
    python_exe: str,
    daemon_script: str,
    auto_restart: bool = True,
    restart_interval_seconds: int = 30,
    user_service: bool = True,
) -> str:
    """
    Generate Linux systemd unit file configuration.

    Args:
        service_name: Name of the service
        description: Service description
        python_exe: Path to Python executable
        daemon_script: Path to daemon runner script
        auto_restart: Enable auto-restart on failure
        restart_interval_seconds: Restart interval in seconds
        user_service: Whether this is a user service (vs system service)

    Returns:
        systemd unit file content
    """
    restart_policy = "always" if auto_restart else "no"
    wanted_by = "default.target" if user_service else "multi-user.target"

    return f'''[Unit]
Description={description}
Documentation=[REPO_URL]
After=network.target
Wants=network-online.target

[Service]
Type=simple
ExecStart={python_exe} {daemon_script}
Restart={restart_policy}
RestartSec={restart_interval_seconds}
StandardOutput=journal
StandardError=journal

[Install]
WantedBy={wanted_by}
'''


def get_launchd_plist(
    service_label: str,
    description: str,
    python_exe: str,
    daemon_script: str,
    log_path: Optional[str] = None,
    auto_start: bool = True,
    auto_restart: bool = True,
    throttle_interval_seconds: int = 30,
) -> str:
    """
    Generate macOS launchd plist configuration.

    Args:
        service_label: Service label (e.g., "com.APP_NAME.daemon")
        description: Service description
        python_exe: Path to Python executable
        daemon_script: Path to daemon runner script
        log_path: Optional log file path
        auto_start: Enable auto-start on login (RunAtLoad)
        auto_restart: Enable auto-restart on crash (KeepAlive)
        throttle_interval_seconds: Interval between restart attempts in seconds

    Returns:
        launchd plist XML content
    """
    # Default log paths
    if log_path is None:
        log_dir = Path.home() / f".{APP_NAME}"
        stdout_log = str(log_dir / "daemon.log")
        stderr_log = str(log_dir / "daemon-error.log")
    else:
        log_dir = Path(log_path).parent
        stdout_log = str(log_dir / "daemon.log")
        stderr_log = str(log_dir / "daemon-error.log")

    run_at_load = "true" if auto_start else "false"

    keep_alive = ""
    if auto_restart:
        keep_alive = """
    <key>KeepAlive</key>
    <dict>
        <key>SuccessfulExit</key>
        <false/>
    </dict>"""

    return f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>{service_label}</string>
    <key>ProgramArguments</key>
    <array>
        <string>{python_exe}</string>
        <string>{daemon_script}</string>
    </array>
    <key>RunAtLoad</key>
    <{run_at_load}/>{keep_alive}
    <key>ThrottleInterval</key>
    <integer>{throttle_interval_seconds}</integer>
    <key>StandardOutPath</key>
    <string>{stdout_log}</string>
    <key>StandardErrorPath</key>
    <string>{stderr_log}</string>
</dict>
</plist>
'''


def get_default_python_exe() -> str:
    """
    Get path to current Python executable.

    Returns:
        Path to Python interpreter
    """
    return sys.executable


def get_default_daemon_script() -> str:
    """
    Get path to daemon server entry point.

    Returns:
        Path to server entry module
    """
    # Use the installed package location
    from ..infrastructure import server_entry

    entry_path = Path(server_entry.__file__)
    return str(entry_path)
