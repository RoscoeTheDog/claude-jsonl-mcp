"""Interactive setup wizard for claude-jsonl-mcp user environment.

Provides the `claude-jsonl-mcp setup` command which guides users through:
1. System prerequisites check
2. Dynamic port discovery and configuration
3. User directory creation
4. Configuration file generation
5. Claude Code CLI configuration

The wizard auto-discovers an available port so the default config works
without manual intervention, while still allowing users to override via
--port or interactive prompts.
"""

import json
import socket
import subprocess
import sys
from pathlib import Path

import typer

from ...app_settings import AppSettings as Settings
from ...config.config_init import find_available_port
from ...config.settings import DaemonConfig
from ...template_values import DEFAULT_PORT
from ...infrastructure.paths import (
    APP_NAME,
    get_config_dir,
    get_config_file_path,
    get_data_dir,
    get_logs_dir,
)

# Reuse rich console helpers from install module
from .install import print_error, print_step, print_success, print_warning

app = typer.Typer(name="setup", help="Interactive user setup wizard")

DEFAULT_PORT_START = DEFAULT_PORT
SERVICE_NAME = "claude-jsonl-mcp-daemon"
PACKAGE_NAME = "claude_jsonl_mcp"


def _check_windows_service() -> tuple[bool, bool]:
    """Check if the Windows service is installed and running.

    Returns:
        Tuple of (installed, running).
    """
    try:
        result = subprocess.run(
            ["sc", "query", SERVICE_NAME],
            capture_output=True,
            text=True,
        )
        installed = result.returncode == 0
        running = installed and "RUNNING" in result.stdout
        return installed, running
    except FileNotFoundError:
        return False, False


def _configure_claude_code_cli(port: int, force: bool = False) -> bool:
    """Add the MCP server entry to ~/.claude.json.

    Args:
        port: Port number for the streamable-HTTP endpoint (/mcp).
        force: If True, overwrite existing entry.

    A pre-8.0.0 SSE entry ({"type": "sse", ".../sse"}) is stale -- the daemon no
    longer serves SSE -- so it is rewritten even without force.

    Returns:
        True if configuration was written, False if skipped.
    """
    claude_config_path = Path.home() / ".claude.json"

    # Load existing config
    config: dict = {}
    if claude_config_path.exists():
        try:
            with open(claude_config_path, "r", encoding="utf-8") as f:
                config = json.load(f)
        except (json.JSONDecodeError, OSError):
            config = {}

    # Ensure mcpServers section
    if "mcpServers" not in config:
        config["mcpServers"] = {}

    # Check if already configured
    appname = "claude-jsonl-mcp"
    existing = config["mcpServers"].get(appname) or {}
    stale_sse = existing.get("type") == "sse"
    if appname in config["mcpServers"] and not force and not stale_sse:
        existing_url = config["mcpServers"][appname].get("url", "")
        print_step(f"Claude Code CLI already configured (endpoint: {existing_url})")
        return False

    # Write the streamable-HTTP endpoint (same shape scripts/configure_claude_code.py writes)
    config["mcpServers"][appname] = {
        "type": "http",
        "url": f"http://127.0.0.1:{port}/mcp",
    }

    # Create backup if file exists
    if claude_config_path.exists():
        backup_path = claude_config_path.with_suffix(".json.bak")
        import shutil

        shutil.copy2(claude_config_path, backup_path)

    with open(claude_config_path, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)

    return True


