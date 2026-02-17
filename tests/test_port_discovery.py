"""Tests for scripts/port_discovery.py (AC-10.14, AC-10.15)."""
from __future__ import annotations

import ast
import json
import socket
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).parent.parent
PORT_DISCOVERY = PROJECT_ROOT / "scripts" / "port_discovery.py"


class TestPortDiscoveryExists:
    """Basic existence and syntax checks."""

    def test_port_discovery_py_exists(self):
        """Test that port_discovery.py exists."""
        assert PORT_DISCOVERY.exists()

    def test_port_discovery_py_valid_syntax(self):
        """Test that port_discovery.py has valid Python syntax."""
        content = PORT_DISCOVERY.read_text(encoding="utf-8")
        ast.parse(content)

    def test_port_discovery_py_uses_only_stdlib(self):
        """Test that port_discovery.py imports only stdlib modules."""
        content = PORT_DISCOVERY.read_text(encoding="utf-8")
        tree = ast.parse(content)

        stdlib_modules = {
            "argparse", "json", "os", "socket", "sys", "tempfile",
            "pathlib", "typing", "__future__",
        }

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    module = alias.name.split(".")[0]
                    assert module in stdlib_modules, f"Non-stdlib import: {alias.name}"
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    module = node.module.split(".")[0]
                    assert module in stdlib_modules, f"Non-stdlib import: {node.module}"

    def test_port_discovery_py_has_main(self):
        """Test that port_discovery.py has a main() function."""
        content = PORT_DISCOVERY.read_text(encoding="utf-8")
        assert "def main(" in content
        assert 'if __name__ == "__main__"' in content


class TestPortDiscoverySilentExit:
    """Test silent exit when manifest not found (AC-10.15)."""

    def test_exits_zero_when_manifest_missing(self, tmp_path):
        """Test silent exit 0 when manifest file does not exist."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("port_discovery", PORT_DISCOVERY)
        assert spec is not None
        pd = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(pd)  # type: ignore[union-attr]

        missing = tmp_path / "nonexistent.json"
        result = pd.discover_ports(manifest_path=missing)
        assert result == 0

    def test_silent_no_output_when_manifest_missing(self, tmp_path, capsys):
        """Test no error output when manifest is missing."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("port_discovery", PORT_DISCOVERY)
        assert spec is not None
        pd = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(pd)  # type: ignore[union-attr]

        missing = tmp_path / "nonexistent.json"
        pd.discover_ports(manifest_path=missing)
        captured = capsys.readouterr()
        assert captured.err == ""


class TestPortDiscoveryDryRun:
    """Test --dry-run flag does not modify files (AC-10.15)."""

    def test_dry_run_does_not_write_claude_config(self, tmp_path):
        """Test that --dry-run does not modify ~/.claude.json."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("port_discovery", PORT_DISCOVERY)
        assert spec is not None
        pd = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(pd)  # type: ignore[union-attr]

        # Create a manifest with a server
        manifest_path = tmp_path / "mcp-daemons.json"
        manifest_path.write_text(
            json.dumps({"test-server": {"defaultPort": 9999, "host": "127.0.0.1", "urlPath": "/sse"}}),
            encoding="utf-8",
        )

        claude_config_path = tmp_path / ".claude.json"
        original_content = json.dumps({"mcpServers": {}})
        claude_config_path.write_text(original_content, encoding="utf-8")

        # Mock TCP check to say server is responsive
        with patch.object(pd, "_tcp_check", return_value=True):
            pd.discover_ports(
                manifest_path=manifest_path,
                claude_config_path=claude_config_path,
                dry_run=True,
            )

        # File should not be modified
        assert claude_config_path.read_text(encoding="utf-8") == original_content


class TestPortDiscoveryJsonOutput:
    """Test --json flag output (AC-10.15)."""

    def test_json_output_valid_json(self, tmp_path, capsys):
        """Test that --json flag produces valid JSON output."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("port_discovery", PORT_DISCOVERY)
        assert spec is not None
        pd = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(pd)  # type: ignore[union-attr]

        manifest_path = tmp_path / "mcp-daemons.json"
        manifest_path.write_text(
            json.dumps({"test-server": {"defaultPort": 9999, "host": "127.0.0.1", "urlPath": "/sse"}}),
            encoding="utf-8",
        )

        with patch.object(pd, "_tcp_check", return_value=False):
            pd.discover_ports(
                manifest_path=manifest_path,
                output_json=True,
            )

        captured = capsys.readouterr()
        output = json.loads(captured.out)
        assert "discovered" in output
        assert "updated" in output
        assert "skipped" in output

    def test_json_output_when_manifest_missing(self, tmp_path, capsys):
        """Test JSON output format when manifest is missing."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("port_discovery", PORT_DISCOVERY)
        assert spec is not None
        pd = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(pd)  # type: ignore[union-attr]

        missing = tmp_path / "nonexistent.json"
        pd.discover_ports(manifest_path=missing, output_json=True)

        captured = capsys.readouterr()
        output = json.loads(captured.out)
        assert output == {"discovered": [], "updated": [], "skipped": []}


class TestPortDiscoveryManifestFlag:
    """Test --manifest flag overrides path (AC-10.15)."""

    def test_manifest_flag_uses_custom_path(self, tmp_path):
        """Test that custom manifest path is used instead of default."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("port_discovery", PORT_DISCOVERY)
        assert spec is not None
        pd = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(pd)  # type: ignore[union-attr]

        # Custom manifest at non-default path
        custom_manifest = tmp_path / "custom" / "manifest.json"
        custom_manifest.parent.mkdir(parents=True)
        custom_manifest.write_text(
            json.dumps({"my-server": {"defaultPort": 7777, "host": "127.0.0.1", "urlPath": "/sse"}}),
            encoding="utf-8",
        )

        loaded = pd.load_manifest(custom_manifest)
        assert "my-server" in loaded
        assert loaded["my-server"]["defaultPort"] == 7777


