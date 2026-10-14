#!/usr/bin/env python3
# [TEMPLATE:FILE id=01KR6N6EEC8TMX6AYS10SP0VPX]
"""MCP daemon port discovery and Claude Code CLI config remapping.

Reads a manifest of daemon MCP servers, discovers their actual ports
from each daemon's config.json, verifies TCP connectivity, and updates
~/.claude.json with the correct port for each server.

Designed to be called from a SessionStart hook so ports are resolved
BEFORE Claude Code attempts MCP server connections.

Usage:
    port_discovery.py                          # Use default manifest path
    port_discovery.py --manifest /path/to.json # Explicit manifest
    port_discovery.py --dry-run                # Show changes without writing
    port_discovery.py --json                   # JSON output (for hook stdout)
    port_discovery.py --timeout 3.0            # TCP check timeout per server
"""
from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
from pathlib import Path
from typing import Any


def get_default_manifest_path() -> Path:
    """Get default manifest path (~/.claude/mcp-daemons.json)."""
    return Path.home() / ".claude" / "mcp-daemons.json"


def get_claude_cli_config_path() -> Path:
    """Get path to Claude Code CLI config file (~/.claude.json)."""
    return Path.home() / ".claude.json"


def _probe_host(host: str) -> str:
    """The address to PROBE for a loopback daemon.

    A daemon listening on ``::1`` only is invisible to an ``AF_INET`` socket,
    so the previous shape reported a running service as down. ``localhost``
    lets ``getaddrinfo`` offer both families and ``create_connection`` try each
    in turn. A non-loopback host is passed through untouched -- the ambiguity
    only exists for the local machine.

    A port-AVAILABILITY check must NOT use this: a ``::1`` listener does not
    block a ``127.0.0.1`` bind, so widening it would report a bindable port as
    taken -- the opposite defect.
    """
    return "localhost" if host in ("127.0.0.1", "::1") else host


def _url_host(host: str) -> str:
    """The address to WRITE into Claude Code's MCP config.

    Same mapping as ``_probe_host``, different question, and it stayed a
    separate question until it was measured. Until 2026-09-21 the recorded URL
    was left as the configured literal because whether Claude Code's own HTTP
    client walks address families was unestablished (#209, then #258).

    Measured on Windows against a server bound to one family only, with a real
    MCP handshake as the success test::

        server ::1 only        url http://localhost:PORT/mcp  -> handshake from ::1
        server ::1 only        url http://127.0.0.1:PORT/mcp  -> nothing reached it
        server 127.0.0.1 only  url http://localhost:PORT/mcp  -> handshake from 127.0.0.1

    ``getaddrinfo('localhost')`` returns ``::1`` first on that machine, so the
    third case is the one that proves it: the first address was refused and the
    client still connected on the second. It walks.
    """
    return _probe_host(host)


def is_port_listening(host: str, port: int, timeout: float = 2.0) -> bool:
    """Check if a TCP port is accepting connections.

    Args:
        host: Host address to check.
        port: Port number to check.
        timeout: Connection timeout in seconds.

    Returns:
        True if something is listening on the port.
    """
    try:
        with socket.create_connection((_probe_host(host), port), timeout=timeout):
            return True
    except OSError:
        return False


def load_manifest(manifest_path: Path) -> dict[str, Any]:
    """Load the MCP daemons manifest file.

    Args:
        manifest_path: Path to mcp-daemons.json.

    Returns:
        Parsed manifest dict with 'servers' list.

    Raises:
        FileNotFoundError: If manifest does not exist.
        json.JSONDecodeError: If manifest is invalid JSON.
    """
    if not manifest_path.exists():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def resolve_config_path(config_path_str: str) -> Path:
    """Resolve a config path, expanding ~ and environment variables.

    Args:
        config_path_str: Raw path string from manifest (may contain ~ or $VAR).

    Returns:
        Resolved absolute Path.
    """
    expanded = os.path.expandvars(os.path.expanduser(config_path_str))
    return Path(expanded)


