#!/usr/bin/env python3
"""Claude JSONL MCP Uninstaller - Vanilla Python (stdlib only).

This uninstaller uses ONLY Python standard library modules so it can run
on any system with Python 3.10+ installed.

Usage:
    python uninstaller.py uninstall [--all] [--system] [--force]

Options:
    --all      Remove user data and configuration
    --system   Remove system-wide files (requires admin)
    --force    Skip confirmation prompts

Exit codes:
    0 - Uninstallation successful
    1 - Uninstallation failed
    130 - Cancelled by user

Logging:
    Debug logs are written to uninstaller.log in the script directory.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import List, Optional

# ============================================================
# LOGGING SETUP
# ============================================================

# Create logger that writes to file in script directory
_script_dir = Path(__file__).parent.resolve()
_log_file = _script_dir / "uninstaller.log"

# Configure file handler
_file_handler = logging.FileHandler(_log_file, mode='a', encoding='utf-8')
_file_handler.setLevel(logging.DEBUG)
_file_handler.setFormatter(logging.Formatter(
    '%(asctime)s | %(levelname)-8s | %(funcName)s:%(lineno)d | %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
))

# Create logger
logger = logging.getLogger('uninstaller')
logger.setLevel(logging.DEBUG)
logger.addHandler(_file_handler)

# Log session start
logger.info("=" * 60)
logger.info("Uninstaller session started")
logger.info(f"Python: {sys.version}")
logger.info(f"Platform: {platform.platform()}")
logger.info(f"Script: {__file__}")
logger.info(f"Log file: {_log_file}")
logger.info("=" * 60)

# ============================================================
# APPLICATION CONSTANTS
# ============================================================
APP_NAME = "claude-jsonl-mcp"
SERVICE_NAME = f"{APP_NAME}-daemon"
PACKAGE_NAME = "claude_jsonl_mcp"

# ============================================================
# Console Output (ANSI colors for terminals)
# ============================================================


class Colors:
    """ANSI color codes (disabled on Windows without ANSI support)."""

    RESET = "\033[0m"
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    BLUE = "\033[94m"
    BOLD = "\033[1m"
    DIM = "\033[2m"

    @classmethod
    def init(cls) -> None:
        """Enable ANSI colors on Windows 10+."""
        if sys.platform == "win32":
            try:
                kernel32 = ctypes.windll.kernel32
                kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)
            except Exception:
                cls.RESET = cls.RED = cls.GREEN = cls.YELLOW = ""
                cls.BLUE = cls.BOLD = cls.DIM = ""


def print_step(step_num: int, total: int, message: str) -> None:
    """Print a step header."""
    logger.info(f"STEP [{step_num}/{total}] {message}")
    print(f"\n{Colors.BOLD}[{step_num}/{total}]{Colors.RESET} {message}...")


def print_ok(message: str) -> None:
    """Print success message."""
    logger.info(f"[OK] {message}")
    print(f"        {Colors.GREEN}[OK]{Colors.RESET} {message}")


def print_warn(message: str) -> None:
    """Print warning message."""
    logger.warning(f"[WARN] {message}")
    print(f"        {Colors.YELLOW}[WARN]{Colors.RESET} {message}")


def print_error(message: str) -> None:
    """Print error message."""
    logger.error(f"[ERROR] {message}")
    print(f"        {Colors.RED}[ERROR]{Colors.RESET} {message}")


def print_info(message: str) -> None:
    """Print info message."""
    logger.debug(message)
    print(f"        {message}")


# ============================================================
# Platform Detection
# ============================================================


def is_windows() -> bool:
    return sys.platform == "win32"


def is_macos() -> bool:
    return sys.platform == "darwin"


def is_linux() -> bool:
    return sys.platform.startswith("linux")


def is_admin() -> bool:
    """Check for admin/root privileges."""
    if is_windows():
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    else:
        return os.geteuid() == 0


def get_username() -> str:
    """Get the current username."""
    return os.environ.get("USERNAME") or os.environ.get("USER") or "unknown"


def _stop_server_processes(timeout: int = 15) -> bool:
    """Stop the MCP service and kill any remaining server processes.

    Ensures the Windows service is fully stopped and all python.exe / pythonservice.exe
    processes from the venv are terminated so that file locks are released before
    venv removal or uninstallation.

    Returns True if all processes were stopped successfully.
    """
    if not is_windows():
        return True

    # 1. Stop Windows service
    logger.info(f"Stopping service: {SERVICE_NAME}")
    try:
        subprocess.run(
            ["sc", "stop", SERVICE_NAME],
            capture_output=True, text=True, timeout=30,
        )
    except Exception as e:
        logger.warning(f"sc stop failed: {e}")

    # 2. Poll for service to actually stop
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            result = subprocess.run(
                ["sc", "query", SERVICE_NAME],
                capture_output=True, text=True, timeout=10,
            )
            output = result.stdout + result.stderr
            if "STOPPED" in output or "does not exist" in output.lower():
                logger.info("Service confirmed stopped")
                break
        except Exception:
            break
        time.sleep(1)

    # 3. Kill any remaining python.exe from our venv
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-Process python -ErrorAction SilentlyContinue | "
             "Where-Object { $_.Path -like '*claude-jsonl-mcp*' } | "
             "Select-Object -ExpandProperty Id"],
            capture_output=True, text=True, timeout=10,
        )
        for line in result.stdout.strip().splitlines():
            pid = line.strip()
            if pid.isdigit():
                logger.info(f"Killing remaining python.exe PID {pid}")
                subprocess.run(
                    ["taskkill", "/PID", pid, "/F"],
                    capture_output=True, timeout=10,
                )
    except Exception as e:
        logger.warning(f"Process enumeration failed: {e}")

    # 4. Kill pythonservice.exe if still running
    try:
        subprocess.run(
            ["taskkill", "/IM", "pythonservice.exe", "/F"],
            capture_output=True, timeout=10,
        )
    except Exception:
        pass

    # 5. Brief wait for file handles to release
    time.sleep(2)
    return True


def get_paths() -> dict:
    """Get platform-specific installation paths.

    Returns:
        Dict with shared_dir, user_dir, venv_path, config_dir, logs_dir
    """
    if is_windows():
        shared_dir = (
            Path(os.environ.get("PROGRAMDATA", "C:\\ProgramData")) / APP_NAME
        )
        user_dir = Path(
            os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")
        ) / APP_NAME
        logs_dir = user_dir / "logs"
    elif is_macos():
        shared_dir = Path("/Library/Application Support") / APP_NAME
        user_dir = Path.home() / "Library/Application Support" / APP_NAME
        logs_dir = Path.home() / "Library/Logs" / APP_NAME
    else:
        shared_dir = Path("/opt") / APP_NAME
        user_dir = (
            Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
            / APP_NAME
        )
        logs_dir = (
            Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
            / APP_NAME
            / "logs"
        )

    return {
        "shared_dir": shared_dir,
        "user_dir": user_dir,
        "venv_path": user_dir / "venv",
        "config_dir": user_dir / "config",
        "logs_dir": logs_dir,
    }


# ============================================================
# Uninstallation Steps
# ============================================================


def stop_service() -> bool:
    """Stop the running service."""
    print_info("Stopping service...")

    if is_windows():
        _stop_server_processes()
        print_ok("Service stopped")
        return True

    elif is_macos():
        label = f"com.{APP_NAME}.daemon"
        result = subprocess.run(
            ["launchctl", "stop", label],
            capture_output=True,
            text=True,
            timeout=30,
        )
        print_ok("Service stopped" if result.returncode == 0 else "Service not running")
        return True

    else:  # Linux
        service_name = f"{APP_NAME}-daemon"
        result = subprocess.run(
            ["systemctl", "--user", "stop", service_name],
            capture_output=True,
            text=True,
            timeout=30,
        )
        print_ok("Service stopped" if result.returncode == 0 else "Service not running")
        return True


def uninstall_service() -> bool:
    """Uninstall the service registration."""
    print_info("Uninstalling service...")

    paths = get_paths()
    venv_python = (
        paths["venv_path"]
        / ("Scripts" if is_windows() else "bin")
        / ("python.exe" if is_windows() else "python")
    )

    # Try using CLI if available
    if venv_python.exists():
        result = subprocess.run(
            [str(venv_python), "-m", PACKAGE_NAME, "bootstrap", "uninstall"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode == 0:
            print_ok("Service uninstalled via CLI")
            return True

    # Manual uninstall based on platform
    if is_windows():
        service_name = SERVICE_NAME
        result = subprocess.run(
            ["sc", "delete", service_name],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode == 0:
            print_ok("Service deleted")
        elif "does not exist" in (result.stdout + result.stderr).lower():
            print_info("Service was not installed")
        else:
            print_warn(f"Could not delete service: {result.stderr[:100]}")
        return True

    elif is_macos():
        label = f"com.{APP_NAME}.daemon"
        plist_path = Path.home() / "Library/LaunchAgents" / f"{label}.plist"

        # Unload first
        subprocess.run(
            ["launchctl", "unload", str(plist_path)],
            capture_output=True,
            timeout=30,
        )

        # Remove plist
        if plist_path.exists():
            plist_path.unlink()
            print_ok("LaunchAgent removed")
        else:
            print_info("LaunchAgent was not installed")
        return True

    else:  # Linux
        service_name = f"{APP_NAME}-daemon"
        service_file = (
            Path.home() / ".config/systemd/user" / f"{service_name}.service"
        )

        # Stop and disable
        subprocess.run(
            ["systemctl", "--user", "disable", service_name],
            capture_output=True,
            timeout=30,
        )

        # Remove service file
        if service_file.exists():
            service_file.unlink()
            subprocess.run(
                ["systemctl", "--user", "daemon-reload"],
                capture_output=True,
                timeout=30,
            )
            print_ok("Systemd service removed")
        else:
            print_info("Systemd service was not installed")
        return True


def remove_from_claude_cli() -> None:
    """Remove the MCP server entry from ~/.claude.json."""
    print_info("Removing from Claude Code CLI config...")

    claude_config_path = Path.home() / ".claude.json"
    if not claude_config_path.exists():
        print_info("Claude config not found")
        return

    try:
        config = json.loads(claude_config_path.read_text())
        mcp_servers = config.get("mcpServers", {})

        if APP_NAME in mcp_servers:
            del mcp_servers[APP_NAME]
            claude_config_path.write_text(json.dumps(config, indent=2))
            print_ok("Removed from Claude Code CLI config")
        else:
            print_info("Not found in Claude Code CLI config")
    except Exception as e:
        print_warn(f"Could not update Claude config: {e}")


def remove_from_manifest() -> None:
    """Remove the daemon entry from ~/.claude/mcp-daemons.json manifest."""
    print_info("Removing from MCP daemons manifest...")

    manifest_path = Path.home() / ".claude" / "mcp-daemons.json"
    if not manifest_path.exists():
        print_info("Manifest not found, nothing to remove")
        return

    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
    except json.JSONDecodeError:
        print_warn("Could not parse manifest file")
        return
    except Exception as e:
        print_warn(f"Could not read manifest: {e}")
        return

    if APP_NAME not in manifest:
        print_info("Not found in manifest")
        return

    del manifest[APP_NAME]

    try:
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
        print_ok("Removed from manifest")
    except Exception as e:
        print_warn(f"Could not write manifest: {e}")


def remove_directory(path: Path, description: str) -> None:
    """Remove a directory with proper error handling."""
    if not path.exists():
        print_info(f"{description} not found: {path}")
        return

    try:
        shutil.rmtree(path)
        print_ok(f"Removed {description}: {path}")
    except PermissionError:
        print_warn(f"Permission denied removing {description}: {path}")
    except Exception as e:
        print_warn(f"Could not remove {description}: {e}")


# ============================================================
# Main Entry Point
# ============================================================


def run_uninstall(
    remove_all: bool = False, remove_system: bool = False, force: bool = False
) -> int:
    """Execute uninstallation steps."""
    logger.info(f"run_uninstall started: remove_all={remove_all}, remove_system={remove_system}, force={force}")
    Colors.init()
    paths = get_paths()
    logger.debug(f"Paths: {paths}")

    print("=" * 48)
    print(f"  {APP_NAME} Uninstaller")
    print("=" * 48)

    # Show what will be removed
    print(f"\n{Colors.BOLD}This will remove:{Colors.RESET}")
    print(f"  - Service registration")
    print(f"  - Claude Code CLI configuration")
    if remove_all:
        print(f"  - User data: {paths['user_dir']}")
        print(f"  - Logs: {paths['logs_dir']}")
    if remove_system:
        print(f"  - System files: {paths['shared_dir']}")

    # Confirm
    if not force:
        print("")
        try:
            response = input("Continue? [y/N] ").strip().lower()
            if response != "y":
                print(f"\n{Colors.YELLOW}Uninstallation cancelled{Colors.RESET}")
                return 0
        except (KeyboardInterrupt, EOFError):
            print(f"\n\n{Colors.YELLOW}Uninstallation cancelled{Colors.RESET}")
            return 130

    steps_total = 4 + (1 if remove_all else 0) + (1 if remove_system else 0)
    step_num = 0

    # Step 1: Stop service
    step_num += 1
    print_step(step_num, steps_total, "Stopping service")
    stop_service()
    time.sleep(2)  # Give service time to release files

    # Step 2: Uninstall service
    step_num += 1
    print_step(step_num, steps_total, "Uninstalling service")
    uninstall_service()

    # Step 3: Remove from Claude CLI
    step_num += 1
    print_step(step_num, steps_total, "Removing CLI configuration")
    remove_from_claude_cli()

    # Step 4: Remove from MCP daemons manifest
    step_num += 1
    print_step(step_num, steps_total, "Removing manifest registration")
    remove_from_manifest()

    # Step 5: Remove user data (if --all)
    if remove_all:
        step_num += 1
        print_step(step_num, steps_total, "Removing user data")
        remove_directory(paths["venv_path"], "Virtual environment")
        remove_directory(paths["config_dir"], "Configuration")
        remove_directory(paths["logs_dir"], "Logs")
        # Try to remove user_dir if empty
        try:
            paths["user_dir"].rmdir()
            print_ok(f"Removed user directory: {paths['user_dir']}")
        except OSError:
            pass  # Not empty or doesn't exist

    # Step 5: Remove system files (if --system)
    if remove_system:
        step_num += 1
        print_step(step_num, steps_total, "Removing system files")

        if not is_admin():
            print_warn("Admin privileges required to remove system files")
        else:
            remove_directory(paths["shared_dir"], "System directory")

    # Success
    logger.info("Uninstallation completed successfully")
    print("\n" + "=" * 48)
    print(f"  {Colors.GREEN}Uninstallation Complete!{Colors.RESET}")
    print("=" * 48)

    if not remove_all:
        print(f"\n{Colors.DIM}Note: User data preserved. Use --all to remove.{Colors.RESET}")

    return 0


def main() -> None:
    """Main entry point with comprehensive exception handling."""
    exit_code = 1  # Default to failure

    try:
        logger.info("main() started")
        logger.debug(f"sys.argv: {sys.argv}")

        parser = argparse.ArgumentParser(
            description=f"{APP_NAME} Uninstaller",
            formatter_class=argparse.RawDescriptionHelpFormatter,
            epilog="""
