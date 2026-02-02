---
id: "7"
title: "Create CLI config commands"
type: feature
status: passed
depends_on: ["6"]
acceptance_criteria:
  - "AC-7.1: cli/config.py created with config subcommands"
  - "AC-7.2: config init generates default config.json"
  - "AC-7.3: config show displays current configuration"
  - "AC-7.4: config edit opens config in system editor"
  - "AC-7.5: config validate checks config validity"
  - "AC-7.6: Config file created at platform-appropriate location"
---

## Acceptance Criteria

- [ ] P0: AC-7.1: cli/config.py created with config subcommands
- [ ] P0: AC-7.2: config init generates default config.json
- [ ] P0: AC-7.3: config show displays current configuration
- [ ] P0: AC-7.4: config edit opens config in system editor
- [ ] P0: AC-7.5: config validate checks config validity
- [ ] P0: AC-7.6: Config file created at platform-appropriate location

## Description

Implement config management CLI commands following CLI_COMMANDS.template.md pattern.

## Implementation Notes

**cli/config.py:**
```python
import typer
from pathlib import Path

app = typer.Typer(name="config", help="Configuration management")

@app.command()
def init(force: bool = False):
    """Generate default configuration file."""
    from ..config import Settings
    from ..paths import get_config_file_path

    config_path = get_config_file_path()
    if config_path.exists() and not force:
        typer.echo(f"Config exists: {config_path}")
        raise typer.Exit(1)

    config_path.parent.mkdir(parents=True, exist_ok=True)
    settings = Settings()
    config_path.write_text(settings.model_dump_json(indent=2))
    typer.echo(f"Created: {config_path}")

@app.command()
def show():
    """Display current configuration."""
    from ..config import Settings
    settings = Settings()
    typer.echo(settings.model_dump_json(indent=2))

@app.command()
def edit():
    """Open configuration in editor."""
    from ..paths import get_config_file_path
    import subprocess
    config_path = get_config_file_path()
    typer.launch(str(config_path))

@app.command()
def validate():
    """Validate configuration file."""
    from ..config import Settings
    try:
        Settings()
        typer.echo("Configuration valid")
    except Exception as e:
        typer.echo(f"Invalid: {e}", err=True)
        raise typer.Exit(1)
```

## Verification

```bash
uv run claude-jsonl-mcp config init
uv run claude-jsonl-mcp config show
uv run claude-jsonl-mcp config validate
```
