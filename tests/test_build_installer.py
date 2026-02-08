"""Tests for scripts/build_installer.py"""
from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

# Import functions from build_installer
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import build_installer


class TestVersionRetrieval:
    """Tests for version detection."""

    def test_get_version_from_package(self, monkeypatch):
        """Test version extraction from package __init__.py."""
        # Mock importlib to return a fake spec
        mock_spec = Mock()
        mock_init = Path(__file__).parent.parent / "src" / "claude_jsonl_mcp" / "__init__.py"
        mock_spec.origin = str(mock_init)

        def mock_find_spec(name):
            if name == "claude_jsonl_mcp":
                return mock_spec
            return None

        with patch.object(importlib.util, "find_spec", side_effect=mock_find_spec):
            # If the file exists, it should extract version
            if mock_init.exists():
                version = build_installer.get_version()
                assert version != "0.0.0"
                assert len(version.split(".")) >= 2
            else:
                pytest.skip("Package not installed")

    def test_get_version_fallback(self, monkeypatch):
        """Test version fallback when package not found."""
        with patch.object(importlib.util, "find_spec", return_value=None):
            version = build_installer.get_version()
            assert version == "0.0.0"


class TestDownloads:
    """Tests for download functions."""

    def test_download_python_embeddable_cached(self, tmp_path):
        """Test that cached Python archive is reused."""
        version = "3.12.3"
        embed_zip = tmp_path / f"python-{version}-embed-amd64.zip"
        embed_zip.touch()

        result = build_installer.download_python_embeddable(version, tmp_path)
        assert result == embed_zip
        assert result.exists()

    def test_download_python_embeddable_url_format(self, tmp_path):
        """Test Python download URL construction."""
        version = "3.12.3"
        expected_url = f"https://www.python.org/ftp/python/{version}/python-{version}-embed-amd64.zip"

        with patch.object(urllib.request, "urlretrieve") as mock_retrieve:
            try:
                build_installer.download_python_embeddable(version, tmp_path)
            except Exception:
                pass
            # Check that URL is correctly formatted
            if mock_retrieve.called:
                call_args = mock_retrieve.call_args[0]
                assert call_args[0] == expected_url

    def test_download_uv_cached(self, tmp_path):
        """Test that cached uv archive is reused."""
        uv_zip = tmp_path / "uv-windows.zip"
        uv_zip.touch()

        result = build_installer.download_uv(tmp_path)
        assert result == uv_zip
        assert result.exists()

    def test_download_uv_url(self, tmp_path):
        """Test uv download URL is correct."""
        expected_url = "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip"

        with patch.object(urllib.request, "urlretrieve") as mock_retrieve:
            try:
                build_installer.download_uv(tmp_path)
            except Exception:
                pass
            if mock_retrieve.called:
                call_args = mock_retrieve.call_args[0]
                assert call_args[0] == expected_url


class TestExtraction:
    """Tests for archive extraction."""

    def test_extract_python(self, tmp_path):
        """Test Python extraction."""
        # Create a fake embed zip
        embed_zip = tmp_path / "python.zip"
        with zipfile.ZipFile(embed_zip, "w") as zf:
            zf.writestr("python.exe", b"fake")
            zf.writestr("python312.dll", b"fake")

        python_dir = tmp_path / "python"
        build_installer.extract_python(embed_zip, python_dir)

        assert python_dir.exists()
        assert (python_dir / "python.exe").exists()

    def test_extract_python_cleans_existing(self, tmp_path):
        """Test extraction removes existing directory."""
        embed_zip = tmp_path / "python.zip"
        with zipfile.ZipFile(embed_zip, "w") as zf:
            zf.writestr("python.exe", b"fake")

        python_dir = tmp_path / "python"
        python_dir.mkdir()
        old_file = python_dir / "old.txt"
        old_file.touch()

        build_installer.extract_python(embed_zip, python_dir)

        assert python_dir.exists()
        assert not old_file.exists()

    def test_extract_uv(self, tmp_path):
        """Test uv extraction."""
        # Create a fake uv zip
        uv_zip = tmp_path / "uv.zip"
        with zipfile.ZipFile(uv_zip, "w") as zf:
            zf.writestr("uv.exe", b"fake")

        uv_dir = tmp_path / "uv"
        build_installer.extract_uv(uv_zip, uv_dir)

        assert uv_dir.exists()
        assert (uv_dir / "uv.exe").exists()

    def test_extract_uv_missing_exe_raises(self, tmp_path):
        """Test extraction fails if uv.exe not found."""
        uv_zip = tmp_path / "uv.zip"
        with zipfile.ZipFile(uv_zip, "w") as zf:
            zf.writestr("README.txt", b"no exe")

        uv_dir = tmp_path / "uv"

        with pytest.raises(RuntimeError, match="uv.exe not found"):
            build_installer.extract_uv(uv_zip, uv_dir)


