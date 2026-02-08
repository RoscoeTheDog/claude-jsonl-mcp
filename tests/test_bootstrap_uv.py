"""Tests for scripts/bootstrap_uv.py"""
from __future__ import annotations

import platform
import subprocess
import sys
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import pytest

# Import functions from bootstrap_uv
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import bootstrap_uv


class TestPlatformDetection:
    """Tests for platform-specific binary detection."""

    def test_get_platform_binary_windows(self, monkeypatch):
        """Test Windows platform returns correct binary."""
        monkeypatch.setattr(platform, "system", lambda: "Windows")
        assert bootstrap_uv.get_platform_binary() == "uv-x86_64-pc-windows-msvc.zip"

    def test_get_platform_binary_darwin_arm(self, monkeypatch):
        """Test macOS ARM (Apple Silicon) returns correct binary."""
        monkeypatch.setattr(platform, "system", lambda: "Darwin")
        monkeypatch.setattr(platform, "machine", lambda: "arm64")
        assert bootstrap_uv.get_platform_binary() == "uv-aarch64-apple-darwin.tar.gz"

    def test_get_platform_binary_darwin_x86(self, monkeypatch):
        """Test macOS Intel returns correct binary."""
        monkeypatch.setattr(platform, "system", lambda: "Darwin")
        monkeypatch.setattr(platform, "machine", lambda: "x86_64")
        assert bootstrap_uv.get_platform_binary() == "uv-x86_64-apple-darwin.tar.gz"

    def test_get_platform_binary_linux(self, monkeypatch):
        """Test Linux returns correct binary."""
        monkeypatch.setattr(platform, "system", lambda: "Linux")
        assert bootstrap_uv.get_platform_binary() == "uv-x86_64-unknown-linux-gnu.tar.gz"

    def test_get_platform_binary_unsupported(self, monkeypatch):
        """Test unsupported platform raises RuntimeError."""
        monkeypatch.setattr(platform, "system", lambda: "FreeBSD")
        with pytest.raises(RuntimeError, match="Unsupported platform"):
            bootstrap_uv.get_platform_binary()


class TestInstallDirectories:
    """Tests for installation directory logic."""

    def test_get_default_install_dir_windows_user(self, monkeypatch):
        """Test Windows user-local installation directory."""
        monkeypatch.setattr(platform, "system", lambda: "Windows")
        monkeypatch.setenv("LOCALAPPDATA", "C:\\Users\\Test\\AppData\\Local")
        result = bootstrap_uv.get_default_install_dir(system_wide=False)
        assert "claude-jsonl-mcp" in str(result)
        assert "uv" in str(result)

    def test_get_default_install_dir_windows_system(self, monkeypatch):
        """Test Windows system-wide installation directory."""
        monkeypatch.setattr(platform, "system", lambda: "Windows")
        monkeypatch.setenv("PROGRAMDATA", "C:\\ProgramData")
        result = bootstrap_uv.get_default_install_dir(system_wide=True)
        assert "ProgramData" in str(result)
        assert "claude-jsonl-mcp" in str(result)

    def test_get_default_install_dir_darwin_user(self, monkeypatch):
        """Test macOS user-local installation directory."""
        monkeypatch.setattr(platform, "system", lambda: "Darwin")
        result = bootstrap_uv.get_default_install_dir(system_wide=False)
        result_str = str(result).replace("\\", "/")
        assert ".local/share/claude-jsonl-mcp/uv" in result_str

    def test_get_default_install_dir_darwin_system(self, monkeypatch):
        """Test macOS system-wide installation directory."""
        monkeypatch.setattr(platform, "system", lambda: "Darwin")
        result = bootstrap_uv.get_default_install_dir(system_wide=True)
        result_str = str(result).replace("\\", "/")
        assert "/Library/Application Support/claude-jsonl-mcp/uv" in result_str

    def test_get_default_install_dir_linux_user(self, monkeypatch):
        """Test Linux user-local installation directory."""
        monkeypatch.setattr(platform, "system", lambda: "Linux")
        result = bootstrap_uv.get_default_install_dir(system_wide=False)
        result_str = str(result).replace("\\", "/")
        assert ".local/share/claude-jsonl-mcp/uv" in result_str

    def test_get_default_install_dir_linux_system(self, monkeypatch):
        """Test Linux system-wide installation directory."""
        monkeypatch.setattr(platform, "system", lambda: "Linux")
        result = bootstrap_uv.get_default_install_dir(system_wide=True)
        assert result == Path("/opt/claude-jsonl-mcp/uv")


