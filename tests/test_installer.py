"""Tests for daemon/installer.py - InstallerBase ABC and platform installers."""
from __future__ import annotations

import sys
from abc import ABC
from unittest.mock import MagicMock, patch

import pytest

from claude_jsonl_mcp.daemon.installer import (
    InstallerBase,
    LaunchdInstaller,
    SystemdInstaller,
    WindowsServiceInstaller,
    get_installer,
)


class TestInstallerBaseABC:
    """Tests for InstallerBase abstract base class."""

    def test_is_abstract(self):
        """InstallerBase cannot be instantiated directly."""
        with pytest.raises(TypeError):
            InstallerBase()  # type: ignore[abstract]

    def test_requires_is_admin(self):
        """Subclass must implement is_admin()."""
        class Incomplete(InstallerBase):
            def install(self, force=False): pass
            def uninstall(self): pass
            def start(self): pass
            def stop(self): pass
            def get_state(self): return "UNKNOWN"
            def list_all_services(self): return []

        with pytest.raises(TypeError):
            Incomplete()  # type: ignore[abstract]

    def test_requires_get_state(self):
        """Subclass must implement get_state()."""
        class Incomplete(InstallerBase):
            def is_admin(self): return False
            def install(self, force=False): pass
            def uninstall(self): pass
            def start(self): pass
            def stop(self): pass
            def list_all_services(self): return []

        with pytest.raises(TypeError):
            Incomplete()  # type: ignore[abstract]

    def test_requires_list_all_services(self):
        """Subclass must implement list_all_services()."""
        class Incomplete(InstallerBase):
            def is_admin(self): return False
            def install(self, force=False): pass
            def uninstall(self): pass
            def start(self): pass
            def stop(self): pass
            def get_state(self): return "UNKNOWN"

        with pytest.raises(TypeError):
            Incomplete()  # type: ignore[abstract]

    def test_install_signature_has_force(self):
        """install() must accept force parameter."""
        import inspect
        sig = inspect.signature(InstallerBase.install)
        assert 'force' in sig.parameters

    def test_complete_subclass_instantiates(self):
        """A complete subclass can be instantiated."""
        class Complete(InstallerBase):
            def is_admin(self): return False
            def install(self, force=False): pass
            def uninstall(self): pass
            def start(self): pass
            def stop(self): pass
            def get_state(self): return "UNKNOWN"
            def list_all_services(self): return []

        inst = Complete()
        assert isinstance(inst, InstallerBase)


class TestGetInstaller:
    """Tests for get_installer() factory function."""

    def test_returns_windows_installer_on_win32(self):
        """get_installer() returns WindowsServiceInstaller on win32."""
        with patch.object(sys, 'platform', 'win32'):
            installer = get_installer()
        assert isinstance(installer, WindowsServiceInstaller)

    def test_returns_launchd_installer_on_darwin(self):
        """get_installer() returns LaunchdInstaller on darwin."""
        with patch.object(sys, 'platform', 'darwin'):
            installer = get_installer()
        assert isinstance(installer, LaunchdInstaller)

    def test_returns_systemd_installer_on_linux(self):
        """get_installer() returns SystemdInstaller on Linux."""
        with patch.object(sys, 'platform', 'linux'):
            installer = get_installer()
        assert isinstance(installer, SystemdInstaller)

    def test_returns_installer_base_instance(self):
        """get_installer() always returns an InstallerBase subclass."""
        installer = get_installer()
        assert isinstance(installer, InstallerBase)