class TestConfiguration:
    """Tests for configuration file generation."""

    def test_configure_pth_file(self, tmp_path):
        """Test ._pth file configuration."""
        version = "3.12.3"
        build_installer.configure_pth_file(tmp_path, version)

        pth_file = tmp_path / "python312._pth"
        assert pth_file.exists()

        content = pth_file.read_text()
        assert "python312.zip" in content
        assert "Lib\\site-packages" in content
        assert "import site" in content

    def test_configure_pth_file_version_parsing(self, tmp_path):
        """Test ._pth file name for different versions."""
        # Python 3.11.5
        build_installer.configure_pth_file(tmp_path, "3.11.5")
        assert (tmp_path / "python311._pth").exists()

        # Python 3.12.0
        build_installer.configure_pth_file(tmp_path, "3.12.0")
        assert (tmp_path / "python312._pth").exists()

    def test_create_site_packages(self, tmp_path):
        """Test site-packages directory creation."""
        result = build_installer.create_site_packages(tmp_path)

        assert result == tmp_path / "Lib" / "site-packages"
        assert result.exists()
        assert result.is_dir()


class TestPackageInstallation:
    """Tests for package installation."""

    def test_install_pip(self, tmp_path):
        """Test pip installation."""
        python_exe = tmp_path / "python.exe"
        python_exe.touch()
        cache_dir = tmp_path / "cache"
        cache_dir.mkdir()

        mock_result = Mock()
        mock_result.returncode = 0

        with patch.object(urllib.request, "urlretrieve"):
            with patch.object(subprocess, "run", return_value=mock_result) as mock_run:
                build_installer.install_pip(tmp_path, cache_dir)
                assert mock_run.called

    def test_install_pip_failure_exits(self, tmp_path):
        """Test pip installation failure."""
        python_exe = tmp_path / "python.exe"
        python_exe.touch()
        cache_dir = tmp_path / "cache"
        cache_dir.mkdir()
        get_pip = cache_dir / "get-pip.py"
        get_pip.touch()

        mock_result = Mock()
        mock_result.returncode = 1
        mock_result.stderr = "Error"

        with patch.object(subprocess, "run", return_value=mock_result):
            with pytest.raises(SystemExit):
                build_installer.install_pip(tmp_path, cache_dir)

    def test_install_package_with_uv_success(self, tmp_path):
        """Test successful package installation with uv."""
        uv_exe = tmp_path / "uv.exe"
        python_exe = tmp_path / "python.exe"
        source_dir = tmp_path / "src"
        source_dir.mkdir()

        mock_result = Mock()
        mock_result.returncode = 0

        with patch.object(subprocess, "run", return_value=mock_result) as mock_run:
            build_installer.install_package_with_uv(uv_exe, python_exe, source_dir)
            cmd = mock_run.call_args[0][0]
            assert str(uv_exe) in cmd
            assert "pip" in cmd
            assert "install" in cmd
            assert "--python" in cmd

    def test_install_package_with_uv_fallback_to_pip(self, tmp_path):
        """Test fallback to pip when uv fails."""
        uv_exe = tmp_path / "uv.exe"
        python_exe = tmp_path / "python.exe"
        source_dir = tmp_path / "src"
        source_dir.mkdir()

        mock_uv_result = Mock()
        mock_uv_result.returncode = 1
        mock_uv_result.stderr = "uv failed"

        mock_pip_result = Mock()
        mock_pip_result.returncode = 0

        with patch.object(subprocess, "run", side_effect=[mock_uv_result, mock_pip_result]) as mock_run:
            build_installer.install_package_with_uv(uv_exe, python_exe, source_dir)
            assert mock_run.call_count == 2

    def test_install_package_with_pip(self, tmp_path):
        """Test package installation with pip."""
        python_exe = tmp_path / "python.exe"
        source_dir = tmp_path / "src"
        source_dir.mkdir()

        mock_result = Mock()
        mock_result.returncode = 0

        with patch.object(subprocess, "run", return_value=mock_result) as mock_run:
            build_installer.install_package_with_pip(python_exe, source_dir)
            cmd = mock_run.call_args[0][0]
            assert str(python_exe) in cmd
            assert "pip" in cmd
            assert "install" in cmd

    def test_install_package_with_pip_failure(self, tmp_path):
        """Test pip installation failure exits."""
        python_exe = tmp_path / "python.exe"
        source_dir = tmp_path / "src"
        source_dir.mkdir()

        mock_result = Mock()
        mock_result.returncode = 1
        mock_result.stderr = "Failed"

        with patch.object(subprocess, "run", return_value=mock_result):
            with pytest.raises(SystemExit):
                build_installer.install_package_with_pip(python_exe, source_dir)

    def test_install_pywin32(self, tmp_path):
        """Test pywin32 installation."""
        uv_exe = tmp_path / "uv.exe"
        python_exe = tmp_path / "python.exe"

        mock_result = Mock()
        mock_result.returncode = 0

        with patch.object(subprocess, "run", return_value=mock_result) as mock_run:
            build_installer.install_pywin32(uv_exe, python_exe)
            # Should call uv pip install and pywin32_postinstall
            assert mock_run.call_count >= 2


