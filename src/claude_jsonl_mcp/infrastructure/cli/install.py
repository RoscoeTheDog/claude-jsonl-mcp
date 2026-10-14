"""Installation commands for claude-jsonl-mcp."""

import json
import shutil
import sys

import typer

from ...app_settings import AppSettings as Settings
from ...config.settings import DaemonConfig
from ...infrastructure.paths import get_config_dir, get_config_file_path, get_logs_dir

# Try to import rich for better output, fall back to basic typer.echo
try:
    from rich.console import Console
    console = Console()

    def print_step(message: str):
        console.print(f"[bold blue][*][/bold blue] {message}")

    def print_success(message: str):
        console.print(f"[bold green][OK][/bold green] {message}")

    def print_error(message: str):
        console.print(f"[bold red][ERROR][/bold red] {message}")

    def print_warning(message: str):
        console.print(f"[bold yellow][WARN][/bold yellow] {message}")

except ImportError:
    def print_step(message: str):
        typer.echo(f"[*] {message}")

    def print_success(message: str):
        typer.echo(f"[OK] {message}")

    def print_error(message: str):
        typer.echo(f"[ERROR] {message}")

    def print_warning(message: str):
        typer.echo(f"[WARN] {message}")


def _is_admin() -> bool:
    """Check if running with administrator privileges on Windows.

    Returns:
        True if admin on Windows, always True on Unix-like systems
    """
    if sys.platform == 'win32':
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    return True


def _elevate_and_rerun() -> None:
    """Re-launch the current script with elevated privileges on Windows.

    Uses ShellExecuteW with 'runas' verb to trigger UAC elevation.
    """
    if sys.platform != 'win32':
        return

    try:
        import ctypes
        # ShellExecuteW parameters: hwnd, operation, file, params, directory, show_cmd
        ret = ctypes.windll.shell32.ShellExecuteW(
            None,
            "runas",
            sys.executable,
            " ".join(sys.argv),
            None,
            1  # SW_SHOWNORMAL
        )
        if ret > 32:  # Success
            raise typer.Exit(0)
        else:
            print_error(f"Failed to elevate privileges (error code: {ret})")
            raise typer.Exit(1)
    except Exception as e:
        print_error(f"Failed to elevate: {e}")
        raise typer.Exit(1)


def _get_installer():
    """Get platform-specific service installer.

    Returns:
        Installer instance or None if not yet implemented
    """
    try:
        from ...install.installer import get_installer
        return get_installer()
    except ImportError:
        return None


def _generate_config(port: int, force: bool = False) -> bool:
    """Generate default configuration file.

    Args:
        port: Port to use for daemon
        force: Whether to overwrite existing config

    Returns:
        True if config was created/updated, False if skipped
    """
    config_path = get_config_file_path()

    if config_path.exists() and not force:
        print_step(f"Config already exists at {config_path}")
        return False

    # Create config directory
    config_path.parent.mkdir(parents=True, exist_ok=True)

    # Create default config with custom port
    daemon_config = DaemonConfig(port=port)
    settings = Settings(daemon=daemon_config)

    # Write config
    config_data = {
        "daemon": daemon_config.model_dump(),
        "server": settings.server.model_dump()
    }

    with open(config_path, 'w', encoding='utf-8') as f:
        json.dump(config_data, f, indent=2)

    print_success(f"Config {'updated' if force else 'created'} at {config_path}")
    return True


def _print_summary(port: int):
    """Print installation summary with paths and next steps.

    Args:
        port: Port the daemon is configured to use
    """
    config_path = get_config_file_path()
    logs_path = get_logs_dir()

    print_success("Installation complete!")
    typer.echo("")
    typer.echo("Configuration:")
    typer.echo(f"  Config: {config_path}")
    typer.echo(f"  Logs:   {logs_path}")
    typer.echo(f"  Port:   {port}")
    typer.echo("")
    typer.echo("Next steps:")
    typer.echo("  - Check service status: claude-jsonl-mcp bootstrap status")
    typer.echo("  - View logs:           claude-jsonl-mcp logs")
    typer.echo("  - Restart Claude Desktop to connect to the MCP server")