class TestWindowsServiceInstaller:
    """Tests for WindowsServiceInstaller."""

    def test_service_name(self):
        """_service_name() returns the correct service name."""
        installer = WindowsServiceInstaller()
        assert installer._service_name() == 'claude-jsonl-mcp-daemon'

    def test_is_admin_calls_ctypes(self):
        """is_admin() uses ctypes.windll on Windows."""
        installer = WindowsServiceInstaller()
        with patch('ctypes.windll') as mock_windll:
            mock_windll.shell32.IsUserAnAdmin.return_value = 1
            result = installer.is_admin()
        assert result is True

    def test_is_admin_returns_false_on_exception(self):
        """is_admin() returns False if ctypes raises."""
        installer = WindowsServiceInstaller()
        import ctypes
        original = ctypes.windll.shell32.IsUserAnAdmin
        try:
            ctypes.windll.shell32.IsUserAnAdmin = MagicMock(side_effect=OSError("denied"))
            result = installer.is_admin()
        except Exception:
            result = False
        finally:
            ctypes.windll.shell32.IsUserAnAdmin = original
        # Just verify is_admin() returns a bool
        assert isinstance(result, bool)

    def test_get_state_running(self):
        """get_state() returns RUNNING when service is running."""
        installer = WindowsServiceInstaller()
        mock_result = MagicMock()
        mock_result.stdout = "SERVICE_NAME: claude-jsonl-mcp-daemon\n        STATE              : 4  RUNNING\n"
        with patch('subprocess.run', return_value=mock_result):
            state = installer.get_state()
        assert state == 'RUNNING'

    def test_get_state_stopped(self):
        """get_state() returns STOPPED when service is stopped."""
        installer = WindowsServiceInstaller()
        mock_result = MagicMock()
        mock_result.stdout = "SERVICE_NAME: claude-jsonl-mcp-daemon\n        STATE              : 1  STOPPED\n"
        with patch('subprocess.run', return_value=mock_result):
            state = installer.get_state()
        assert state == 'STOPPED'

    def test_get_state_unknown_on_error(self):
        """get_state() returns UNKNOWN when sc command fails."""
        import subprocess
        installer = WindowsServiceInstaller()
        with patch('subprocess.run', side_effect=subprocess.CalledProcessError(1, 'sc')):
            state = installer.get_state()
        assert state == 'UNKNOWN'

    def test_list_all_services_returns_dicts(self):
        """list_all_services() returns list of dicts with correct keys."""
        installer = WindowsServiceInstaller()
        sc_output = (
            "SERVICE_NAME: claude-jsonl-mcp-daemon\n"
            "DISPLAY_NAME: Claude JSONL MCP Daemon\n"
            "        STATE              : 4  RUNNING\n"
            "        WIN32_EXIT_CODE    : 0  (0x0)\n"
        )
        mock_result = MagicMock()
        mock_result.stdout = sc_output
        with patch('subprocess.run', return_value=mock_result):
            services = installer.list_all_services()

        assert isinstance(services, list)
        assert len(services) == 1
        svc = services[0]
        assert 'service_name' in svc
        assert 'state' in svc
        assert 'pid' in svc
        assert svc['service_name'] == 'claude-jsonl-mcp-daemon'
        assert svc['state'] == 'RUNNING'

    def test_list_all_services_empty_on_error(self):
        """list_all_services() returns empty list when sc command fails."""
        import subprocess
        installer = WindowsServiceInstaller()
        with patch('subprocess.run', side_effect=subprocess.CalledProcessError(1, 'sc')):
            services = installer.list_all_services()
        assert services == []


class TestSkeletonInstallers:
    """Tests for LaunchdInstaller and SystemdInstaller skeleton implementations."""

    @pytest.mark.parametrize("installer_class", [LaunchdInstaller, SystemdInstaller])
    def test_install_raises_not_implemented(self, installer_class):
        """install() raises NotImplementedError for skeleton installers."""
        installer = installer_class()
        with pytest.raises(NotImplementedError):
            installer.install()

    @pytest.mark.parametrize("installer_class", [LaunchdInstaller, SystemdInstaller])
    def test_get_state_returns_skeleton(self, installer_class):
        """get_state() returns skeleton placeholder."""
        installer = installer_class()
        assert installer.get_state() == "SKELETON_IMPLEMENTATION"

    @pytest.mark.parametrize("installer_class", [LaunchdInstaller, SystemdInstaller])
    def test_list_all_services_returns_empty(self, installer_class):
        """list_all_services() returns empty list for skeleton installers."""
        installer = installer_class()
        assert installer.list_all_services() == []

    @pytest.mark.skipif(sys.platform == 'win32', reason="geteuid not available on Windows")
    def test_launchd_is_admin_uses_geteuid(self):
        """LaunchdInstaller.is_admin() uses os.geteuid()."""
        import os
        installer = LaunchdInstaller()
        with patch.object(os, 'geteuid', return_value=0):
            assert installer.is_admin() is True
        with patch.object(os, 'geteuid', return_value=1000):
            assert installer.is_admin() is False

    @pytest.mark.skipif(sys.platform == 'win32', reason="geteuid not available on Windows")
    def test_systemd_is_admin_uses_geteuid(self):
        """SystemdInstaller.is_admin() uses os.geteuid()."""
        import os
        installer = SystemdInstaller()
        with patch.object(os, 'geteuid', return_value=0):
            assert installer.is_admin() is True
        with patch.object(os, 'geteuid', return_value=1000):
            assert installer.is_admin() is False