def discover_port(server: dict[str, Any], timeout: float = 2.0) -> dict[str, Any]:
    """Discover the actual port for a single daemon MCP server.

    Reads the daemon's config.json to find the configured port, then
    verifies TCP connectivity.

    Args:
        server: Server entry from manifest with keys:
            - name: Server name in Claude Code config
            - configPath: Path to daemon's config.json
            - defaultPort: Fallback port if config unreadable
            - host: (optional) Host address, defaults to 127.0.0.1
            - urlPath: (optional) MCP endpoint path, defaults to /mcp
        timeout: TCP connect timeout in seconds.

    Returns:
        Dict with discovery results:
            - name: Server name
            - port: Discovered or default port
            - host: Host address
            - listening: Whether port is accepting connections
            - source: 'config' | 'default' (where port came from)
            - error: Error message if any, else None
    """
    name = server["name"]
    default_port = server["defaultPort"]
    host = server.get("host", "127.0.0.1")
    config_path_str = server.get("configPath", "")

    result = {
        "name": name,
        "port": default_port,
        "host": host,
        "listening": False,
        "source": "default",
        "error": None,
    }

    # Try reading daemon config.json
    if config_path_str:
        config_path = resolve_config_path(config_path_str)
        if config_path.exists():
            try:
                raw = json.loads(config_path.read_text(encoding="utf-8"))
                daemon_section = raw.get("daemon", {})
                config_port = daemon_section.get("port")
                if config_port is not None and isinstance(config_port, int):
                    result["port"] = config_port
                    result["source"] = "config"
            except (json.JSONDecodeError, OSError) as e:
                result["error"] = f"Config read error: {e}"
        else:
            result["error"] = f"Config not found: {config_path}"

    # Verify TCP connectivity
    result["listening"] = is_port_listening(host, result["port"], timeout)

    return result


