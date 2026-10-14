#!/usr/bin/env python3
# [TEMPLATE:FILE id=01KR6N6EE2HQAM9PFWQR15HY2S]
"""Configure Claude Code CLI with MCP server entry.

This script manages the ~/.claude.json configuration file to add, update,
or remove MCP server entries for HTTP daemon connections. Also
registers/deregisters the server in the port discovery manifest
(~/.claude/mcp-daemons.json) for automatic port remapping.

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.

Usage:
    configure_claude_code.py --port <port>       # Add/update MCP server entry
    configure_claude_code.py --show            # Show current config
    configure_claude_code.py --remove          # Remove MCP server entry
    configure_claude_code.py --desktop --port  # Configure Claude Desktop instead
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def _load_template_values():
    """The adopter's values module, loaded BY PATH (src/<pkg>/template_values.py).

    Scripts stay stdlib-only and never import the package; the values module has no
    package imports of its own, so executing it by path is safe before anything is
    installed."""
    import importlib.util
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    hits = sorted(set(root.glob("src/*/template_values.py")) | set(root.glob("*/src/template_values.py")))
    if len(hits) != 1:
        raise SystemExit(f"[ERROR] expected exactly one template_values.py under {root}, found {len(hits)}")
    spec = importlib.util.spec_from_file_location("template_values", hits[0])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_TEMPLATE_VALUES = _load_template_values()
APP_NAME = _TEMPLATE_VALUES.APP_NAME
CONFIG_PATH = _TEMPLATE_VALUES.CONFIG_PATH
DEFAULT_PORT = _TEMPLATE_VALUES.DEFAULT_PORT

# Configuration - customize for your MCP server
# Platform config path for port discovery manifest (supports ~ and $VAR)
# Windows: $LOCALAPPDATA/APP_NAME/config/config.json
# macOS:   ~/Library/Preferences/APP_NAME/config.json
# Linux:   ~/.config/APP_NAME/config.json


def get_claude_cli_config_path() -> Path:
    """Get path to Claude Code CLI config file (~/.claude.json)."""
    return Path.home() / ".claude.json"


def _url_host(host: str) -> str:
    """The address to WRITE into an MCP config entry.

    A loopback literal becomes ``localhost`` so the entry reaches a daemon on
    either address family; a non-loopback host passes through untouched,
    because the ambiguity only exists for the local machine.

    Until 2026-09-21 the literal was written as configured, because whether
    Claude Code's own HTTP client walks address families was unestablished
    (#209, then #258): if it resolved ``localhost`` to one address, setups that
    worked could have stopped. Measured on Windows against a server bound to
    one family only, with a real MCP handshake as the success test::

        server ::1 only        url http://localhost:PORT/mcp  -> handshake from ::1
        server ::1 only        url http://127.0.0.1:PORT/mcp  -> nothing reached it
        server 127.0.0.1 only  url http://localhost:PORT/mcp  -> handshake from 127.0.0.1

    ``getaddrinfo('localhost')`` returns ``::1`` first on that machine, so the
    third case is the one that proves it: the first address was refused and the
    client still connected on the second. It walks.
    """
    return "localhost" if host in ("127.0.0.1", "::1") else host


def get_claude_desktop_config_path() -> Path:
    """Get platform-specific path to Claude Desktop config."""
    if sys.platform == "win32":
        return Path.home() / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json"
    elif sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    else:
        # Linux - XDG config
        xdg_config = Path.home() / ".config"
        return xdg_config / "Claude" / "claude_desktop_config.json"


def load_config(config_path: Path) -> dict[str, Any]:
    """Load existing config or return empty structure.

    JSON files are UTF-8 per RFC 8259. Pass encoding explicitly so the
    Windows default (cp1252) does not corrupt non-ASCII bytes from other
    MCP servers' config entries (e.g., Unicode characters in tool names
    or descriptions).
    """
    if config_path.exists():
        try:
            return json.loads(config_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            print(f"[WARN] Invalid JSON in {config_path}, starting fresh")
            return {}
    return {}


def save_config(config_path: Path, config: dict[str, Any]) -> None:
    """Save config with proper formatting (UTF-8 per RFC 8259)."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")


def add_mcp_server(
    config_path: Path,
    port: int,
    host: str = "127.0.0.1",
    server_name: str | None = None,
) -> dict[str, Any]:
    """Add or update MCP server entry in config.

    Args:
        config_path: Path to config file.
        port: Server port.
        host: Server host (default: 127.0.0.1).
        server_name: Server name in config (default: APP_NAME).

    Returns:
        Updated config dict.
    """
    config = load_config(config_path)
    server_name = server_name or APP_NAME

    # Ensure mcpServers section exists
    if "mcpServers" not in config:
        config["mcpServers"] = {}

    # Add/update server entry for HTTP transport.
    # A loopback literal becomes the `localhost` sentinel so the entry reaches a
    # daemon on either address family: Claude Code's HTTP client walks them
    # (measured 2026-09-21, #258). A non-loopback host passes through untouched.
    config["mcpServers"][server_name] = {
        "type": "http",
        "url": f"http://{_url_host(host)}:{port}/mcp",
    }

    save_config(config_path, config)
    return config


