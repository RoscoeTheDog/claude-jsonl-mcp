#!/usr/bin/env python3
"""Configure Claude Code CLI to use claude-jsonl-mcp server.

This script adds the MCP server configuration to ~/.claude.json,
using the appropriate venv Python path for the current platform.

Usage:
    python configure_claude_code.py              # Auto-detect paths
    python configure_claude_code.py --venv PATH  # Use specific venv
    python configure_claude_code.py --remove     # Remove configuration
    python configure_claude_code.py --show       # Show current config
"""

import argparse
import json
import os
import sys
from pathlib import Path


# Configuration constants
APPNAME = "claude-jsonl-mcp"
PACKAGE_NAME = "claude_jsonl_mcp"
APP_NAME = "Claude JSONL MCP"
DEFAULT_PORT = 8422


def get_claude_config_path() -> Path:
    """Get the path to Claude Code CLI config file.

    Returns:
        Path to ~/.claude.json
    """
    return Path.home() / ".claude.json"


def get_default_venv_path() -> Path:
    """Get the default venv path based on platform.

    Returns:
        Path to the venv directory
    """
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", "")) / APP_NAME / "venv"
    elif sys.platform == "darwin":
        return Path.home() / ".local" / "share" / APPNAME / "venv"
    else:
        # Linux/Unix - XDG data directory
        xdg_data = os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))
        return Path(xdg_data) / APPNAME / "venv"


def get_venv_python(venv_path: Path) -> Path:
    """Get the Python executable path within a venv.

    Args:
        venv_path: Path to the virtual environment

    Returns:
        Path to the Python executable
    """
    if sys.platform == "win32":
        return venv_path / "Scripts" / "python.exe"
    else:
        return venv_path / "bin" / "python"


def validate_venv(venv_path: Path) -> bool:
    """Validate that a venv exists and has the package installed.

    Args:
        venv_path: Path to the virtual environment

    Returns:
        True if venv is valid
    """
    python_exe = get_venv_python(venv_path)

    if not python_exe.exists():
        print(f"[ERROR] Python not found at: {python_exe}")
        return False

    # Check if package is installed
    import subprocess
    result = subprocess.run(
        [str(python_exe), "-c", f"import {PACKAGE_NAME}"],
        capture_output=True
    )

    if result.returncode != 0:
        print(f"[ERROR] Package {PACKAGE_NAME} not installed in venv")
        return False

    return True


def load_claude_config() -> dict:
    """Load the Claude Code CLI config file.

    Returns:
        Config dictionary (empty dict if file doesn't exist)
    """
    config_path = get_claude_config_path()

    if not config_path.exists():
        return {}

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        print(f"[ERROR] Failed to parse {config_path}: {e}")
        sys.exit(1)


def save_claude_config(config: dict) -> None:
    """Save the Claude Code CLI config file.

    Args:
        config: Config dictionary to save
    """
    config_path = get_claude_config_path()

    # Create backup if file exists
    if config_path.exists():
        backup_path = config_path.with_suffix(".json.bak")
        import shutil
        shutil.copy2(config_path, backup_path)
        print(f"[OK] Backup created: {backup_path}")

    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)

    print(f"[OK] Config saved: {config_path}")


def create_mcp_server_config(port: int = DEFAULT_PORT) -> dict:
    """Create the MCP server configuration entry.

    The daemon service uses SSE (Server-Sent Events) transport over HTTP.
    The daemon manages the server lifecycle automatically.

    Args:
        port: Port number for the SSE endpoint (default: 8422)

    Returns:
        MCP server configuration dictionary
    """
    return {
        "type": "sse",
        "url": f"http://127.0.0.1:{port}/sse"
    }


def add_mcp_server(port: int = DEFAULT_PORT, venv_path: Path | None = None) -> None:
    """Add the MCP server to Claude Code CLI config.

    Args:
        port: Port number for the SSE endpoint
        venv_path: Optional path to virtual environment (for validation only)
    """
    # Validate venv if provided
    if venv_path is not None and not validate_venv(venv_path):
        print("\n[!] Please run the installer first to set up the virtual environment.")
        sys.exit(1)

    # Load existing config
    config = load_claude_config()

    # Ensure mcpServers section exists
    if "mcpServers" not in config:
        config["mcpServers"] = {}

    # Check if already configured
    if APPNAME in config["mcpServers"]:
        print(f"[!] {APPNAME} is already configured in Claude Code CLI")
        print("    Use --remove first to update the configuration")
        show_current_config()
        return

    # Add the MCP server config (SSE transport)
    config["mcpServers"][APPNAME] = create_mcp_server_config(port)

    # Save config
    save_claude_config(config)

    print(f"\n[OK] {APP_NAME} configured successfully!")
    print("\nConfiguration added:")
    print(json.dumps(config["mcpServers"][APPNAME], indent=2))
    print("\nNote: The daemon service must be running for the MCP server to be available.")
    print("Start the daemon with: claude-jsonl-mcp daemon start")
    print("\nRestart Claude Code CLI to activate the MCP server.")


def remove_mcp_server() -> None:
    """Remove the MCP server from Claude Code CLI config."""
    config = load_claude_config()

    if "mcpServers" not in config or APPNAME not in config["mcpServers"]:
        print(f"[!] {APPNAME} is not configured in Claude Code CLI")
        return

    # Remove the entry
    del config["mcpServers"][APPNAME]

    # Save config
    save_claude_config(config)

    print(f"[OK] {APP_NAME} removed from Claude Code CLI config")
    print("Restart Claude Code CLI to complete removal.")


def show_current_config() -> None:
    """Show the current MCP server configuration."""
    config = load_claude_config()

    if "mcpServers" not in config or APPNAME not in config["mcpServers"]:
        print(f"[!] {APPNAME} is not configured in Claude Code CLI")
        return

    print(f"\nCurrent {APPNAME} configuration:")
    print(json.dumps(config["mcpServers"][APPNAME], indent=2))


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description=f"Configure Claude Code CLI to use {APP_NAME}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s              # Add config with auto-detected venv
  %(prog)s --venv PATH  # Add config with specific venv path
  %(prog)s --remove     # Remove config
  %(prog)s --show       # Show current config
"""
    )

    parser.add_argument(
        "--venv",
        type=Path,
        help="Path to virtual environment (for validation only)"
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"Port for SSE endpoint (default: {DEFAULT_PORT})"
    )
    parser.add_argument(
        "--remove",
        action="store_true",
        help="Remove MCP server from Claude Code CLI config"
    )
    parser.add_argument(
        "--show",
        action="store_true",
        help="Show current MCP server configuration"
    )

    args = parser.parse_args()

    print(f"============================================")
    print(f"  {APP_NAME} - Claude Code CLI Configuration")
    print(f"============================================")
    print()

    if args.show:
        show_current_config()
    elif args.remove:
        remove_mcp_server()
    else:
        # Determine venv path for validation (optional)
        venv_path = args.venv if args.venv else get_default_venv_path()
        print(f"SSE endpoint: http://127.0.0.1:{args.port}/sse")
        if venv_path.exists():
            print(f"Venv found: {venv_path}")
        print()
        add_mcp_server(port=args.port, venv_path=venv_path if venv_path.exists() else None)


if __name__ == "__main__":
    main()
