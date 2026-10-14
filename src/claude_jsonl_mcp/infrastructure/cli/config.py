"""Configuration management commands for claude-jsonl-mcp."""

import os
import subprocess
import sys

import typer

from ...app_settings import AppSettings as Settings
from ...config.settings import DaemonConfig
from ...infrastructure.paths import get_config_file_path

from . import config_app as app  # the snippet's `config` group (cli/__init__.py)


@app.command()
def init(
    port: int = typer.Option(None, '--port', '-p', help='Daemon port (default: 8422)'),
    no_interactive: bool = typer.Option(False, '--no-interactive', help='Skip interactive prompts'),
    force: bool = typer.Option(False, '--force', '-f', help='Overwrite existing config file')
):
    """Generate default configuration file at platform-appropriate location.

    Creates config.json with default daemon and server settings.
    Use --force to overwrite an existing configuration file.
    Use --port to specify custom port, or use interactive mode for prompts.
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

        # Build daemon config with CLI overrides or prompts
        daemon_config_params = {}

        # Handle port
        if port is not None:
            daemon_config_params['port'] = port
        elif not no_interactive:
            # Auto-detect an available port as the default suggestion
            try:
                from .setup import find_available_port
                auto_port = find_available_port()
            except Exception:
                auto_port = 8422
            prompted_port = typer.prompt('Daemon port', default=auto_port, type=int)
            daemon_config_params['port'] = prompted_port
        else:
            # Non-interactive with no explicit port: auto-detect
            try:
                from .setup import find_available_port
                daemon_config_params['port'] = find_available_port()
            except Exception:
                pass  # Fall back to DaemonConfig default (8422)

        # Handle log level
        if not no_interactive:
            log_level = typer.prompt(
                'Log level (DEBUG/INFO/WARNING/ERROR)',
                default='DEBUG',
                type=str
            )
            # Validate and normalize
            log_level_upper = log_level.upper()
            if log_level_upper in ('DEBUG', 'INFO', 'WARNING', 'ERROR'):
                daemon_config_params['log_level'] = log_level_upper

        # Create daemon config and settings
        daemon_config = DaemonConfig(**daemon_config_params)
        settings = Settings(daemon=daemon_config)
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

        # Launch in EDITOR env var, with platform-appropriate fallback
        editor = os.environ.get('EDITOR', 'notepad' if sys.platform == 'win32' else 'vi')
        subprocess.run([editor, str(config_path)], check=False)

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
