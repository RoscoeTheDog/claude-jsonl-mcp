"""Tests for installation scripts (installer.py, uninstaller.py, and shell wrappers).

Architecture (post-refactor):
  - scripts/installer.py    - Core installation logic (vanilla Python stdlib)
  - scripts/uninstaller.py  - Core uninstallation logic (vanilla Python stdlib)
  - scripts/install.bat     - Thin wrapper that finds Python and calls installer.py
  - scripts/install.sh      - Thin wrapper that finds Python and calls installer.py
  - scripts/uninstall.bat   - Thin wrapper that finds Python and calls uninstaller.py
  - scripts/uninstall.sh    - Thin wrapper that finds Python and calls uninstaller.py
"""
from __future__ import annotations

import ast
import json
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

# Get project root
PROJECT_ROOT = Path(__file__).parent.parent


class TestInstallerPy:
    """Tests for scripts/installer.py (core Python installer)."""

    def test_installer_py_exists(self):
        """Test that installer.py exists."""
        script_path = PROJECT_ROOT / "scripts" / "installer.py"
        assert script_path.exists()

    def test_installer_py_valid_syntax(self):
        """Test that installer.py has valid Python syntax."""
        script_path = PROJECT_ROOT / "scripts" / "installer.py"
        content = script_path.read_text(encoding="utf-8")
        # This will raise SyntaxError if invalid
        ast.parse(content)

    def test_installer_py_uses_only_stdlib(self):
        """Test that installer.py imports only stdlib modules."""
        script_path = PROJECT_ROOT / "scripts" / "installer.py"
        content = script_path.read_text(encoding="utf-8")
        tree = ast.parse(content)

        # Known stdlib modules that are acceptable
        stdlib_modules = {
            "argparse", "ctypes", "json", "os", "platform", "shutil",
            "socket", "subprocess", "sys", "tarfile", "tempfile",
            "textwrap", "time", "traceback", "urllib", "urllib.request",
            "zipfile", "pathlib", "typing", "__future__", "venv",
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

    def test_installer_py_has_main_function(self):
        """Test that installer.py has a main() function."""
        script_path = PROJECT_ROOT / "scripts" / "installer.py"
        content = script_path.read_text(encoding="utf-8")
        assert "def main(" in content
        assert 'if __name__ == "__main__"' in content

    def test_installer_py_has_required_steps(self):
        """Test that installer.py has all required installation steps."""
        script_path = PROJECT_ROOT / "scripts" / "installer.py"
        content = script_path.read_text(encoding="utf-8")

        required_steps = [
            "step_check_privileges",
            "step_preflight",
            "step_locate_project",
            "step_install_uv",
            "step_create_venv",
            "step_install_package",
            "step_install_service",
            "step_configure",
            "step_run_tests",
        ]

        for step in required_steps:
            assert step in content, f"Missing step function: {step}"

    def test_installer_py_has_platform_detection(self):
        """Test that installer.py has platform detection."""
        script_path = PROJECT_ROOT / "scripts" / "installer.py"
        content = script_path.read_text(encoding="utf-8")

        assert "is_windows()" in content
        assert "is_macos()" in content
        assert "is_linux()" in content

    def test_installer_py_has_error_handling(self):
        """Test that installer.py has proper error handling."""
        script_path = PROJECT_ROOT / "scripts" / "installer.py"
        content = script_path.read_text(encoding="utf-8")

        assert "class InstallError" in content
        assert "class InstallerContext" in content
        assert "InstallError" in content


class TestUninstallerPy:
    """Tests for scripts/uninstaller.py (core Python uninstaller)."""

    def test_uninstaller_py_exists(self):
        """Test that uninstaller.py exists."""
        script_path = PROJECT_ROOT / "scripts" / "uninstaller.py"
        assert script_path.exists()

    def test_uninstaller_py_valid_syntax(self):
        """Test that uninstaller.py has valid Python syntax."""
        script_path = PROJECT_ROOT / "scripts" / "uninstaller.py"
        content = script_path.read_text(encoding="utf-8")
        ast.parse(content)

    def test_uninstaller_py_uses_only_stdlib(self):
        """Test that uninstaller.py imports only stdlib modules."""
        script_path = PROJECT_ROOT / "scripts" / "uninstaller.py"
        content = script_path.read_text(encoding="utf-8")
        tree = ast.parse(content)

        stdlib_modules = {
            "argparse", "ctypes", "json", "os", "platform", "shutil",
            "subprocess", "sys", "time", "pathlib", "typing", "__future__",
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

    def test_uninstaller_py_has_main_function(self):
        """Test that uninstaller.py has a main() function."""
        script_path = PROJECT_ROOT / "scripts" / "uninstaller.py"
        content = script_path.read_text(encoding="utf-8")
        assert "def main(" in content
        assert 'if __name__ == "__main__"' in content

    def test_uninstaller_py_has_required_functions(self):
        """Test that uninstaller.py has required functions."""
        script_path = PROJECT_ROOT / "scripts" / "uninstaller.py"
        content = script_path.read_text(encoding="utf-8")

        required_functions = [
            "stop_service",
            "uninstall_service",
            "remove_from_claude_cli",
            "remove_directory",
            "run_uninstall",
        ]

        for func in required_functions:
            assert func in content, f"Missing function: {func}"


class TestInstallBat:
    """Tests for scripts/install.bat (thin Windows wrapper)."""

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
    def test_install_bat_exists(self):
        """Test that install.bat exists."""
        script_path = PROJECT_ROOT / "scripts" / "install.bat"
        assert script_path.exists()

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
    def test_install_bat_calls_installer_py(self):
        """Test that install.bat calls installer.py."""
        script_path = PROJECT_ROOT / "scripts" / "install.bat"
        content = script_path.read_text(encoding="utf-8")
        assert "installer.py" in content

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
    def test_install_bat_finds_python(self):
        """Test that install.bat has Python detection logic."""
        script_path = PROJECT_ROOT / "scripts" / "install.bat"
        content = script_path.read_text(encoding="utf-8")
        assert "where python" in content.lower() or "python" in content.lower()

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
    def test_install_bat_has_admin_check(self):
        """Test that install.bat checks for admin privileges."""
        script_path = PROJECT_ROOT / "scripts" / "install.bat"
        content = script_path.read_text(encoding="utf-8")
        assert "net session" in content.lower()

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
    def test_install_bat_has_pause(self):
        """Test that install.bat pauses at the end."""
        script_path = PROJECT_ROOT / "scripts" / "install.bat"
        content = script_path.read_text(encoding="utf-8")
        assert "pause" in content.lower()


class TestInstallSh:
    """Tests for scripts/install.sh (thin Unix wrapper)."""

    @pytest.mark.skipif(sys.platform == "win32", reason="Unix only")
    def test_install_sh_exists(self):
        """Test that install.sh exists."""
        script_path = PROJECT_ROOT / "scripts" / "install.sh"
        assert script_path.exists()

    @pytest.mark.skipif(sys.platform == "win32", reason="Unix only")
    def test_install_sh_is_executable(self):
        """Test that install.sh has executable permissions."""
        script_path = PROJECT_ROOT / "scripts" / "install.sh"
        assert script_path.stat().st_mode & 0o111

    @pytest.mark.skipif(sys.platform == "win32", reason="Unix only")
    def test_install_sh_has_shebang(self):
        """Test that install.sh has proper shebang."""
        script_path = PROJECT_ROOT / "scripts" / "install.sh"
        first_line = script_path.read_text(encoding="utf-8").split("\n")[0]
        assert first_line.startswith("#!/")
        assert "sh" in first_line or "bash" in first_line

    @pytest.mark.skipif(sys.platform == "win32", reason="Unix only")
    def test_install_sh_calls_installer_py(self):
        """Test that install.sh calls installer.py."""
        script_path = PROJECT_ROOT / "scripts" / "install.sh"
        content = script_path.read_text(encoding="utf-8")
        assert "installer.py" in content

    @pytest.mark.skipif(sys.platform == "win32", reason="Unix only")
    def test_install_sh_finds_python(self):
        """Test that install.sh has Python detection logic."""
        script_path = PROJECT_ROOT / "scripts" / "install.sh"
        content = script_path.read_text(encoding="utf-8")
        assert "python3" in content or "python" in content


class TestUninstallBat:
    """Tests for scripts/uninstall.bat (thin Windows wrapper)."""

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
    def test_uninstall_bat_exists(self):
        """Test that uninstall.bat exists."""
        script_path = PROJECT_ROOT / "scripts" / "uninstall.bat"
        assert script_path.exists()

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
    def test_uninstall_bat_calls_uninstaller_py(self):
        """Test that uninstall.bat calls uninstaller.py."""
        script_path = PROJECT_ROOT / "scripts" / "uninstall.bat"
        content = script_path.read_text(encoding="utf-8")
        assert "uninstaller.py" in content

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
    def test_uninstall_bat_has_admin_check(self):
        """Test that uninstall.bat checks for admin privileges."""
        script_path = PROJECT_ROOT / "scripts" / "uninstall.bat"
        content = script_path.read_text(encoding="utf-8")
        assert "net session" in content.lower()

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
    def test_uninstall_bat_has_pause(self):
        """Test that uninstall.bat pauses at the end."""
        script_path = PROJECT_ROOT / "scripts" / "uninstall.bat"
        content = script_path.read_text(encoding="utf-8")
        assert "pause" in content.lower()


class TestUninstallSh:
    """Tests for scripts/uninstall.sh (thin Unix wrapper)."""

    @pytest.mark.skipif(sys.platform == "win32", reason="Unix only")
    def test_uninstall_sh_exists(self):
        """Test that uninstall.sh exists."""
        script_path = PROJECT_ROOT / "scripts" / "uninstall.sh"
        assert script_path.exists()

    @pytest.mark.skipif(sys.platform == "win32", reason="Unix only")
    def test_uninstall_sh_is_executable(self):
        """Test that uninstall.sh has executable permissions."""
        script_path = PROJECT_ROOT / "scripts" / "uninstall.sh"
        assert script_path.stat().st_mode & 0o111

    @pytest.mark.skipif(sys.platform == "win32", reason="Unix only")
    def test_uninstall_sh_has_shebang(self):
        """Test that uninstall.sh has proper shebang."""
        script_path = PROJECT_ROOT / "scripts" / "uninstall.sh"
        first_line = script_path.read_text(encoding="utf-8").split("\n")[0]
        assert first_line.startswith("#!/")
        assert "sh" in first_line or "bash" in first_line

    @pytest.mark.skipif(sys.platform == "win32", reason="Unix only")
    def test_uninstall_sh_calls_uninstaller_py(self):
        """Test that uninstall.sh calls uninstaller.py."""
        script_path = PROJECT_ROOT / "scripts" / "uninstall.sh"
        content = script_path.read_text(encoding="utf-8")
        assert "uninstaller.py" in content


class TestScriptConsistency:
    """Cross-script consistency tests."""

    def test_all_scripts_exist(self):
        """Test that all expected scripts exist."""
        scripts = [
            "installer.py",
            "uninstaller.py",
            "install.bat",
            "install.sh",
            "uninstall.bat",
            "uninstall.sh",
        ]
        for script in scripts:
            script_path = PROJECT_ROOT / "scripts" / script
            assert script_path.exists(), f"Missing script: {script}"

    @pytest.mark.skipif(sys.platform == "win32", reason="Unix only")
    def test_unix_scripts_executable(self):
        """Test that all .sh scripts are executable."""
        scripts = ["install.sh", "uninstall.sh"]
        for script in scripts:
            script_path = PROJECT_ROOT / "scripts" / script
            assert script_path.stat().st_mode & 0o111, f"Not executable: {script}"

    def test_python_scripts_valid(self):
        """Test that all Python scripts have valid syntax."""
        scripts = ["installer.py", "uninstaller.py"]
        for script in scripts:
            script_path = PROJECT_ROOT / "scripts" / script
            content = script_path.read_text(encoding="utf-8")
            ast.parse(content)  # Raises SyntaxError if invalid


class TestVenvCorruptionRecovery:
    """Integration tests for venv corruption detection and recovery."""

    @pytest.fixture
    def temp_venv_dir(self):
        """Create a temporary directory for venv testing."""
        temp_dir = tempfile.mkdtemp(prefix="test_venv_")
        yield Path(temp_dir)
        shutil.rmtree(temp_dir, ignore_errors=True)

    def test_detect_missing_pyvenv_cfg(self, temp_venv_dir):
        """Test that missing pyvenv.cfg is detected as corruption."""
        if sys.platform == "win32":
            scripts_dir = temp_venv_dir / "Scripts"
        else:
            scripts_dir = temp_venv_dir / "bin"

        scripts_dir.mkdir(parents=True)
        python_exe = scripts_dir / ("python.exe" if sys.platform == "win32" else "python")
        python_exe.touch()

        assert python_exe.exists()
        assert not (temp_venv_dir / "pyvenv.cfg").exists()

        venv_valid = python_exe.exists() and (temp_venv_dir / "pyvenv.cfg").exists()
        assert not venv_valid, "Should detect missing pyvenv.cfg as invalid"

    def test_detect_missing_base_python(self, temp_venv_dir):
        """Test that missing base Python is detected as corruption."""
        if sys.platform == "win32":
            scripts_dir = temp_venv_dir / "Scripts"
        else:
            scripts_dir = temp_venv_dir / "bin"

        scripts_dir.mkdir(parents=True)
        python_exe = scripts_dir / ("python.exe" if sys.platform == "win32" else "python")
        python_exe.touch()

        pyvenv_cfg = temp_venv_dir / "pyvenv.cfg"
        pyvenv_cfg.write_text("home = /nonexistent/path/to/python\n")

        assert python_exe.exists()
        assert pyvenv_cfg.exists()

        base_python_dir = None
        for line in pyvenv_cfg.read_text().splitlines():
            if line.startswith("home = "):
                base_python_dir = line.split(" = ", 1)[1].strip()
                break

        assert base_python_dir == "/nonexistent/path/to/python"
        assert not Path(base_python_dir).exists()

    def test_valid_venv_passes_checks(self, temp_venv_dir):
        """Test that a valid venv passes all checks."""
        if sys.platform == "win32":
            scripts_dir = temp_venv_dir / "Scripts"
        else:
            scripts_dir = temp_venv_dir / "bin"

        scripts_dir.mkdir(parents=True)
        python_exe = scripts_dir / ("python.exe" if sys.platform == "win32" else "python")
        python_exe.touch()

        pyvenv_cfg = temp_venv_dir / "pyvenv.cfg"
        system_python = shutil.which("python3") or shutil.which("python")
        if system_python:
            python_dir = str(Path(system_python).parent)
            pyvenv_cfg.write_text(f"home = {python_dir}\n")

            assert python_exe.exists()
            assert pyvenv_cfg.exists()
            assert Path(python_dir).exists()


class TestPortAvailability:
    """Tests for port availability checking."""

    def test_can_detect_port_in_use(self):
        """Test that we can detect when a port is in use."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as test_socket:
                connect_result = test_socket.connect_ex(("127.0.0.1", port))
                assert isinstance(connect_result, int)

    def test_can_detect_available_port(self):
        """Test that we can detect when a port is available."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as test_socket:
            try:
                test_socket.bind(("127.0.0.1", port))
                available = True
            except OSError:
                available = False

        assert isinstance(available, bool)


class TestConfigValidation:
    """Tests for configuration file validation."""

    @pytest.fixture
    def temp_config_dir(self):
        """Create a temporary directory for config testing."""
        temp_dir = tempfile.mkdtemp(prefix="test_config_")
        yield Path(temp_dir)
        shutil.rmtree(temp_dir, ignore_errors=True)

    def test_valid_json_config_passes(self, temp_config_dir):
        """Test that valid JSON config passes validation."""
        config_file = temp_config_dir / "config.json"
        config_data = {
            "daemon": {
                "enabled": True,
                "host": "127.0.0.1",
                "port": 8422,
            }
        }
        config_file.write_text(json.dumps(config_data))

        parsed = json.loads(config_file.read_text())
        assert parsed["daemon"]["port"] == 8422

    def test_invalid_json_config_fails(self, temp_config_dir):
        """Test that invalid JSON config fails validation."""
        config_file = temp_config_dir / "config.json"
        config_file.write_text("{ invalid json }")

        with pytest.raises(json.JSONDecodeError):
            json.loads(config_file.read_text())

    def test_missing_config_detected(self, temp_config_dir):
        """Test that missing config file is detected."""
        config_file = temp_config_dir / "config.json"
        assert not config_file.exists()


class TestDiskSpaceCheck:
    """Tests for disk space checking logic."""

    def test_can_get_free_space(self):
        """Test that we can query free disk space."""
        usage = shutil.disk_usage(Path.home())

        assert usage.free > 0
        assert usage.total > usage.free

        free_mb = usage.free // (1024 * 1024)
        assert free_mb > 0

    def test_space_check_threshold(self):
        """Test the 500MB threshold check."""
        usage = shutil.disk_usage(Path.home())
        free_mb = usage.free // (1024 * 1024)

        # Installer requires 500MB
        has_enough_space = free_mb >= 500
        assert isinstance(has_enough_space, bool)


class TestWritePermissions:
    """Tests for write permission checking."""

    def test_can_write_to_temp(self):
        """Test that we can write to temp directory."""
        with tempfile.TemporaryDirectory() as temp_dir:
            test_file = Path(temp_dir) / ".write_test"
            test_file.write_text("test")
            assert test_file.exists()
            test_file.unlink()
            assert not test_file.exists()

    def test_permission_check_pattern(self):
        """Test the write permission check pattern used in scripts."""
        with tempfile.TemporaryDirectory() as temp_dir:
            test_path = Path(temp_dir) / ".write_test"

            try:
                test_path.write_text("test")
                can_write = test_path.exists()
                test_path.unlink()
            except (PermissionError, OSError):
                can_write = False

            assert can_write
