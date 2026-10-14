"""Tests for scripts/port_discovery.py (AC-10.14, AC-10.15)."""
from __future__ import annotations

import ast
import json
from pathlib import Path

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




class TestPortDiscoveryDryRun:
    """Test --dry-run flag does not modify files (AC-10.15)."""



class TestPortDiscoveryJsonOutput:
    """Test --json flag output (AC-10.15)."""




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




class TestPortDiscoveryAtomicWrite:
    """Test atomic write to ~/.claude.json (AC-10.14)."""



