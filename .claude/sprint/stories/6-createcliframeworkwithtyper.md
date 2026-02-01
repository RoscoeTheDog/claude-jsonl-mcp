---
id: "6"
title: "Create CLI framework with typer"
type: feature
status: passed
depends_on: ["3"]
acceptance_criteria:
  - "AC-6.1: cli/__init__.py created with main typer app"
  - "AC-6.2: cli/install.py created with quick-install and uninstall commands"
  - "AC-6.3: version command shows package version"
  - "AC-6.4: __main__.py updated to use typer CLI"
  - "AC-6.5: claude-jsonl-mcp --help shows all commands"
  - "AC-6.6: CLI entry point works via uv run claude-jsonl-mcp"
---

## Acceptance Criteria

- [x] AC-6.1: cli/__init__.py created with main typer app (P0)
- [x] AC-6.2: cli/install.py created with quick-install and uninstall commands (P0)
- [x] AC-6.3: version command shows package version (P0)
- [x] AC-6.4: __main__.py updated to use typer CLI (P0)
- [x] AC-6.5: claude-jsonl-mcp --help shows all commands (P0)
- [x] AC-6.6: CLI entry point works via uv run claude-jsonl-mcp (P0)

## Description

Create the typer-based CLI framework following CLI_COMMANDS.template.md pattern. This provides the main app with version, quick-install, and uninstall commands.

## Implementation Notes

**cli/__init__.py:**
```python
import typer
from . import bootstrap, daemon, config, install

app = typer.Typer(name="claude-jsonl-mcp", help="MCP server for Claude Code session files")

app.add_typer(bootstrap.app, name="bootstrap")
app.add_typer(daemon.app, name="daemon")
app.add_typer(config.app, name="config")

@app.command()
def version():
    """Show version."""
    from .. import __version__
    typer.echo(f"claude-jsonl-mcp {__version__}")

app.command("quick-install")(install.quick_install)
app.command()(install.uninstall)
```

**__main__.py:**
```python
from .cli import app

if __name__ == "__main__":
    app()
```

## Verification

```bash
uv run claude-jsonl-mcp --help
uv run claude-jsonl-mcp version
```