def remove_mcp_server(
    config_path: Path,
    server_name: str | None = None,
) -> dict[str, Any]:
    """Remove MCP server entry from config.

    Args:
        config_path: Path to config file.
        server_name: Server name to remove (default: APP_NAME).

    Returns:
        Updated config dict.
    """
    config = load_config(config_path)
    server_name = server_name or APP_NAME

    if "mcpServers" in config and server_name in config["mcpServers"]:
        del config["mcpServers"][server_name]
        # Clean up empty mcpServers section
        if not config["mcpServers"]:
            del config["mcpServers"]
        save_config(config_path, config)
        print(f"[OK] Removed {server_name} from {config_path}")
    else:
        print(f"[INFO] {server_name} not found in {config_path}")

    return config


def get_manifest_path() -> Path:
    """Get path to MCP daemons manifest (~/.claude/mcp-daemons.json)."""
    return Path.home() / ".claude" / "mcp-daemons.json"


def register_in_manifest(
    name: str,
    config_path_pattern: str,
    default_port: int,
    host: str = "127.0.0.1",
    url_path: str = "/mcp",
    manifest_path: Path | None = None,
) -> None:
    """Register daemon MCP server in the port discovery manifest.

    Creates or updates the manifest file used by the SessionStart hook
    to auto-discover ports on session start.

    Args:
        name: Server name (must match mcpServers key in ~/.claude.json).
        config_path_pattern: Path to daemon config.json (supports ~ and $VAR).
        default_port: Fallback port if config is unreadable.
        host: Host address (default: 127.0.0.1).
        url_path: MCP endpoint path (default: /mcp).
        manifest_path: Override manifest location (default: ~/.claude/mcp-daemons.json).
    """
    if manifest_path is None:
        manifest_path = get_manifest_path()

    # Load or create manifest
    manifest: dict[str, Any] = {"$schema": "mcp-daemons-manifest-v1", "servers": []}
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass

    # Build entry
    entry = {
        "name": name,
        "configPath": config_path_pattern,
        "defaultPort": default_port,
        "host": host,
        "urlPath": url_path,
        "type": "http",
    }

    # Replace existing entry with same name, or append
    servers = manifest.get("servers", [])
    servers = [s for s in servers if s.get("name") != name]
    servers.append(entry)
    manifest["servers"] = servers

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"[OK] Registered {name} in port discovery manifest: {manifest_path}")


def deregister_from_manifest(
    name: str,
    manifest_path: Path | None = None,
) -> None:
    """Remove daemon MCP server from the port discovery manifest.

    Args:
        name: Server name to remove.
        manifest_path: Override manifest location (default: ~/.claude/mcp-daemons.json).
    """
    if manifest_path is None:
        manifest_path = get_manifest_path()

    if not manifest_path.exists():
        return

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return

    servers = manifest.get("servers", [])
    original_count = len(servers)
    servers = [s for s in servers if s.get("name") != name]
    manifest["servers"] = servers

    if len(servers) < original_count:
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(f"[OK] Deregistered {name} from port discovery manifest")
    else:
        print(f"[INFO] {name} not found in port discovery manifest")


def show_config(config_path: Path) -> None:
    """Display current config file contents."""
    if not config_path.exists():
        print(f"[INFO] Config file does not exist: {config_path}")
        return

    config = load_config(config_path)
    print(f"Config: {config_path}")
    print("-" * 40)

    if "mcpServers" in config:
        print("MCP Servers:")
        for name, entry in config["mcpServers"].items():
            server_type = entry.get("type", "unknown")
            if server_type in ("http", "streamable-http"):
                url = entry.get("url", "N/A")
                print(f"  {name}: {server_type} -> {url}")
            else:
                cmd = entry.get("command", "N/A")
                print(f"  {name}: {server_type} -> {cmd}")
    else:
        print("No MCP servers configured")

    print("-" * 40)


def main() -> int:
    """CLI entry point."""
    import argparse

    parser = argparse.ArgumentParser(
        description=f"Configure Claude Code CLI for {APP_NAME} MCP server"
    )
    parser.add_argument(
        "--port", "-p",
        type=int,
        default=DEFAULT_PORT,
        help=f"Server port (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Server host (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--name",
        default=APP_NAME,
        help=f"Server name in config (default: {APP_NAME})",
    )
    parser.add_argument(
        "--show", "-s",
        action="store_true",
        help="Show current configuration",
    )
    parser.add_argument(
        "--remove", "-r",
        action="store_true",
        help="Remove MCP server entry",
    )
    parser.add_argument(
        "--desktop", "-d",
        action="store_true",
        help="Configure Claude Desktop instead of CLI",
    )

    args = parser.parse_args()

    # Select config file
    if args.desktop:
        config_path = get_claude_desktop_config_path()
        target_name = "Claude Desktop"
    else:
        config_path = get_claude_cli_config_path()
        target_name = "Claude Code CLI"

    # Execute action
    if args.show:
        show_config(config_path)
        return 0

    if args.remove:
        remove_mcp_server(config_path, args.name)
        # Also deregister from port discovery manifest
        if not args.desktop:
            deregister_from_manifest(args.name)
        return 0

    # Default action: add/update
    try:
        add_mcp_server(
            config_path,
            port=args.port,
            host=args.host,
            server_name=args.name,
        )
        print(f"[OK] {target_name} configured: {config_path}")
        print(f"     Server: {args.name}")
        print(f"     URL: http://{_url_host(args.host)}:{args.port}/mcp")

        # Register in port discovery manifest (CLI only, not Desktop)
        if not args.desktop and CONFIG_PATH:
            register_in_manifest(
                name=args.name,
                config_path_pattern=CONFIG_PATH,
                default_port=DEFAULT_PORT,
                host=args.host,
            )

        return 0
    except Exception as e:
        print(f"[ERROR] Failed to configure: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
