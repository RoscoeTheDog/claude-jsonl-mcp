"""CLI commands for daemon control."""

import json
import time

import typer

from ..paths import get_config_file_path, get_logs_dir

app = typer.Typer(name="daemon", help="MCP server control")


@app.command()
def start():
    """Enable MCP server (daemon will start it)."""
    config_path = get_config_file_path()

    # Create config directory if it doesn't exist
    config_path.parent.mkdir(parents=True, exist_ok=True)

    # Load existing config or create default
    if config_path.exists():
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                config = json.load(f)
        except (json.JSONDecodeError, OSError):
            # If file is corrupted, create new config with defaults
            config = {}
    else:
        # Create new config with defaults
        config = {}

    # Ensure daemon section exists
    if 'daemon' not in config:
        config['daemon'] = {}

    # Set daemon.enabled to True
    config['daemon']['enabled'] = True

    # Write back to file
    with open(config_path, 'w', encoding='utf-8') as f:
        json.dump(config, f, indent=2)

    typer.echo("Daemon enabled")


@app.command()
def stop():
    """Disable MCP server."""
    config_path = get_config_file_path()

    # If config doesn't exist, nothing to stop
    if not config_path.exists():
        typer.echo("Config file not found - daemon already disabled")
        return

    # Load config
    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            config = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        typer.echo(f"Error reading config: {e}", err=True)
        raise typer.Exit(1)

    # Ensure daemon section exists
    if 'daemon' not in config:
        config['daemon'] = {}

    # Set daemon.enabled to False
    config['daemon']['enabled'] = False

    # Write back to file
    with open(config_path, 'w', encoding='utf-8') as f:
        json.dump(config, f, indent=2)

    typer.echo("Daemon disabled")


@app.command()
def restart():
    """Restart MCP server."""
    stop()
    time.sleep(1)
    start()
    typer.echo("Daemon restarted")


@app.command()
def status():
    """Show MCP server status."""
    from ..daemon.health import check_health

    result = check_health()

    # Display status
    typer.echo(f"Status: {result['status']}")
    typer.echo(f"Message: {result['message']}")
    typer.echo(f"Config readable: {result['config_readable']}")
    typer.echo(f"Daemon enabled: {result['daemon_enabled']}")
    typer.echo(f"Logs directory exists: {result['logs_dir_exists']}")


@app.command()
def logs(
    lines: int = typer.Option(50, help="Number of lines to show"),
    follow: bool = typer.Option(False, help="Follow log output")
):
    """Show server logs."""
    log_file = get_logs_dir() / "server.log"

    if not log_file.exists():
        typer.echo("No logs found")
        raise typer.Exit(1)

    # Basic tail implementation
    try:
        with open(log_file, 'r', encoding='utf-8') as f:
            all_lines = f.readlines()
            tail_lines = all_lines[-lines:] if len(all_lines) > lines else all_lines

            for line in tail_lines:
                typer.echo(line.rstrip())

        # If follow mode is requested (basic implementation - not truly following)
        if follow:
            typer.echo("[Follow mode not yet implemented - showing last lines only]")

    except OSError as e:
        typer.echo(f"Error reading log file: {e}", err=True)
        raise typer.Exit(1)