class TestPortDiscoveryTcpCheck:
    """Test TCP socket check integration."""

    def test_tcp_check_returns_false_for_closed_port(self):
        """Test that _tcp_check returns False for a port with no listener."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("port_discovery", PORT_DISCOVERY)
        assert spec is not None
        pd = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(pd)  # type: ignore[union-attr]

        # Port 1 is almost never open
        result = pd._tcp_check("127.0.0.1", 1, timeout=0.5)
        assert result is False

    def test_tcp_check_returns_true_for_open_port(self):
        """Test that _tcp_check returns True when server is listening."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("port_discovery", PORT_DISCOVERY)
        assert spec is not None
        pd = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(pd)  # type: ignore[union-attr]

        # Start a temporary listener
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
            srv.bind(("127.0.0.1", 0))
            srv.listen(1)
            port = srv.getsockname()[1]
            result = pd._tcp_check("127.0.0.1", port, timeout=1.0)
        assert result is True


class TestPortDiscoveryAtomicWrite:
    """Test atomic write to ~/.claude.json (AC-10.14)."""

    def test_atomic_write_creates_file(self, tmp_path):
        """Test that atomic_write creates the file."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("port_discovery", PORT_DISCOVERY)
        assert spec is not None
        pd = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(pd)  # type: ignore[union-attr]

        target = tmp_path / "output.json"
        pd.atomic_write(target, '{"key": "value"}')

        assert target.exists()
        assert json.loads(target.read_text(encoding="utf-8")) == {"key": "value"}

    def test_responsive_server_updates_claude_config(self, tmp_path):
        """Test that a responsive server's URL is written to ~/.claude.json."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("port_discovery", PORT_DISCOVERY)
        assert spec is not None
        pd = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(pd)  # type: ignore[union-attr]

        manifest_path = tmp_path / "mcp-daemons.json"
        manifest_path.write_text(
            json.dumps({"my-mcp": {"defaultPort": 8422, "host": "127.0.0.1", "urlPath": "/sse"}}),
            encoding="utf-8",
        )
        claude_config_path = tmp_path / ".claude.json"
        claude_config_path.write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")

        with patch.object(pd, "_tcp_check", return_value=True):
            pd.discover_ports(
                manifest_path=manifest_path,
                claude_config_path=claude_config_path,
            )

        config = json.loads(claude_config_path.read_text(encoding="utf-8"))
        assert "my-mcp" in config.get("mcpServers", {})
        assert config["mcpServers"]["my-mcp"]["url"] == "http://127.0.0.1:8422/sse"

    def test_default_port_from_manifest_used_as_fallback(self, tmp_path):
        """Test that defaultPort from manifest is used when port not in config."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("port_discovery", PORT_DISCOVERY)
        assert spec is not None
        pd = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(pd)  # type: ignore[union-attr]

        # Manifest only specifies defaultPort
        manifest_path = tmp_path / "mcp-daemons.json"
        manifest_path.write_text(
            json.dumps({"svc": {"defaultPort": 9876, "host": "127.0.0.1", "urlPath": "/sse"}}),
            encoding="utf-8",
        )
        claude_config_path = tmp_path / ".claude.json"
        claude_config_path.write_text(json.dumps({}), encoding="utf-8")

        with patch.object(pd, "_tcp_check", return_value=True):
            pd.discover_ports(
                manifest_path=manifest_path,
                claude_config_path=claude_config_path,
            )

        config = json.loads(claude_config_path.read_text(encoding="utf-8"))
        assert config["mcpServers"]["svc"]["url"] == "http://127.0.0.1:9876/sse"
