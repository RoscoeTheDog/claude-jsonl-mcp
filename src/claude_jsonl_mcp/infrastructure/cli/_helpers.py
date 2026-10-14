# [TEMPLATE:FILE id=01KR6N6EVZ2Z0Q8REFNMHSVKH2]
"""Shared helper functions and state for CLI commands.

Provides platform-specific utilities used across CLI subcommand modules:
- Admin/root privilege checking
- Daemon health probing via HTTP
- JSON output formatting
- Log file tailing

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import typer

# Module-level variable for --no-interactive flag
_no_interactive: bool = False


def _is_admin() -> bool:
    """Check if the current process has admin/root privileges.

    Platform-specific:
    - Windows: ctypes IsUserAnAdmin
    - Unix: os.geteuid() == 0
    """
    if sys.platform == "win32":
        import ctypes
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    else:
        import os
        return os.geteuid() == 0


def _get_admin_required_message() -> str:
    """Get platform-specific message for admin requirement."""
    if sys.platform == "win32":
        return (
            "Administrator privileges required. "
            "Please run this command from an elevated Command Prompt or PowerShell. "
            "Right-click the terminal and select 'Run as administrator'."
        )
    else:
        return (
            "Root privileges required. "
            f"Please run this command with sudo: sudo {' '.join(sys.argv)}"
        )


def _check_admin_or_exit(json_output: bool = False) -> None:
    """Check admin privileges and exit if not present."""
    if not _is_admin():
        error_msg = _get_admin_required_message()
        if json_output:
            _output_json_error(error_msg, exit_code=1)
        typer.echo(f"Error: {error_msg}")
        raise typer.Exit(1)


def _is_daemon_running(host: str, port: int) -> bool:
    """Check if daemon is running by querying health endpoint.

    Args:
        host: Daemon host (e.g., "127.0.0.1")
        port: Daemon port

    Returns:
        True if daemon is healthy, False otherwise
    """
    try:
        response = httpx.get(f"http://{host}:{port}/health", timeout=2.0)
        return response.status_code == 200
    except httpx.RequestError:
        return False


def _output_json(data: dict, exit_code: int = 0) -> None:
    """Print JSON output and exit."""
    typer.echo(json.dumps(data, indent=2, default=str))
    raise typer.Exit(exit_code)


def _output_json_error(message: str, exit_code: int = 1) -> None:
    """Print JSON error and exit."""
    _output_json({"error": message}, exit_code=exit_code)


def _tail_file(file_path: Path, lines: int = 50) -> list[str]:
    """Read the last N lines of a file."""
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            all_lines = f.readlines()
        return all_lines[-lines:] if len(all_lines) > lines else all_lines
    except (OSError, IOError):
        return []


def _follow_file(file_path: Path, lines: int = 50) -> None:
    """Follow a file (like tail -f). Platform-specific."""
    import subprocess

    if not file_path.exists():
        typer.echo(f"File not found: {file_path}")
        raise typer.Exit(1)

    if sys.platform == "win32":
        subprocess.run([
            "powershell", "-Command",
            f'Get-Content "{file_path}" -Tail {lines} -Wait',
        ])
    else:
        subprocess.run(["tail", "-f", "-n", str(lines), str(file_path)])