def _verify_connectivity(port: int) -> bool:
    """Check if the MCP server is responding on the given port.

    Args:
        port: Port to check.

    Returns:
        True if a TCP connection succeeds.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(2)
        try:
            s.connect(("127.0.0.1", port))
            return True
        except (OSError, ConnectionRefusedError):
            return False


@app.callback(invoke_without_command=True)
def wizard(
    port: int = typer.Option(
        None, "--port", "-p", help="Port override (skips auto-detection)"
    ),
    no_interactive: bool = typer.Option(
        False, "--no-interactive", help="Skip all prompts (use defaults/auto)"
    ),
    force: bool = typer.Option(
        False, "--force", "-f", help="Overwrite existing configuration"
    ),
):
    """Interactive setup wizard for new users.

    Configures the user environment with automatic port discovery so
    the default config works without manual intervention. Use --port
    to override, or run interactively to confirm/change the port.
    """
    platform = "windows" if sys.platform == "win32" else ("macos" if sys.platform == "darwin" else "linux")

    typer.echo("============================================")
    typer.echo(f"  {APP_NAME} - User Setup Wizard")
    typer.echo("============================================")
    typer.echo("")

    # ---- Step 0: migrate a pre-8.0.0 config file (transport "sse" fails validation) ----
    from ...app_settings import migrate_legacy_config
    if migrate_legacy_config():
        print_step("Migrated config: daemon.transport sse -> streamable-http")

    # ---- Step 1: Prerequisites ----
    typer.echo("[1/5] Checking system prerequisites...")

    # Python version
    py_version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    print_success(f"Python {py_version}")

    # Platform
    print_success(f"Platform: {platform}")

    # Windows service check
    if platform == "windows":
        installed, running = _check_windows_service()
        if installed:
            if running:
                print_success(f"Service: {SERVICE_NAME} (RUNNING)")
            else:
                print_warning(f"Service: {SERVICE_NAME} (INSTALLED, not running)")
        else:
            print_warning(f"Service: {SERVICE_NAME} not found")
            typer.echo("         An administrator may need to run install.bat first.")

    typer.echo("")

    # ---- Step 2: Port configuration ----
    typer.echo("[2/5] Port configuration")

    if port is not None:
        # User explicitly specified a port
        selected_port = port
        print_success(f"Using specified port {selected_port}")
    else:
        # Auto-discover
        typer.echo(f"  Scanning for available port starting at {DEFAULT_PORT_START}...")
        try:
            auto_port = find_available_port()
        except RuntimeError as e:
            print_error(str(e))
            raise typer.Exit(1)

        if auto_port == DEFAULT_PORT_START:
            print_success(f"Port {auto_port} is available")
        else:
            print_warning(f"Port {DEFAULT_PORT_START} is in use")
            print_success(f"Next available port: {auto_port}")

        if no_interactive:
            selected_port = auto_port
        else:
            # Interactive confirmation
            confirmed = typer.confirm(
                f"  Use port {auto_port}?", default=True
            )
            if confirmed:
                selected_port = auto_port
            else:
                selected_port = typer.prompt(
                    "  Enter desired port", type=int, default=auto_port
                )

    typer.echo("")

    # ---- Step 3: Create directories ----
    typer.echo("[3/5] Creating user directories...")

    config_dir = get_config_dir()
    logs_dir = get_logs_dir()
    data_dir = get_data_dir()

    for label, dir_path in [("Config", config_dir), ("Logs", logs_dir), ("Data", data_dir)]:
        dir_path.mkdir(parents=True, exist_ok=True)
        typer.echo(f"  {label:8s}{dir_path}")

    print_success("Directories created")
    typer.echo("")

    # ---- Step 4: Generate configuration ----
    typer.echo("[4/5] Generating configuration...")

    config_path = get_config_file_path()
    if config_path.exists() and not force:
        print_step(f"Config already exists: {config_path}")
        # Read existing config to get port for CLI step
        try:
            settings = Settings()
            existing_port = settings.daemon.port
            if existing_port != selected_port:
                print_warning(
                    f"Existing config uses port {existing_port}; keeping it. "
                    "Use --force to overwrite."
                )
                selected_port = existing_port
        except Exception:
            pass
    else:
        # Build config with selected port
        daemon_config = DaemonConfig(port=selected_port)
        settings = Settings(daemon=daemon_config)

        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_json = settings.model_dump_json(indent=2)
        with open(config_path, "w", encoding="utf-8") as f:
            f.write(config_json)

        print_success(f"Config created: {config_path} (port: {selected_port})")

    typer.echo("")

    # ---- Step 5: Configure Claude Code CLI ----
    typer.echo("[5/5] Configuring Claude Code CLI...")

    try:
        if _configure_claude_code_cli(selected_port, force=force):
            print_success("Added MCP server to ~/.claude.json")
        # If it returned False, print_step already showed the message
    except Exception as e:
        print_error(f"Failed to configure Claude Code CLI: {e}")
        typer.echo("       You can configure manually by adding to ~/.claude.json:")
        typer.echo(f'       "claude-jsonl-mcp": {{"type": "http", "url": "http://127.0.0.1:{selected_port}/mcp"}}')

    typer.echo(f"  MCP endpoint: http://127.0.0.1:{selected_port}/mcp")
    typer.echo("")

    # ---- Verify connectivity (informational, not a failure) ----
    if _verify_connectivity(selected_port):
        print_success(f"MCP server is responding on port {selected_port}")
    else:
        print_step(f"MCP server not yet responding on port {selected_port} (normal during install)")

    typer.echo("")

    # ---- Summary ----
    typer.echo("============================================")
    typer.echo("  Setup Complete!")
    typer.echo("============================================")
    typer.echo("Restart Claude Code CLI to connect.")


# Register the wizard on the snippet's root app (cli/__init__.py domain_command_imports).
from . import app as _root_app  # noqa: E402

_root_app.add_typer(app, name="setup")
