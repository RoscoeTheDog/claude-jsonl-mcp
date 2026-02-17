#!/usr/bin/env python3
"""Claude JSONL MCP Port Discovery - Vanilla Python (stdlib only).

Reads ~/.claude/mcp-daemons.json, TCP-checks each server's port, and
atomically updates ~/.claude.json mcpServers section with the correct
SSE URL for responsive servers.

Usage:
    python port_discovery.py [options]

Options:
    --dry-run           Print what would change without writing
    --json              Output results as JSON
    --manifest PATH     Override manifest file location

Exit codes:
    0 - Success (even if no servers found or manifest missing)
    1 - Unexpected error
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import tempfile
from pathlib import Path
from typing import Optional


# ============================================================
# Constants
# ============================================================
DEFAULT_MANIFEST_PATH = Path.home() / ".claude" / "mcp-daemons.json"
DEFAULT_CLAUDE_CONFIG_PATH = Path.home() / ".claude.json"
TCP_TIMEOUT = 2.0  # seconds


# ============================================================
# Port discovery logic
# ============================================================

def _tcp_check(host: str, port: int, timeout: float = TCP_TIMEOUT) -> bool:
    """Return True if a TCP connection to host:port succeeds."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (OSError, ConnectionRefusedError, TimeoutError):
        return False


def load_manifest(manifest_path: Path) -> dict:
    """Load the MCP daemons manifest. Returns empty dict if not found."""
    if not manifest_path.exists():
        return {}
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def load_claude_config(config_path: Path) -> dict:
    """Load ~/.claude.json. Returns empty dict if not found."""
    if not config_path.exists():
        return {}
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def atomic_write(path: Path, content: str) -> None:
    """Write content to path atomically via a temp file + rename."""
    dir_ = path.parent
    dir_.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=str(dir_), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        os.replace(tmp_path, str(path))
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def discover_ports(
    manifest_path: Optional[Path] = None,
    claude_config_path: Optional[Path] = None,
    dry_run: bool = False,
    output_json: bool = False,
) -> int:
    """Run port discovery.

    Returns:
        Exit code (0 for success, 1 for error)
    """
    if manifest_path is None:
        manifest_path = DEFAULT_MANIFEST_PATH
    if claude_config_path is None:
        claude_config_path = DEFAULT_CLAUDE_CONFIG_PATH

    manifest = load_manifest(manifest_path)
    if not manifest:
        # Silently exit 0 when manifest not found or empty
        if output_json:
            print(json.dumps({"discovered": [], "updated": [], "skipped": []}))
        return 0

    claude_config = load_claude_config(claude_config_path)
    mcp_servers = claude_config.get("mcpServers", {})

    results: list[dict] = []
    updated: list[str] = []
    skipped: list[str] = []

    for name, entry in manifest.items():
        host = entry.get("host", "127.0.0.1")
        port = entry.get("defaultPort", 8422)
        url_path = entry.get("urlPath", "/sse")

        responsive = _tcp_check(host, port)
        sse_url = f"http://{host}:{port}{url_path}"

        result = {
            "name": name,
            "host": host,
            "port": port,
            "responsive": responsive,
            "url": sse_url,
        }

        if responsive:
            existing = mcp_servers.get(name, {})
            existing_url = existing.get("url", "") if isinstance(existing, dict) else ""
            if existing_url != sse_url:
                result["action"] = "update"
                updated.append(name)
                mcp_servers[name] = {"type": "sse", "url": sse_url}
            else:
                result["action"] = "no_change"
        else:
            result["action"] = "skip"
            skipped.append(name)

        results.append(result)

    if output_json:
        print(json.dumps({
            "discovered": results,
            "updated": updated,
            "skipped": skipped,
        }, indent=2))

    if updated and not dry_run:
        claude_config["mcpServers"] = mcp_servers
        atomic_write(claude_config_path, json.dumps(claude_config, indent=2))

    if not output_json and not dry_run:
        for r in results:
            action = r.get("action", "")
            if action == "update":
                print(f"[OK] Updated {r['name']}: {r['url']}")
            elif action == "no_change":
                print(f"[OK] {r['name']} already configured: {r['url']}")
            elif action == "skip":
                print(f"[WARN] {r['name']} not responsive on {r['host']}:{r['port']}")

    return 0


# ============================================================
# Entry point
# ============================================================

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Discover MCP daemon ports and update Claude Code config",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python port_discovery.py
  python port_discovery.py --dry-run
  python port_discovery.py --json
  python port_discovery.py --manifest /path/to/mcp-daemons.json
        """,
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would change without writing",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="output_json",
        help="Output results as JSON",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="Override manifest file location",
    )

    args = parser.parse_args()

    try:
        return discover_ports(
            manifest_path=args.manifest,
            dry_run=args.dry_run,
            output_json=args.output_json,
        )
    except Exception as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