def quick_install(
    force: bool = typer.Option(False, "--force", "-f", help="Force reinstallation, overwrite existing config"),
    port: int = typer.Option(8422, "--port", "-p", help="Port for daemon (default: 8422)"),
    no_start: bool = typer.Option(False, "--no-start", help="Skip starting service after install"),
    use_task_scheduler: bool = typer.Option(False, "--use-task-scheduler", help="Use Windows Task Scheduler instead of Windows Service (Windows only)")
):
    """Install claude-jsonl-mcp with full service setup.

    This command performs the complete installation workflow:
    1. Check/request admin privileges (Windows only)
    2. Install bootstrap service (OS-specific)
    3. Generate configuration file
    4. Start service (unless --no-start)
    5. Enable daemon
    """
    try:
        # Step 1: Get installer and check admin privileges
        installer = _get_installer()

        if sys.platform == 'win32':
            is_admin_check = installer.is_admin() if installer is not None else _is_admin()
            if not is_admin_check:
                print_warning("Administrator privileges required on Windows")
                print_step("Requesting elevation...")
                _elevate_and_rerun()

        # Step 2: Install bootstrap service
        print_step("Installing bootstrap service...")

        if installer is None:
            print_warning(
                "Service installer not yet implemented (Story 13 pending).\n"
                "Skipping service installation - manual daemon start will be required."
            )
        else:
            try:
                # Pass platform-specific options
                if hasattr(installer, 'install'):
                    if sys.platform == 'win32' and use_task_scheduler:
                        installer.install(force=force, use_task_scheduler=use_task_scheduler)
                    else:
                        installer.install(force=force)
                    print_success("Service installed")
            except Exception as e:
                print_error(f"Service installation failed: {e}")
                if not force:
                    raise typer.Exit(1)
                print_warning("Continuing with --force flag...")

        # Step 3: Generate config
        print_step("Generating configuration...")
        _generate_config(port=port, force=force)

        # Step 4: Start service (unless --no-start)
        if not no_start and installer is not None:
            print_step("Starting service...")
            try:
                installer.start()
                print_success("Service started")
            except Exception as e:
                print_warning(f"Failed to start service: {e}")
                print_warning("You can start it manually with: claude-jsonl-mcp bootstrap start")

        # Step 5: Enable daemon (update config)
        if not no_start:
            print_step("Enabling daemon...")
            config_path = get_config_file_path()
            if config_path.exists():
                with open(config_path, 'r', encoding='utf-8') as f:
                    config = json.load(f)
                config.setdefault('daemon', {})['enabled'] = True
                with open(config_path, 'w', encoding='utf-8') as f:
                    json.dump(config, f, indent=2)
                print_success("Daemon enabled")

        # Step 6: Print summary
        _print_summary(port=port)

    except typer.Exit:
        raise
    except Exception as e:
        print_error(f"Installation failed: {e}")
        raise typer.Exit(1)


def uninstall(
    remove_config: bool = typer.Option(False, "--remove-config", help="Remove configuration files"),
    remove_logs: bool = typer.Option(False, "--remove-logs", help="Remove log files"),
    force: bool = typer.Option(False, "--force", "-f", help="Skip confirmation prompt")
):
    """Uninstall claude-jsonl-mcp and optionally remove data.

    This command performs the complete uninstallation workflow:
    1. Confirm uninstall (unless --force)
    2. Disable daemon
    3. Stop service
    4. Uninstall service
    5. Optionally remove config directory (--remove-config)
    6. Optionally remove logs directory (--remove-logs)
    """
    try:
        # Step 1: Confirmation prompt
        if not force:
            confirm = typer.confirm(
                "Are you sure you want to uninstall claude-jsonl-mcp?",
                default=False
            )
            if not confirm:
                print_step("Uninstall cancelled")
                return

        # Step 2: Disable daemon
        print_step("Disabling daemon...")
        config_path = get_config_file_path()
        if config_path.exists():
            try:
                with open(config_path, 'r', encoding='utf-8') as f:
                    config = json.load(f)
                config.setdefault('daemon', {})['enabled'] = False
                with open(config_path, 'w', encoding='utf-8') as f:
                    json.dump(config, f, indent=2)
                print_success("Daemon disabled")
            except Exception as e:
                print_warning(f"Failed to disable daemon: {e}")

        # Step 3 & 4: Stop and uninstall service
        installer = _get_installer()

        if installer is None:
            print_warning("Service installer not available - skipping service operations")
        else:
            print_step("Stopping service...")
            try:
                installer.stop()
                print_success("Service stopped")
            except Exception as e:
                print_warning(f"Failed to stop service (may not be running): {e}")

            print_step("Uninstalling service...")
            try:
                installer.uninstall()
                print_success("Service uninstalled")
            except Exception as e:
                print_warning(f"Failed to uninstall service: {e}")

        # Step 5: Remove config directory
        if remove_config:
            config_dir = get_config_dir()
            if config_dir.exists():
                print_step(f"Removing config directory: {config_dir}")
                shutil.rmtree(config_dir)
                print_success("Config directory removed")

        # Step 6: Remove logs directory
        if remove_logs:
            logs_dir = get_logs_dir()
            if logs_dir.exists():
                print_step(f"Removing logs directory: {logs_dir}")
                shutil.rmtree(logs_dir)
                print_success("Logs directory removed")

        # Print summary
        print_success("Uninstall complete!")
        if not remove_config:
            typer.echo(f"\nConfig preserved at: {get_config_dir()}")
            typer.echo("Use --remove-config to delete configuration")
        if not remove_logs:
            typer.echo(f"Logs preserved at: {get_logs_dir()}")
            typer.echo("Use --remove-logs to delete logs")

    except typer.Exit:
        raise
    except Exception as e:
        print_error(f"Uninstall failed: {e}")
        raise typer.Exit(1)


# Kept top-level for existing users (pre-8.0.0 CLI surface); the service verbs also
# live under `bootstrap`. Registered on the snippet's root app.
from . import app as _root_app  # noqa: E402

_root_app.command(name="quick-install")(quick_install)
_root_app.command(name="uninstall")(uninstall)
