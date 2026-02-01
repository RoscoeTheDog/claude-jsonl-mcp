---
id: "8"
title: "Create CLI daemon commands"
type: feature
status: queued
depends_on: ["6"]
acceptance_criteria:
  - "AC-8.1: cli/daemon.py created with daemon subcommands"
  - "AC-8.2: daemon start sets daemon.enabled=true in config"
  - "AC-8.3: daemon stop sets daemon.enabled=false in config"
  - "AC-8.4: daemon restart cycles enabled flag"
  - "AC-8.5: daemon status shows health check result"
  - "AC-8.6: daemon logs tails server.log"
---

## Description

Implement MCP server control CLI commands following CLI_COMMANDS.template.md pattern.

## Implementation Notes

**cli/daemon.py:**
```python
import typer

app = typer.Typer(name="daemon", help="MCP server control")

@app.command()
def start():
    """Enable MCP server (daemon will start it)."""
    from ..paths import get_config_file_path
    import json

    config_path = get_config_file_path()
    config = json.loads(config_path.read_text())
    config["daemon"]["enabled"] = True
    config_path.write_text(json.dumps(config, indent=2))
    typer.echo("Daemon enabled")

@app.command()
def stop():
    """Disable MCP server."""
    from ..paths import get_config_file_path
    import json

    config_path = get_config_file_path()
    config = json.loads(config_path.read_text())
    config["daemon"]["enabled"] = False
    config_path.write_text(json.dumps(config, indent=2))
    typer.echo("Daemon disabled")

@app.command()
def restart():
    """Restart MCP server."""
    stop()
    import time
    time.sleep(1)
    start()
    typer.echo("Daemon restarted")

@app.command()
def status():
    """Show MCP server status."""
    from ..daemon.health import check_health
    result = check_health()
    typer.echo(f"Status: {result['status']}")

@app.command()
def logs(lines: int = 50, follow: bool = False):
    """Show server logs."""
    from ..paths import get_logs_dir
    log_file = get_logs_dir() / "server.log"
    if not log_file.exists():
        typer.echo("No logs found")
        raise typer.Exit(1)
    # Tail implementation
```

## Verification

```bash
uv run claude-jsonl-mcp daemon --help
uv run claude-jsonl-mcp daemon status
```
