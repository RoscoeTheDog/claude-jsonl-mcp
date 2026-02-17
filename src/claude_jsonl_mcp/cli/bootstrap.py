"""OS service management commands for claude-jsonl-mcp daemon.

This module provides CLI commands to install, uninstall, and manage the
claude-jsonl-mcp daemon as a system service on Windows/macOS/Linux.

Note: Requires Story 13 (platform installer factory) to be implemented.
Until then, commands will fail gracefully with an informative message.
"""

import json
import sys

import typer

app = typer.Typer(
    name="bootstrap",
    help="OS service management for claude-jsonl-mcp daemon"
)


def _get_installer():
    """Get platform-appropriate service installer.

    Returns:
        Platform-specific installer instance

    Raises:
        ImportError: If daemon.installer module is not yet implemented
    """
    try:
        from ..daemon.installer import get_installer
        return get_installer()
    except ImportError:
        typer.echo(
            "[ERROR] Service installer not yet implemented.\n"
            "This feature requires Story 13 (platform installer factory) to be completed.\n"
            "The installer will support Windows (NSSM), macOS (launchd), and Linux (systemd).",
            err=True
        )
        raise typer.Exit(1)


@app.command()
def install(
    force: bool = typer.Option(False, "--force", "-f", help="Force reinstall if service already exists")
):
    """Install claude-jsonl-mcp as an OS service.

    Registers the daemon to start automatically on system boot.
    Platform-specific: uses NSSM (Windows), launchd (macOS), or systemd (Linux).

    Use --force to reinstall if the service is already installed.
    """
    try:
        from .install import _is_admin, _elevate_and_rerun
        if sys.platform == 'win32' and not _is_admin():
            _elevate_and_rerun()
            raise typer.Exit(0)

        installer = _get_installer()

        # Check if already installed
        current_status = installer.get_state()
        if current_status != 'UNKNOWN' and not force:
            typer.echo(f"[!] Service already installed (status: {current_status})")
            typer.echo("    Use --force to reinstall")
            raise typer.Exit(1)

        # Force reinstall: stop and uninstall first
        if force and current_status != 'UNKNOWN':
            typer.echo("Force reinstall: removing existing service...")
            try:
                installer.stop()
            except Exception:
                pass  # May already be stopped
            try:
                installer.uninstall()
            except Exception:
                pass  # May fail, proceed anyway

        installer.install()
        typer.echo("[OK] Service installed successfully")
        typer.echo("Use 'claude-jsonl-mcp bootstrap start' to start the service")
    except typer.Exit:
        raise
    except Exception as e:
        typer.echo(f"[ERROR] Failed to install service: {e}", err=True)
        raise typer.Exit(1)


@app.command()
def uninstall():
    """Uninstall claude-jsonl-mcp OS service.

    Removes the daemon service registration from the system.
    The service will no longer start automatically on boot.
    """
    try:
        installer = _get_installer()
        installer.uninstall()
        typer.echo("[OK] Service uninstalled successfully")
    except typer.Exit:
        raise
    except Exception as e:
        typer.echo(f"[ERROR] Failed to uninstall service: {e}", err=True)
        raise typer.Exit(1)


@app.command()
def start():
    """Start the claude-jsonl-mcp daemon service.

    Starts the service if it's installed and not already running.
    """
    try:
        installer = _get_installer()
        installer.start()
        typer.echo("[OK] Service started")
    except typer.Exit:
        raise
    except Exception as e:
        typer.echo(f"[ERROR] Failed to start service: {e}", err=True)
        raise typer.Exit(1)


@app.command()
def stop():
    """Stop the claude-jsonl-mcp daemon service.

    Stops the service if it's currently running.
    """
    try:
        installer = _get_installer()
        installer.stop()
        typer.echo("[OK] Service stopped")
    except typer.Exit:
        raise
    except Exception as e:
        typer.echo(f"[ERROR] Failed to stop service: {e}", err=True)
        raise typer.Exit(1)


@app.command()
def status(
    json_output: bool = typer.Option(False, '--json', help='Output as JSON')
):
    """Check status of the claude-jsonl-mcp daemon service.

    Reports whether the service is installed, running, stopped, etc.
    """
    try:
        installer = _get_installer()
        service_status = installer.get_state()
        installed = service_status != 'UNKNOWN'
        running = service_status == 'RUNNING'

        try:
            from ..daemon.session_detector import is_user_session_active
            session_active = is_user_session_active()
        except Exception:
            session_active = False

        service_name = installer.get_service_name() if hasattr(installer, 'get_service_name') else 'claude-jsonl-mcp-daemon'
        result = {
            'service_name': service_name,
            'installed': installed,
            'running': running,
            'session_active': session_active,
        }

        if json_output:
            typer.echo(json.dumps(result))
        else:
            typer.echo(f"Service: {service_status}")
            typer.echo(f"Installed: {installed}")
            typer.echo(f"Running: {running}")
            typer.echo(f"Session active: {session_active}")
    except typer.Exit:
        raise
    except Exception as e:
        typer.echo(f"[ERROR] Failed to get service status: {e}", err=True)
        raise typer.Exit(1)


@app.command(name="list")
def list_services():
    """List all registered MCP services (future functionality).

    This command is reserved for future use when multiple MCP services
    may be managed through the same interface.
    """
    typer.echo("[INFO] Service listing not yet implemented")
    typer.echo("Currently managing: claude-jsonl-mcp")