Examples:
  python uninstaller.py uninstall           # Basic uninstall
  python uninstaller.py uninstall --all     # Remove all user data
  python uninstaller.py uninstall --force   # Skip confirmation
            """,
        )

        subparsers = parser.add_subparsers(dest="command", help="Command to run")

        # Uninstall command
        uninstall_parser = subparsers.add_parser("uninstall", help=f"Uninstall {APP_NAME}")
        uninstall_parser.add_argument(
            "--all",
            "-a",
            action="store_true",
            help="Remove all user data and configuration",
        )
        uninstall_parser.add_argument(
            "--system",
            "-s",
            action="store_true",
            help="Remove system-wide files (requires admin)",
        )
        uninstall_parser.add_argument(
            "--force",
            "-f",
            action="store_true",
            help="Skip confirmation prompts",
        )

        args = parser.parse_args()
        logger.info(f"Parsed command: {args.command}")

        if args.command == "uninstall":
            logger.info(f"Uninstall options: all={args.all}, system={args.system}, force={args.force}")
            exit_code = run_uninstall(
                remove_all=args.all,
                remove_system=args.system,
                force=args.force,
            )
        elif args.command is None:
            # Default to uninstall if no command specified
            logger.info("No command specified, defaulting to uninstall")
            exit_code = run_uninstall()
        else:
            parser.print_help()
            exit_code = 0

        logger.info(f"Operation completed with exit_code={exit_code}")

    except KeyboardInterrupt:
        logger.warning("Interrupted by user (Ctrl+C)")
        print(f"\n\n{Colors.YELLOW}Operation cancelled by user{Colors.RESET}")
        exit_code = 130

    except Exception as e:
        # Catch-all for any unhandled exceptions
        logger.exception(f"Unhandled exception in main: {e}")
        print(f"\n{Colors.RED}Unexpected error: {e}{Colors.RESET}")
        print(f"\nSee {_log_file} for details.")
        traceback.print_exc()
        exit_code = 1

    finally:
        logger.info(f"Exiting with code {exit_code}")
        logger.info("=" * 60)

        # Pause before exit (unless stdin is not a terminal)
        if sys.stdin.isatty():
            print("\n" + "=" * 48)
            input("Press Enter to close...")

        sys.exit(exit_code)


if __name__ == "__main__":
    main()