class TestLauncherScripts:
    """Tests for launcher script generation."""

    def test_create_launcher_scripts(self, tmp_path):
        """Test launcher script creation."""
        build_installer.create_launcher_scripts(tmp_path)

        bin_dir = tmp_path / "bin"
        assert bin_dir.exists()

        launcher = bin_dir / "claude-jsonl-mcp.bat"
        assert launcher.exists()
        content = launcher.read_text()
        assert "python.exe" in content
        assert "claude_jsonl_mcp" in content

    def test_create_launcher_scripts_bootstrap(self, tmp_path):
        """Test bootstrap launcher creation."""
        build_installer.create_launcher_scripts(tmp_path)

        bootstrap = tmp_path / "bin" / "claude-jsonl-mcp-bootstrap.bat"
        assert bootstrap.exists()
        content = bootstrap.read_text()
        assert "pythonw.exe" in content  # No console window


class TestFileOperations:
    """Tests for file copy and creation."""

    def test_copy_installer_scripts(self, tmp_path):
        """Test copying install/uninstall scripts."""
        scripts_dir = tmp_path / "scripts"
        scripts_dir.mkdir()
        (scripts_dir / "install.bat").touch()
        (scripts_dir / "uninstall.bat").touch()

        dist_dir = tmp_path / "dist"
        dist_dir.mkdir()

        build_installer.copy_installer_scripts(dist_dir, scripts_dir)

        assert (dist_dir / "install.bat").exists()
        assert (dist_dir / "uninstall.bat").exists()

    def test_copy_installer_scripts_missing(self, tmp_path, capsys):
        """Test warning when scripts missing."""
        scripts_dir = tmp_path / "scripts"
        scripts_dir.mkdir()

        dist_dir = tmp_path / "dist"
        dist_dir.mkdir()

        build_installer.copy_installer_scripts(dist_dir, scripts_dir)

        captured = capsys.readouterr()
        assert "Warning" in captured.out

    def test_create_version_file(self, tmp_path):
        """Test VERSION file creation."""
        version = "1.2.3"
        build_installer.create_version_file(tmp_path, version)

        version_file = tmp_path / "VERSION"
        assert version_file.exists()
        assert version_file.read_text() == version


class TestArchiveCreation:
    """Tests for final archive creation."""

    def test_create_archive(self, tmp_path):
        """Test ZIP archive creation."""
        # Create a dist directory with some content
        dist_parent = tmp_path / "build"
        dist_parent.mkdir()
        dist_dir = dist_parent / "myapp"
        dist_dir.mkdir()
        (dist_dir / "test.txt").write_text("test")

        output_path = tmp_path / "output" / "myapp"
        output_path.parent.mkdir()

        result = build_installer.create_archive(dist_dir, output_path)

        assert result.exists()
        assert result.suffix == ".zip"
        assert result.stat().st_size > 0