class TestExecutablePath:
    """Tests for uv executable path resolution."""

    def test_get_uv_executable_windows(self, monkeypatch, tmp_path):
        """Test Windows executable path includes .exe."""
        monkeypatch.setattr(platform, "system", lambda: "Windows")
        result = bootstrap_uv.get_uv_executable(tmp_path)
        assert result == tmp_path / "uv.exe"

    def test_get_uv_executable_unix(self, monkeypatch, tmp_path):
        """Test Unix executable path has no extension."""
        monkeypatch.setattr(platform, "system", lambda: "Linux")
        result = bootstrap_uv.get_uv_executable(tmp_path)
        assert result == tmp_path / "uv"


class TestAvailabilityCheck:
    """Tests for uv availability checking."""

    def test_check_uv_available_in_specified_dir(self, tmp_path, monkeypatch):
        """Test uv found in specified directory."""
        monkeypatch.setattr(platform, "system", lambda: "Linux")
        uv_path = tmp_path / "uv"
        uv_path.touch()

        available, path = bootstrap_uv.check_uv_available(tmp_path)
        assert available is True
        assert path == uv_path

    def test_check_uv_available_in_default_location(self, tmp_path, monkeypatch):
        """Test uv found in application's default install location."""
        monkeypatch.setattr(platform, "system", lambda: "Linux")

        with patch("bootstrap_uv.get_default_install_dir", return_value=tmp_path):
            uv_path = tmp_path / "uv"
            uv_path.touch()
            available, path = bootstrap_uv.check_uv_available()
            assert available is True
            assert path == uv_path

    def test_check_uv_not_available(self, monkeypatch):
        """Test uv not found anywhere."""
        monkeypatch.setattr(platform, "system", lambda: "Linux")

        with patch.object(Path, "exists", return_value=False):
            available, path = bootstrap_uv.check_uv_available()
            assert available is False
            assert path is None


class TestVerification:
    """Tests for uv verification."""

    def test_verify_uv_success(self, tmp_path):
        """Test successful uv verification."""
        uv_path = tmp_path / "uv"
        mock_result = Mock()
        mock_result.returncode = 0

        with patch("subprocess.run", return_value=mock_result) as mock_run:
            result = bootstrap_uv.verify_uv(uv_path)
            assert result is True
            mock_run.assert_called_once()
            args = mock_run.call_args[0][0]
            assert str(uv_path) in args
            assert "--version" in args

    def test_verify_uv_failure(self, tmp_path):
        """Test failed uv verification."""
        uv_path = tmp_path / "uv"
        mock_result = Mock()
        mock_result.returncode = 1

        with patch("subprocess.run", return_value=mock_result):
            result = bootstrap_uv.verify_uv(uv_path)
            assert result is False

    def test_verify_uv_exception(self, tmp_path):
        """Test uv verification with exception."""
        uv_path = tmp_path / "uv"

        with patch("subprocess.run", side_effect=FileNotFoundError()):
            result = bootstrap_uv.verify_uv(uv_path)
            assert result is False


class TestDownload:
    """Tests for download and extraction logic."""

    def test_download_uv_zip_extraction(self, tmp_path, monkeypatch):
        """Test downloading and extracting zip archive (Windows)."""
        monkeypatch.setattr(platform, "system", lambda: "Windows")

        # Mock urllib.request.urlretrieve
        mock_zip = tmp_path / "test.zip"
        with zipfile.ZipFile(mock_zip, "w") as zf:
            zf.writestr("uv.exe", b"fake binary")

        def mock_urlretrieve(url, path):
            import shutil
            shutil.copy(mock_zip, path)

        with patch("urllib.request.urlretrieve", side_effect=mock_urlretrieve):
            result = bootstrap_uv.download_uv(tmp_path, verbose=False)
            assert result == tmp_path / "uv.exe"
            assert result.exists()

    def test_download_uv_creates_directory(self, tmp_path, monkeypatch):
        """Test download creates target directory if missing."""
        monkeypatch.setattr(platform, "system", lambda: "Windows")
        target = tmp_path / "nested" / "dir"

        mock_zip = tmp_path / "test.zip"
        with zipfile.ZipFile(mock_zip, "w") as zf:
            zf.writestr("uv.exe", b"fake")

        def mock_urlretrieve(url, path):
            import shutil
            shutil.copy(mock_zip, path)

        with patch("urllib.request.urlretrieve", side_effect=mock_urlretrieve):
            bootstrap_uv.download_uv(target, verbose=False)
            assert target.exists()


