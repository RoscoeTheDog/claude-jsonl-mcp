"""Installation commands for claude-jsonl-mcp."""

import json
import sys
from pathlib import Path

import typer

from ..paths import get_config_dir


def _get_claude_settings_path() -> Path:
    """Get path to Claude Desktop settings file.

    Returns:
        Path to Claude Desktop's config.json

    Raises:
        RuntimeError: If Claude settings directory cannot be determined
    """
    if sys.platform == 'win32':
        # Windows: %APPDATA%\Claude\config.json
        appdata = Path.home() / 'AppData' / 'Roaming'
        return appdata / 'Claude' / 'config.json'
    elif sys.platform == 'darwin':
        # macOS: ~/Library/Application Support/Claude/config.json
        return Path.home() / 'Library' / 'Application Support' / 'Claude' / 'config.json'
    else:
        # Linux: ~/.config/Claude/config.json
        return Path.home() / '.config' / 'Claude' / 'config.json'


def quick_install():
    """Register claude-jsonl-mcp as an MCP server in Claude Desktop.

    This adds the server configuration to Claude Desktop's settings file,
    making it available for use in Claude Code sessions.
    """
    try:
        settings_path = _get_claude_settings_path()

        # Create parent directory if it doesn't exist
        settings_path.parent.mkdir(parents=True, exist_ok=True)

        # Load existing config or create new one
        if settings_path.exists():
            with open(settings_path, 'r', encoding='utf-8') as f:
                config = json.load(f)
        else:
            config = {}

        # Ensure mcpServers section exists
        if 'mcpServers' not in config:
            config['mcpServers'] = {}

        # Add claude-jsonl-mcp server entry
        server_config = {
            'command': sys.executable,
            'args': ['-m', 'claude_jsonl_mcp.server']
        }

        config['mcpServers']['claude-jsonl-mcp'] = server_config

        # Write updated config
        with open(settings_path, 'w', encoding='utf-8') as f:
            json.dump(config, f, indent=2)

        typer.echo(f"[OK] Registered claude-jsonl-mcp in {settings_path}")
        typer.echo("Restart Claude Desktop to activate the MCP server.")

    except Exception as e:
        typer.echo(f"[ERROR] Failed to register: {e}", err=True)
        raise typer.Exit(1)


def uninstall():
    """Remove claude-jsonl-mcp from Claude Desktop's MCP servers.

    This removes the server configuration from Claude Desktop's settings file.
    """
    try:
        settings_path = _get_claude_settings_path()

        if not settings_path.exists():
            typer.echo("[WARN] Claude settings file not found - nothing to uninstall")
            return

        # Load existing config
        with open(settings_path, 'r', encoding='utf-8') as f:
            config = json.load(f)

        # Remove claude-jsonl-mcp from mcpServers if it exists
        if 'mcpServers' in config and 'claude-jsonl-mcp' in config['mcpServers']:
            del config['mcpServers']['claude-jsonl-mcp']

            # Write updated config
            with open(settings_path, 'w', encoding='utf-8') as f:
                json.dump(config, f, indent=2)

            typer.echo(f"[OK] Removed claude-jsonl-mcp from {settings_path}")
            typer.echo("Restart Claude Desktop for changes to take effect.")
        else:
            typer.echo("[WARN] claude-jsonl-mcp not found in MCP servers - nothing to uninstall")

    except Exception as e:
        typer.echo(f"[ERROR] Failed to uninstall: {e}", err=True)
        raise typer.Exit(1)