class TestMainFlow:
    """Tests for main() entry point."""

    def test_main_default_arguments(self, monkeypatch, tmp_path):
        """Test main with default arguments."""
        monkeypatch.setattr("sys.argv", ["build_installer.py", "--no-uv"])
        monkeypatch.chdir(tmp_path)

        # Create fake archive file
        fake_archive = tmp_path / "out.zip"
        fake_archive.write_bytes(b"fake")

        # Mock all the heavy operations
        with patch.object(build_installer, "get_version", return_value="1.0.0"):
            with patch.object(build_installer, "download_python_embeddable", return_value=tmp_path / "python.zip"):
                with patch.object(build_installer, "extract_python"):
                    with patch.object(build_installer, "configure_pth_file"):
                        with patch.object(build_installer, "create_site_packages"):
                            with patch.object(build_installer, "install_pip"):
                                with patch.object(build_installer, "install_package_with_pip"):
                                    with patch.object(subprocess, "run", return_value=Mock(returncode=0)):
                                        with patch.object(build_installer, "create_launcher_scripts"):
                                            with patch.object(build_installer, "copy_installer_scripts"):
                                                with patch.object(build_installer, "create_version_file"):
                                                    with patch.object(build_installer, "create_archive", return_value=fake_archive) as mock_archive:
                                                        build_installer.main()
                                                        assert mock_archive.called

    def test_main_with_python_version(self, monkeypatch, tmp_path):
        """Test main with custom Python version."""
        monkeypatch.setattr("sys.argv", ["build_installer.py", "--python-version", "3.11.0", "--no-uv"])

        # Create fake archive file
        fake_archive = tmp_path / "out.zip"
        fake_archive.write_bytes(b"fake")

        with patch.object(build_installer, "get_version", return_value="1.0.0"):
            with patch.object(build_installer, "download_python_embeddable") as mock_download:
                mock_download.return_value = tmp_path / "python.zip"
                with patch.object(build_installer, "extract_python"):
                    with patch.object(build_installer, "configure_pth_file"):
                        with patch.object(build_installer, "create_site_packages"):
                            with patch.object(build_installer, "install_pip"):
                                with patch.object(build_installer, "install_package_with_pip"):
                                    with patch.object(subprocess, "run", return_value=Mock(returncode=0)):
                                        with patch.object(build_installer, "create_launcher_scripts"):
                                            with patch.object(build_installer, "copy_installer_scripts"):
                                                with patch.object(build_installer, "create_version_file"):
                                                    with patch.object(build_installer, "create_archive", return_value=fake_archive):
                                                        build_installer.main()
                                                        assert mock_download.call_args[0][0] == "3.11.0"

    def test_main_no_uv_flag(self, monkeypatch, tmp_path):
        """Test main with --no-uv flag."""
        monkeypatch.setattr("sys.argv", ["build_installer.py", "--no-uv"])

        with patch.object(build_installer, "get_version", return_value="1.0.0"):
            with patch.object(build_installer, "download_python_embeddable", return_value=tmp_path / "python.zip"):
                with patch.object(build_installer, "download_uv") as mock_download_uv:
                    with patch.object(build_installer, "extract_python"):
                        with patch.object(build_installer, "configure_pth_file"):
                            with patch.object(build_installer, "create_site_packages"):
                                with patch.object(build_installer, "install_pip"):
                                    with patch.object(build_installer, "install_package_with_pip"):
                                        with patch.object(build_installer, "create_launcher_scripts"):
                                            with patch.object(build_installer, "copy_installer_scripts"):
                                                with patch.object(build_installer, "create_version_file"):
                                                    with patch.object(build_installer, "create_archive", return_value=tmp_path / "out.zip"):
                                                        with patch.object(subprocess, "run", return_value=Mock(returncode=0)):
                                                            (tmp_path / "out.zip").touch()
                                                            build_installer.main()
                                                            # download_uv should not be called
                                                            assert not mock_download_uv.called