class TestInstallation:
    """Tests for installation logic."""

    def test_install_uv_already_exists(self, tmp_path, monkeypatch):
        """Test install skips when uv already exists and works."""
        monkeypatch.setattr(platform, "system", lambda: "Linux")
        uv_path = tmp_path / "uv"
        uv_path.touch()

        with patch("bootstrap_uv.verify_uv", return_value=True):
            result = bootstrap_uv.install_uv(target_dir=tmp_path, verbose=False)
            assert result == uv_path

    def test_install_uv_force_reinstall(self, tmp_path, monkeypatch):
        """Test install with force flag reinstalls even if exists."""
        monkeypatch.setattr(platform, "system", lambda: "Linux")
        uv_path = tmp_path / "uv"
        uv_path.touch()

        with patch("bootstrap_uv.download_uv", return_value=uv_path) as mock_download:
            bootstrap_uv.install_uv(target_dir=tmp_path, force=True, verbose=False)
            mock_download.assert_called_once()

    def test_install_uv_default_system_wide(self, monkeypatch):
        """Test install uses system-wide default when requested."""
        monkeypatch.setattr(platform, "system", lambda: "Linux")

        with patch("bootstrap_uv.download_uv") as mock_download:
            mock_download.return_value = Path("/opt/claude-jsonl-mcp/uv/uv")
            bootstrap_uv.install_uv(system_wide=True, verbose=False)
            call_args = mock_download.call_args[0][0]
            call_args_str = str(call_args).replace("\\", "/")
            assert "/opt/claude-jsonl-mcp/uv" in call_args_str or "claude-jsonl-mcp" in call_args_str


class TestVenvCreation:
    """Tests for virtual environment creation."""

    def test_create_venv_with_uv_success(self, tmp_path, monkeypatch):
        """Test successful venv creation."""
        monkeypatch.setattr(platform, "system", lambda: "Linux")
        uv_path = tmp_path / "uv"
        venv_path = tmp_path / "venv"

        mock_result = Mock()
        mock_result.returncode = 0

        with patch("subprocess.run", return_value=mock_result):
            result = bootstrap_uv.create_venv_with_uv(
                uv_path, venv_path, verbose=False
            )
            assert result == venv_path / "bin" / "python"

    def test_create_venv_with_uv_windows(self, tmp_path, monkeypatch):
        """Test venv creation returns correct path on Windows."""
        monkeypatch.setattr(platform, "system", lambda: "Windows")
        uv_path = tmp_path / "uv.exe"
        venv_path = tmp_path / "venv"

        mock_result = Mock()
        mock_result.returncode = 0

        with patch("subprocess.run", return_value=mock_result):
            result = bootstrap_uv.create_venv_with_uv(
                uv_path, venv_path, verbose=False
            )
            assert result == venv_path / "Scripts" / "python.exe"

    def test_create_venv_with_uv_with_python_path(self, tmp_path, monkeypatch):
        """Test venv creation with specific Python path."""
        monkeypatch.setattr(platform, "system", lambda: "Linux")
        uv_path = tmp_path / "uv"
        venv_path = tmp_path / "venv"
        python_path = Path("/usr/bin/python3.11")

        mock_result = Mock()
        mock_result.returncode = 0

        with patch("subprocess.run", return_value=mock_result) as mock_run:
            bootstrap_uv.create_venv_with_uv(
                uv_path, venv_path, python_path=python_path, verbose=False
            )
            cmd = mock_run.call_args[0][0]
            assert "--python" in cmd
            assert str(python_path) in cmd

    def test_create_venv_with_uv_failure(self, tmp_path, monkeypatch):
        """Test venv creation failure raises RuntimeError."""
        monkeypatch.setattr(platform, "system", lambda: "Linux")
        uv_path = tmp_path / "uv"
        venv_path = tmp_path / "venv"

        mock_result = Mock()
        mock_result.returncode = 1
        mock_result.stderr = "Error message"

        with patch("subprocess.run", return_value=mock_result):
            with pytest.raises(RuntimeError, match="Failed to create venv"):
                bootstrap_uv.create_venv_with_uv(uv_path, venv_path, verbose=False)


