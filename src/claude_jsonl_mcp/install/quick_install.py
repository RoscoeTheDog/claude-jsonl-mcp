# [TEMPLATE:FILE id=01KR6N6EK0MVW2Z8TJPERX09N5]
"""Quick install command - All-in-one installation.

Combines service installation, config generation, and daemon start
into a single command for easy onboarding.

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING
from ..template_values import APP_NAME, DEFAULT_PORT

if TYPE_CHECKING:
    pass

# Try rich for pretty output
try:
    from rich.console import Console

    console = Console()
except ImportError:
    # Fallback to simple print

    class FallbackConsole:
        def print(self, msg: str, **kwargs) -> None:
            # Strip rich formatting
            import re

            clean = re.sub(r"\[.*?\]", "", msg)
            print(clean)

    console = FallbackConsole()

# Configuration


def quick_install(
    force: bool = False,
    port: int = DEFAULT_PORT,
    no_start: bool = False,
) -> None:
    """One-command installation: service + config + start.

    Args:
        force: Force reinstallation even if already installed.
        port: Server port number.
        no_start: Skip starting the service after install.

    This function:
        1. Checks/requests admin privileges (Windows)
        2. Installs the bootstrap service
        3. Generates default configuration
        4. Starts the service
        5. Enables the MCP daemon
    """
    console.print(f"[bold]{APP_NAME} Quick Install[/bold]\n")

    # Step 1: Check/request admin (Windows)
    if sys.platform == "win32":
        if not _is_admin():
            console.print(
                "[yellow]Admin privileges required. Requesting elevation...[/yellow]"
            )
            _elevate_and_rerun()
            return

        console.print("[green][OK][/green] Running with admin privileges")

    # Step 2: Install OS service
    console.print("\n[dim]Installing bootstrap service...[/dim]")
    try:
        _install_service(force=force)
        console.print("[green][OK][/green] Service installed")
    except Exception as e:
        console.print(f"[red][ERROR][/red] Service installation failed: {e}")
        sys.exit(1)

    # Step 3: Generate config
    console.print("\n[dim]Generating configuration...[/dim]")
    config_path = _init_config(force=force, port=port)
    console.print(f"[green][OK][/green] Config: {config_path}")

    # Step 4: Start service
    if not no_start:
        console.print("\n[dim]Starting service...[/dim]")
        try:
            _start_service()
            console.print("[green][OK][/green] Service started")
        except Exception as e:
            console.print(f"[yellow][WARN][/yellow] Service start failed: {e}")

        # Step 5: Enable daemon
        console.print("\n[dim]Enabling MCP daemon...[/dim]")
        try:
            _enable_daemon()
            console.print("[green][OK][/green] Daemon enabled")
        except Exception as e:
            console.print(f"[yellow][WARN][/yellow] Daemon enable failed: {e}")

    # Print summary
    _print_summary(config_path, port)


def uninstall(
    keep_config: bool = True,
    keep_logs: bool = True,
    force: bool = False,
) -> None:
    """Completely remove application from the system.

    Args:
        keep_config: Preserve configuration files.
        keep_logs: Preserve log files.
        force: Skip confirmation prompt.
    """
    if not force:
        console.print(f"This will uninstall {APP_NAME}.")
        response = input("Continue? [y/N]: ").strip().lower()
        if response != "y":
            console.print("Cancelled.")
            return

    console.print(f"\n[bold]{APP_NAME} Uninstall[/bold]\n")

    # Stop daemon
    console.print("[dim]Stopping daemon...[/dim]")
    try:
        _disable_daemon()
        console.print("[green][OK][/green] Daemon stopped")
    except Exception:
        console.print("[dim]Daemon was not running[/dim]")

    # Stop and uninstall service
    console.print("\n[dim]Stopping service...[/dim]")
    try:
        _stop_service()
        console.print("[green][OK][/green] Service stopped")
    except Exception:
        console.print("[dim]Service was not running[/dim]")

    console.print("\n[dim]Uninstalling service...[/dim]")
    try:
        _uninstall_service()
        console.print("[green][OK][/green] Service uninstalled")
    except Exception as e:
        console.print(f"[yellow][WARN][/yellow] Service uninstall: {e}")

    # Optional: Remove config
    if not keep_config:
        config_dir = _get_config_dir()
        if config_dir.exists():
            shutil.rmtree(config_dir)
            console.print(f"\n[dim]Removed config: {config_dir}[/dim]")

    # Optional: Remove logs
    if not keep_logs:
        logs_dir = _get_logs_dir()
        if logs_dir.exists():
            shutil.rmtree(logs_dir)
            console.print(f"[dim]Removed logs: {logs_dir}[/dim]")

    console.print(f"\n[green]{APP_NAME} uninstalled successfully.[/green]")


# ============================================
# Helper Functions
# ============================================


def _is_admin() -> bool:
    """Check if running with admin privileges (Windows)."""
    if sys.platform != "win32":
        return True  # Not applicable on other platforms

    try:
        import ctypes

        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def _elevate_and_rerun() -> None:
    """Re-launch with admin privileges (Windows)."""
    import ctypes

    ctypes.windll.shell32.ShellExecuteW(
        None,
        "runas",
        sys.executable,
        " ".join(sys.argv),
        None,
        1,  # SW_SHOWNORMAL
    )
    sys.exit(0)


def _get_config_dir() -> Path:
    """Get platform-specific config directory."""
    import os

    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / APP_NAME / "config"
    elif sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        xdg_config = os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))
        return Path(xdg_config) / APP_NAME.lower()


def _get_logs_dir() -> Path:
    """Get platform-specific logs directory."""
    import os

    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / APP_NAME / "logs"
    elif sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / APP_NAME
    else:
        xdg_state = os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local" / "state"))
        return Path(xdg_state) / APP_NAME.lower() / "logs"


def _init_config(force: bool = False, port: int = DEFAULT_PORT) -> Path:
    """Generate default configuration."""
    import json

    config_dir = _get_config_dir()
    config_path = config_dir / "config.json"

    if config_path.exists() and not force:
        return config_path

    config_dir.mkdir(parents=True, exist_ok=True)

    config = {
        "daemon": {
            "enabled": True,
            "host": "127.0.0.1",
            "port": port,
            "log_level": "DEBUG",
            "config_poll_seconds": 3,
            "wait_for_session": True,
        },
        "server": {},
    }

    config_path.write_text(json.dumps(config, indent=2))
    return config_path


def _install_service(force: bool = False) -> None:
    """Install the daemon service via pywin32 Windows Service (SCM)."""
    # Import installer module
    # from PACKAGE_NAME.lifecycle.installer import get_installer
    # installer = get_installer()
    # installer.install(force=force)

    # Placeholder - replace with actual implementation
    pass


def _uninstall_service() -> None:
    """Uninstall the bootstrap service."""
    # from PACKAGE_NAME.lifecycle.installer import get_installer
    # installer = get_installer()
    # installer.uninstall()
    pass


def _start_service() -> None:
    """Start the bootstrap service."""
    # from PACKAGE_NAME.lifecycle.installer import get_installer
    # installer = get_installer()
    # installer.start()
    pass


def _stop_service() -> None:
    """Stop the bootstrap service."""
    # from PACKAGE_NAME.lifecycle.installer import get_installer
    # installer = get_installer()
    # installer.stop()
    pass


def _enable_daemon() -> None:
    """Enable the MCP daemon via config."""
    # from PACKAGE_NAME.lifecycle.config import mutate_config
    # mutate_config(daemon_enabled=True)
    pass


def _disable_daemon() -> None:
    """Disable the MCP daemon via config."""
    # from PACKAGE_NAME.lifecycle.config import mutate_config
    # mutate_config(daemon_enabled=False)
    pass


def _print_summary(config_path: Path, port: int) -> None:
    """Print installation summary."""
    logs_dir = _get_logs_dir()

    console.print("\n[green]Installation complete![/green]")
    console.print(f"\n  Config: {config_path}")
    console.print(f"  Logs:   {logs_dir}")
    console.print(f"  Port:   {port}")
    console.print(f"\n  Status: {APP_NAME} daemon status")
    console.print(f"  Logs:   {APP_NAME} daemon logs -f")


# ============================================
# CLI Entry Points
# ============================================

# Typer integration
try:
    import typer

    def quick_install_command(
        force: bool = typer.Option(False, "--force", "-f", help="Force reinstallation"),
        port: int = typer.Option(DEFAULT_PORT, "--port", "-p", help="Server port"),
        no_start: bool = typer.Option(False, "--no-start", help="Skip starting service"),
    ) -> None:
        """One-command installation: service + config + start."""
        quick_install(
            force=force,
            port=port,
            no_start=no_start,
        )

    def uninstall_command(
        keep_config: bool = typer.Option(
            True,
            "--keep-config/--remove-config",
            help="Preserve config files",
        ),
        keep_logs: bool = typer.Option(
            True,
            "--keep-logs/--remove-logs",
            help="Preserve log files",
        ),
        force: bool = typer.Option(
            False,
            "--force",
            "-f",
            help="Skip confirmation prompt",
        ),
    ) -> None:
        """Completely remove application from the system."""
        uninstall(keep_config=keep_config, keep_logs=keep_logs, force=force)

except ImportError:
    # No typer - provide basic CLI via argparse
    pass


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=f"{APP_NAME} Quick Install")
    subparsers = parser.add_subparsers(dest="command")

    # Install command
    install_parser = subparsers.add_parser("install", help="Install application")
    install_parser.add_argument("--force", "-f", action="store_true")
    install_parser.add_argument("--port", "-p", type=int, default=DEFAULT_PORT)
    install_parser.add_argument("--no-start", action="store_true")
    # Uninstall command
    uninstall_parser = subparsers.add_parser("uninstall", help="Uninstall application")
    uninstall_parser.add_argument("--remove-config", action="store_true")
    uninstall_parser.add_argument("--remove-logs", action="store_true")
    uninstall_parser.add_argument("--force", "-f", action="store_true")

    args = parser.parse_args()

    if args.command == "install":
        quick_install(
            force=args.force,
            port=args.port,
            no_start=args.no_start,
        )
    elif args.command == "uninstall":
        uninstall(
            keep_config=not args.remove_config,
            keep_logs=not args.remove_logs,
            force=args.force,
        )
    else:
        parser.print_help()
