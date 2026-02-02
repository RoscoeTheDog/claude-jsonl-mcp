---
id: "9"
title: "Create CLI bootstrap commands"
type: feature
status: queued
depends_on: ["6"]
acceptance_criteria:
  - "AC-9.1: cli/bootstrap.py created with bootstrap subcommands"
  - "AC-9.2: bootstrap install registers OS service"
  - "AC-9.3: bootstrap uninstall removes OS service"
  - "AC-9.4: bootstrap start starts the service"
  - "AC-9.5: bootstrap stop stops the service"
  - "AC-9.6: bootstrap status shows service state"
  - "AC-9.7: Commands detect and use platform-appropriate installer"
---

## Description

Implement OS service management CLI commands following CLI_COMMANDS.template.md pattern. Commands delegate to platform-specific installers.

## Implementation Notes

**cli/bootstrap.py:**
```python
import typer
import sys

app = typer.Typer(name="bootstrap", help="OS service management")

def get_installer():
    """Get platform-appropriate installer."""
    from ..daemon.installer import get_installer as _get_installer
    return _get_installer()

@app.command()
def install():
    """Register as OS service."""
    installer = get_installer()
    installer.install()
    typer.echo("Service installed")

@app.command()
def uninstall():
    """Remove OS service."""
    installer = get_installer()
    installer.uninstall()
    typer.echo("Service uninstalled")

@app.command()
def start():
    """Start the service."""
    installer = get_installer()
    installer.start()
    typer.echo("Service started")

@app.command()
def stop():
    """Stop the service."""
    installer = get_installer()
    installer.stop()
    typer.echo("Service stopped")

@app.command()
def status():
    """Show service status."""
    installer = get_installer()
    status = installer.status()
    typer.echo(f"Service: {status}")

@app.command("list")
def list_services():
    """List installed services."""
    installer = get_installer()
    services = installer.list()
    for svc in services:
        typer.echo(f"  {svc}")
```

## Verification

```bash
uv run claude-jsonl-mcp bootstrap --help
uv run claude-jsonl-mcp bootstrap status
```