def update_claude_config(
    config_path: Path,
    discoveries: list[dict[str, Any]],
    manifest_servers: list[dict[str, Any]],
) -> dict[str, list[str]]:
    """Update ~/.claude.json with discovered ports.

    Only updates servers that are listening. Preserves all other config
    entries (non-daemon MCP servers, other settings).

    Args:
        config_path: Path to ~/.claude.json.
        discoveries: List of discovery results from discover_port().
        manifest_servers: Original server entries from manifest.

    Returns:
        Dict with 'updated' and 'skipped' server name lists.
    """
    # Load existing config
    config: dict[str, Any] = {}
    if config_path.exists():
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            config = {}

    if "mcpServers" not in config:
        config["mcpServers"] = {}

    changes = {"updated": [], "skipped": [], "unchanged": []}

    # Build lookup for manifest servers
    server_lookup = {s["name"]: s for s in manifest_servers}

    for disc in discoveries:
        name = disc["name"]
        srv = server_lookup.get(name, {})
        host = disc["host"]
        port = disc["port"]
        url_path = srv.get("urlPath", "/mcp")
        server_type = srv.get("type", "http")
        new_url = f"http://{_url_host(host)}:{port}{url_path}"

        if not disc["listening"]:
            changes["skipped"].append(name)
            continue

        # Check if update is needed
        existing = config["mcpServers"].get(name, {})
        existing_url = existing.get("url", "")

        if existing_url == new_url:
            changes["unchanged"].append(name)
            continue

        # Update entry
        config["mcpServers"][name] = {
            "type": server_type,
            "url": new_url,
        }
        changes["updated"].append(name)

    # Atomic write (temp file + rename)
    if changes["updated"]:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(
            dir=str(config_path.parent),
            prefix=".claude_",
            suffix=".json.tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(config, f, indent=2)
                f.write("\n")
            # On Windows, need to remove target first for rename
            if sys.platform == "win32" and config_path.exists():
                config_path.unlink()
            Path(tmp_path).rename(config_path)
        except Exception:
            # Clean up temp file on failure
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    return changes


def run_discovery(
    manifest_path: Path | None = None,
    dry_run: bool = False,
    timeout: float = 2.0,
    json_output: bool = False,
) -> int:
    """Run the full port discovery and config update workflow.

    Args:
        manifest_path: Path to manifest file (None = default).
        dry_run: If True, report changes without writing.
        timeout: TCP connect timeout per server.
        json_output: If True, output JSON (for hook consumption).

    Returns:
        Exit code: 0 = success, 1 = error, 2 = no manifest.
    """
    if manifest_path is None:
        manifest_path = get_default_manifest_path()

    # Load manifest
    if not manifest_path.exists():
        if json_output:
            print(json.dumps({"status": "no_manifest", "path": str(manifest_path)}))
        else:
            print(f"MCP_PORT_DISCOVERY=skipped (no manifest: {manifest_path})",
                  file=sys.stderr)
        return 2

    try:
        manifest = load_manifest(manifest_path)
    except (json.JSONDecodeError, OSError) as e:
        if json_output:
            print(json.dumps({"status": "manifest_error", "error": str(e)}))
        else:
            print(f"MCP_PORT_DISCOVERY=error ({e})", file=sys.stderr)
        return 1

    servers = manifest.get("servers", [])
    if not servers:
        if json_output:
            print(json.dumps({"status": "no_servers"}))
        else:
            print("MCP_PORT_DISCOVERY=skipped (no servers in manifest)",
                  file=sys.stderr)
        return 0

    # Discover ports for all servers
    discoveries = []
    for srv in servers:
        disc = discover_port(srv, timeout=timeout)
        discoveries.append(disc)

    # Update config (or dry-run)
    config_path = get_claude_cli_config_path()

    if dry_run:
        changes = {"updated": [], "skipped": [], "unchanged": []}
        for disc in discoveries:
            if disc["listening"]:
                changes["updated"].append(disc["name"])
            else:
                changes["skipped"].append(disc["name"])
    else:
        changes = update_claude_config(config_path, discoveries, servers)

    # Output results
    if json_output:
        output = {
            "status": "ok",
            "discoveries": discoveries,
            "changes": changes,
        }
        print(json.dumps(output))
    else:
        # Human-readable output for hook stdout injection
        for disc in discoveries:
            status = "ok" if disc["listening"] else "down"
            src = disc["source"]
            print(f"MCP_DAEMON_{disc['name'].upper().replace('-', '_')}"
                  f"={disc['port']}:{status}:{src}")

        updated = changes.get("updated", [])
        skipped = changes.get("skipped", [])
        unchanged = changes.get("unchanged", [])

        if updated:
            print(f"MCP_PORT_DISCOVERY=updated:{','.join(updated)}")
        elif unchanged and not skipped:
            print("MCP_PORT_DISCOVERY=ok (all ports current)")
        elif skipped:
            print(f"MCP_PORT_DISCOVERY=partial (down:{','.join(skipped)})")
        else:
            print("MCP_PORT_DISCOVERY=ok")

    return 0


def main() -> int:
    """CLI entry point."""
    import argparse

    parser = argparse.ArgumentParser(
        description="MCP daemon port discovery and Claude Code config remapping"
    )
    parser.add_argument(
        "--manifest", "-m",
        type=Path,
        default=None,
        help="Path to mcp-daemons.json manifest (default: ~/.claude/mcp-daemons.json)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would change without writing",
    )
    parser.add_argument(
        "--json",
        dest="json_output",
        action="store_true",
        help="JSON output mode (for programmatic consumption)",
    )
    parser.add_argument(
        "--timeout", "-t",
        type=float,
        default=2.0,
        help="TCP connect timeout per server in seconds (default: 2.0)",
    )

    args = parser.parse_args()

    return run_discovery(
        manifest_path=args.manifest,
        dry_run=args.dry_run,
        timeout=args.timeout,
        json_output=args.json_output,
    )


if __name__ == "__main__":
    sys.exit(main())