class TestPipInstall:
    """Tests for pip install with uv."""

    def test_pip_install_with_uv_success(self, tmp_path):
        """Test successful package installation."""
        uv_path = tmp_path / "uv"
        packages = ["requests", "pytest"]

        mock_result = Mock()
        mock_result.returncode = 0

        with patch("subprocess.run", return_value=mock_result) as mock_run:
            bootstrap_uv.pip_install_with_uv(uv_path, packages, verbose=False)
            cmd = mock_run.call_args[0][0]
            assert str(uv_path) in cmd
            assert "pip" in cmd
            assert "install" in cmd
            assert "requests" in cmd
            assert "pytest" in cmd

    def test_pip_install_with_uv_with_python_path(self, tmp_path):
        """Test package installation with specific Python."""
        uv_path = tmp_path / "uv"
        python_path = tmp_path / "venv" / "bin" / "python"
        packages = ["numpy"]

        mock_result = Mock()
        mock_result.returncode = 0

        with patch("subprocess.run", return_value=mock_result) as mock_run:
            bootstrap_uv.pip_install_with_uv(
                uv_path, packages, python_path=python_path, verbose=False
            )
            cmd = mock_run.call_args[0][0]
            assert "--python" in cmd
            assert str(python_path) in cmd

    def test_pip_install_with_uv_quiet(self, tmp_path):
        """Test quiet mode adds --quiet flag."""
        uv_path = tmp_path / "uv"
        packages = ["requests"]

        mock_result = Mock()
        mock_result.returncode = 0

        with patch("subprocess.run", return_value=mock_result) as mock_run:
            bootstrap_uv.pip_install_with_uv(
                uv_path, packages, quiet=True, verbose=False
            )
            cmd = mock_run.call_args[0][0]
            assert "--quiet" in cmd

    def test_pip_install_with_uv_failure(self, tmp_path):
        """Test package installation failure raises RuntimeError."""
        uv_path = tmp_path / "uv"
        packages = ["nonexistent-package"]

        mock_result = Mock()
        mock_result.returncode = 1
        mock_result.stderr = "Package not found"

        with patch("subprocess.run", return_value=mock_result):
            with pytest.raises(RuntimeError, match="Failed to install packages"):
                bootstrap_uv.pip_install_with_uv(uv_path, packages, verbose=False)


class TestMainEntryPoint:
    """Tests for main() entry point."""

    def test_main_check_mode_available(self, monkeypatch, capsys):
        """Test --check mode when uv is available."""
        monkeypatch.setattr(
            "sys.argv",
            ["bootstrap_uv.py", "--check"]
        )

        with patch("bootstrap_uv.check_uv_available", return_value=(True, Path("/usr/bin/uv"))):
            result = bootstrap_uv.main()
            assert result == 0

    def test_main_check_mode_unavailable(self, monkeypatch, capsys):
        """Test --check mode when uv is not available."""
        monkeypatch.setattr(
            "sys.argv",
            ["bootstrap_uv.py", "--check"]
        )

        with patch("bootstrap_uv.check_uv_available", return_value=(False, None)):
            result = bootstrap_uv.main()
            assert result == 1

    def test_main_install_mode_success(self, monkeypatch, tmp_path):
        """Test successful installation."""
        uv_path = tmp_path / "uv"
        monkeypatch.setattr(
            "sys.argv",
            ["bootstrap_uv.py", "--target", str(tmp_path), "--quiet"]
        )

        with patch("bootstrap_uv.install_uv", return_value=uv_path):
            with patch("bootstrap_uv.verify_uv", return_value=True):
                result = bootstrap_uv.main()
                assert result == 0

    def test_main_install_mode_verification_failed(self, monkeypatch, tmp_path):
        """Test installation with verification failure."""
        uv_path = tmp_path / "uv"
        monkeypatch.setattr(
            "sys.argv",
            ["bootstrap_uv.py", "--target", str(tmp_path)]
        )

        with patch("bootstrap_uv.install_uv", return_value=uv_path):
            with patch("bootstrap_uv.verify_uv", return_value=False):
                result = bootstrap_uv.main()
                assert result == 1

    def test_main_install_mode_exception(self, monkeypatch):
        """Test installation with exception."""
        monkeypatch.setattr(
            "sys.argv",
            ["bootstrap_uv.py"]
        )

        with patch("bootstrap_uv.install_uv", side_effect=RuntimeError("Download failed")):
            result = bootstrap_uv.main()
            assert result == 1

    def test_main_system_flag(self, monkeypatch):
        """Test --system flag."""
        monkeypatch.setattr(
            "sys.argv",
            ["bootstrap_uv.py", "--system", "--quiet"]
        )

        with patch("bootstrap_uv.install_uv") as mock_install:
            mock_install.return_value = Path("/opt/uv")
            with patch("bootstrap_uv.verify_uv", return_value=True):
                bootstrap_uv.main()
                assert mock_install.call_args[1]["system_wide"] is True

    def test_main_force_flag(self, monkeypatch):
        """Test --force flag."""
        monkeypatch.setattr(
            "sys.argv",
            ["bootstrap_uv.py", "--force", "--quiet"]
        )

        with patch("bootstrap_uv.install_uv") as mock_install:
            mock_install.return_value = Path("/tmp/uv")
            with patch("bootstrap_uv.verify_uv", return_value=True):
                bootstrap_uv.main()
                assert mock_install.call_args[1]["force"] is True
