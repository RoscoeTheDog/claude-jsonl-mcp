"""Configuration management commands for claude-jsonl-mcp."""

import typer

from ..config import Settings
from ..paths import get_config_file_path

app = typer.Typer(name='config', help='Configuration management')


@app.command()
def init(force: bool = typer.Option(False, '--force', '-f', help='Overwrite existing config file')):
    """Generate default configuration file at platform-appropriate location.

    Creates config.json with default daemon and server settings.
    Use --force to overwrite an existing configuration file.
    """
    try:
        config_path = get_config_file_path()

        # Check if file already exists
        if config_path.exists() and not force:
            typer.echo(f"[ERROR] Config file already exists: {config_path}", err=True)
            typer.echo("Use --force to overwrite", err=True)
            raise typer.Exit(1)

        # Create parent directories
        config_path.parent.mkdir(parents=True, exist_ok=True)

        # Generate default settings as JSON
        settings = Settings()
        config_json = settings.model_dump_json(indent=2)

        # Write to file
        with open(config_path, 'w', encoding='utf-8') as f:
            f.write(config_json)

        typer.echo(f"[OK] Created config file: {config_path}")

    except Exception as e:
        typer.echo(f"[ERROR] Failed to initialize config: {e}", err=True)
        raise typer.Exit(1)


@app.command()
def show():
    """Display current configuration as formatted JSON.

    Loads configuration from file (if exists) and environment variables,
    then displays the resulting merged configuration.
    """
    try:
        settings = Settings()
        config_json = settings.model_dump_json(indent=2)
        typer.echo(config_json)

    except Exception as e:
        typer.echo(f"[ERROR] Failed to load config: {e}", err=True)
        raise typer.Exit(1)


@app.command()
def edit():
    """Open configuration file in system default editor.

    Launches the config.json file in your system's default JSON/text editor.
    Creates the file with defaults if it doesn't exist.
    """
    try:
        config_path = get_config_file_path()

        # Create config with defaults if it doesn't exist
        if not config_path.exists():
            config_path.parent.mkdir(parents=True, exist_ok=True)
            settings = Settings()
            config_json = settings.model_dump_json(indent=2)
            with open(config_path, 'w', encoding='utf-8') as f:
                f.write(config_json)
            typer.echo(f"[OK] Created new config file: {config_path}")

        # Launch in system editor
        typer.launch(str(config_path))

    except Exception as e:
        typer.echo(f"[ERROR] Failed to open editor: {e}", err=True)
        raise typer.Exit(1)


@app.command()
def validate():
    """Validate configuration file syntax and structure.

    Attempts to load and parse the configuration file.
    Reports any validation errors or confirms valid configuration.
    """
    try:
        config_path = get_config_file_path()

        if not config_path.exists():
            typer.echo(f"[ERROR] Config file not found: {config_path}", err=True)
            typer.echo("Run 'claude-jsonl-mcp config init' to create one", err=True)
            raise typer.Exit(1)

        # Attempt to load settings - will raise ValidationError if invalid
        Settings()

        typer.echo("[OK] Configuration valid")
        typer.echo(f"Config file: {config_path}")

    except Exception as e:
        typer.echo(f"[ERROR] Configuration invalid: {e}", err=True)
        raise typer.Exit(1)
