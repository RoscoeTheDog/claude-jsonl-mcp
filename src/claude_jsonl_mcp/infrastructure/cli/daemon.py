"""CLI commands for daemon control."""

import json
import subprocess
import sys
import time

import typer

from ...infrastructure.paths import get_data_dir, get_logs_dir

from . import daemon_app as app  # the snippet's `daemon` group (cli/__init__.py)


@app.command()
def start():
    """Enable MCP server (daemon will start it)."""
    from ...app_settings import mutate_config
    mutate_config(daemon_enabled=True)
    typer.echo("Daemon enabled")


@app.command()
def stop():
    """Disable MCP server."""
    from ...app_settings import mutate_config
    mutate_config(daemon_enabled=False)
    typer.echo("Daemon disabled")


@app.command()
def restart():
    """Restart MCP server."""
    stop()
    time.sleep(1)
    start()
    typer.echo("Daemon restarted")


@app.command()
def status(
    json_output: bool = typer.Option(False, '--json', help='Output as JSON')
):
    """Show MCP server status."""
    from ...observability.health import check_health

    result = check_health()

    # Read circuit breaker state if available
    cb_state = {}
    try:
        cb_path = get_data_dir() / 'circuit_breaker_state.json'
        if cb_path.exists():
            with open(cb_path, 'r', encoding='utf-8') as f:
                cb_state = json.load(f)
    except Exception:
        pass

    if json_output:
        merged = dict(result)
        if cb_state:
            merged['circuit_breaker'] = cb_state
        typer.echo(json.dumps(merged))
    else:
        typer.echo(f"Status: {result['status']}")
        typer.echo(f"Message: {result['message']}")
        typer.echo(f"Config readable: {result['config_readable']}")
        typer.echo(f"Daemon enabled: {result['daemon_enabled']}")
        typer.echo(f"Logs directory exists: {result['logs_dir_exists']}")
        if cb_state:
            typer.echo(f"Circuit breaker: {cb_state}")


@app.command()
def logs(
    lines: int = typer.Option(50, '-n', '--lines', help="Number of lines to show"),
    follow: bool = typer.Option(False, '-f', '--follow', help="Follow log output")
):
    """Show server logs."""
    log_file = get_logs_dir() / "server.log"

    if not log_file.exists():
        typer.echo("No logs found")
        raise typer.Exit(1)

    if follow:
        # Use platform-native follow mode
        if sys.platform == 'win32':
            subprocess.run(
                ['powershell.exe', '-Command', f'Get-Content -Path "{log_file}" -Wait -Tail {lines}'],
                check=False
            )
        else:
            subprocess.run(['tail', '-f', '-n', str(lines), str(log_file)], check=False)
        return

    # Basic tail implementation (no follow)
    try:
        with open(log_file, 'r', encoding='utf-8') as f:
            all_lines = f.readlines()
            tail_lines = all_lines[-lines:] if len(all_lines) > lines else all_lines

            for line in tail_lines:
                typer.echo(line.rstrip())

    except OSError as e:
        typer.echo(f"Error reading log file: {e}", err=True)
        raise typer.Exit(1)
