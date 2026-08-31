#!/usr/bin/env python3
"""Claude JSONL MCP Setup - Vanilla Python (stdlib only).

This setup script uses ONLY Python standard library modules so it can run
on any system with Python 3.10+ installed, before any packages are available.

After bootstrapping the virtual environment and installing the package,
this script delegates to the rich CLI commands for configuration.

Usage:
    python installer.py                        # Interactive menu
    python installer.py install                # Install with defaults
    python installer.py install --force        # Force reinstall (recreate venv)
    python installer.py install --port 8423    # Custom port
    python installer.py uninstall              # Uninstall
    python installer.py uninstall --all        # Uninstall and remove all data
    python installer.py test                   # Verify server is running
    python installer.py test --port 8423       # Test with custom port

Exit codes:
    0 - Success
    1 - Failed
    130 - Cancelled by user (Ctrl+C)

Logging:
    Debug logs are written to installer.log in the script directory.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import platform
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import time
import traceback
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, List, NamedTuple, Optional, Tuple

# ============================================================
# LOGGING SETUP
# ============================================================

# Create logger that writes to file in script directory
_script_dir = Path(__file__).parent.resolve()
_log_file = _script_dir / "installer.log"

# Configure file handler
_file_handler = logging.FileHandler(_log_file, mode='a', encoding='utf-8')
_file_handler.setLevel(logging.DEBUG)
_file_handler.setFormatter(logging.Formatter(
    '%(asctime)s | %(levelname)-8s | %(funcName)s:%(lineno)d | %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
))

# Create logger
logger = logging.getLogger('installer')
logger.setLevel(logging.DEBUG)
logger.addHandler(_file_handler)

# Log session start
logger.info("=" * 60)
logger.info("Installer session started")
logger.info(f"Python: {sys.version}")
logger.info(f"Platform: {platform.platform()}")
logger.info(f"Script: {__file__}")
logger.info(f"Log file: {_log_file}")
logger.info("=" * 60)


def _rotate_logs(max_age_days: int = 7) -> None:
    """Rotate the installer log and purge stale rotated files.

    Renames the active ``installer.log`` to ``installer_{timestamp}.log`` and
    deletes ``installer_*.log`` / ``installer_*.log.gz`` files older than
    ``max_age_days``. Best-effort: on Windows the file may be locked by the
    open ``FileHandler`` and the rename will silently fail.
    """
    import datetime

    if not _log_file.exists():
        return

    log_dir = _log_file.parent
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    rotated = log_dir / f"installer_{ts}.log"
    try:
        _log_file.rename(rotated)
        logger.info(f"Rotated installer log to {rotated.name}")
    except OSError as e:
        logger.debug(f"Log rotation skipped (file in use): {e}")

    cutoff = time.time() - (max_age_days * 86400)
    purged: List[str] = []
    for pattern in ("installer_*.log", "installer_*.log.gz"):
        for old in log_dir.glob(pattern):
            try:
                if old.stat().st_mtime < cutoff:
                    old.unlink()
                    purged.append(old.name)
            except OSError:
                continue
    if purged:
        logger.info(f"Purged {len(purged)} rotated log file(s) older than {max_age_days}d")
        print_info(f"Purged {len(purged)} old installer log file(s)")


# ============================================================
# APPLICATION CONSTANTS
# ============================================================
APP_NAME = "claude-jsonl-mcp"
SERVICE_NAME = f"{APP_NAME}-daemon"
DEFAULT_PORT = 8422
PACKAGE_NAME = "claude_jsonl_mcp"

# Version of THIS setup tooling (installer.py; setup.bat/.sh carry their own
# launcher version). Bump on installer behavior changes -- it is independent
# of the package version being installed, and both render in the menu banner
# so a user always knows WHAT is being installed and WITH what tooling.
INSTALLER_VERSION = "1.1.0"


def detect_package_version() -> str:
    """Version of the package this installer will install.

    Resolved from the source tree the installer itself resolves (same
    candidate walk as step_locate_project): src/{PACKAGE_NAME}/__version__.py
    first (single source of truth), repo-root VERSION as fallback.
    Returns "unknown" rather than raising -- the banner must never block
    the menu.
    """
    script_dir = Path(__file__).parent.resolve()
    for candidate in (script_dir.parent, script_dir, Path.cwd()):
        version_py = candidate / "src" / PACKAGE_NAME / "__version__.py"
        if version_py.exists():
            try:
                for line in version_py.read_text(encoding="utf-8").splitlines():
                    if line.strip().startswith("__version__"):
                        return line.split("=", 1)[1].strip().strip("\"'")
            except OSError:
                pass
        plain = candidate / "VERSION"
        if plain.exists() and (candidate / "pyproject.toml").exists():
            try:
                return plain.read_text(encoding="utf-8").strip()
            except OSError:
                pass
    return "unknown"

# ============================================================
# Console Output (ANSI colors for terminals)
# ============================================================


class Colors:
    """ANSI color codes (disabled on Windows without ANSI support)."""

    RESET = "\033[0m"
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    BLUE = "\033[94m"
    BOLD = "\033[1m"
    DIM = "\033[2m"

    @classmethod
    def init(cls) -> None:
        """Enable ANSI colors on Windows 10+."""
        if sys.platform == "win32":
            try:
                kernel32 = ctypes.windll.kernel32
                kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)
            except Exception:
                # Disable colors if ANSI not supported
                cls.RESET = cls.RED = cls.GREEN = cls.YELLOW = ""
                cls.BLUE = cls.BOLD = cls.DIM = ""


def print_step(step_num: int, total: int, message: str) -> None:
    """Print a step header."""
    logger.info(f"STEP [{step_num}/{total}] {message}")
    print(f"\n{Colors.BOLD}[{step_num}/{total}]{Colors.RESET} {message}...")


def print_ok(message: str) -> None:
    """Print success message."""
    logger.info(f"[OK] {message}")
    print(f"        {Colors.GREEN}[OK]{Colors.RESET} {message}")


def print_warn(message: str) -> None:
    """Print warning message."""
    logger.warning(f"[WARN] {message}")
    print(f"        {Colors.YELLOW}[WARN]{Colors.RESET} {message}")


def print_error(message: str) -> None:
    """Print error message."""
    logger.error(f"[ERROR] {message}")
    print(f"        {Colors.RED}[ERROR]{Colors.RESET} {message}")


def print_info(message: str) -> None:
    """Print info message."""
    logger.debug(message)
    print(f"        {message}")


def _print_header(title: str, newline_before: bool = True) -> None:
    """Print a standard section header with === borders."""
    if newline_before:
        print()
    print("=" * 48)
    print(f"  {title}")
    print("=" * 48)


# ============================================================
# Error Handling
# ============================================================


class InstallError(Exception):
    """Installation failed with context for error reporting."""

    def __init__(self, step: str, message: str, hint: Optional[str] = None):
        self.step = step
        self.message = message
        self.hint = hint
        super().__init__(f"[{step}] {message}")


class InstallerContext:
    """Tracks installation state for error reporting."""

    def __init__(self) -> None:
        self.current_step = "Initialization"
        self.steps_completed: List[str] = []
        self.warnings: List[str] = []
        # Discovered paths
        self.project_root: Optional[Path] = None
        self.shared_dir: Optional[Path] = None
        self.user_dir: Optional[Path] = None
        self.venv_path: Optional[Path] = None
        self.python_exe: Optional[Path] = None
        self.venv_python: Optional[Path] = None
        self.uv_exe: Optional[Path] = None
        self.config_port: int = DEFAULT_PORT


# ============================================================
# Platform Detection
# ============================================================


def is_windows() -> bool:
    return sys.platform == "win32"


def is_macos() -> bool:
    return sys.platform == "darwin"


def is_linux() -> bool:
    return sys.platform.startswith("linux")


def is_admin() -> bool:
    """Check for admin/root privileges."""
    if is_windows():
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    else:
        return os.geteuid() == 0


def _stop_server_processes(timeout: int = 15) -> bool:
    """Stop the MCP service and kill any remaining server processes.

    Ensures the Windows service is fully stopped and all python.exe / pythonservice.exe
    processes from the venv are terminated so that file locks are released before
    venv recreation or uninstallation.

    Returns True if all processes were stopped successfully.
    """
    if not is_windows():
        return True

    # 1. Stop Windows service
    logger.info(f"Stopping service: {SERVICE_NAME}")
    try:
        subprocess.run(
            ["sc", "stop", SERVICE_NAME],
            capture_output=True, text=True, timeout=30,
        )
    except Exception as e:
        logger.warning(f"sc stop failed: {e}")

    # 2. Poll for service to actually stop
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            result = subprocess.run(
                ["sc", "query", SERVICE_NAME],
                capture_output=True, text=True, timeout=10,
            )
            output = result.stdout + result.stderr
            if "STOPPED" in output or "does not exist" in output.lower():
                logger.info("Service confirmed stopped")
                break
        except Exception:
            break
        time.sleep(1)

    # 3. Kill any remaining python.exe from our venv
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-Process python -ErrorAction SilentlyContinue | "
             "Where-Object { $_.Path -like '*claude-jsonl-mcp*' } | "
             "Select-Object -ExpandProperty Id"],
            capture_output=True, text=True, timeout=10,
        )
        for line in result.stdout.strip().splitlines():
            pid = line.strip()
            if pid.isdigit():
                logger.info(f"Killing remaining python.exe PID {pid}")
                subprocess.run(
                    ["taskkill", "/PID", pid, "/F"],
                    capture_output=True, timeout=10,
                )
    except Exception as e:
        logger.warning(f"Process enumeration failed: {e}")

    # 4. Kill pythonservice.exe if still running
    try:
        subprocess.run(
            ["taskkill", "/IM", "pythonservice.exe", "/F"],
            capture_output=True, timeout=10,
        )
    except Exception:
        pass

    # 5. Brief wait for file handles to release
    time.sleep(2)
    return True


def get_username() -> str:
    """Get the current username."""
    return os.environ.get("USERNAME") or os.environ.get("USER") or "unknown"


class InstallerPaths(NamedTuple):
    """Platform paths resolved by get_paths().

    Named fields prevent tuple-unpacking fragility: adding/reordering fields
    cannot silently corrupt positional unpacking at call sites.
    """
    shared_dir: Path
    user_dir: Path
    venv_path: Path
    config_dir: Path


def get_paths() -> InstallerPaths:
    """Get platform-specific installation paths.

    Returns:
        InstallerPaths with shared_dir, user_dir, venv_path, config_dir.
    """
    if is_windows():
        shared_dir = (
            Path(os.environ.get("PROGRAMDATA", "C:\\ProgramData")) / APP_NAME
        )
        user_dir = Path(
            os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")
        ) / APP_NAME
    elif is_macos():
        shared_dir = Path("/Library/Application Support") / APP_NAME
        user_dir = Path.home() / "Library/Application Support" / APP_NAME
    else:
        shared_dir = Path("/opt") / APP_NAME
        user_dir = (
            Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
            / APP_NAME
        )

    venv_path = user_dir / "venv"
    config_dir = user_dir / "config"
    return InstallerPaths(
        shared_dir=shared_dir,
        user_dir=user_dir,
        venv_path=venv_path,
        config_dir=config_dir,
    )


# ============================================================
# Installation Steps
# ============================================================


def step_check_privileges(ctx: InstallerContext, **kwargs) -> None:
    """Check for admin privileges on Windows."""
    if is_windows() and not is_admin():
        raise InstallError(
            ctx.current_step,
            "Administrator privileges required",
            hint="Right-click install.bat and select 'Run as administrator'",
        )
    print_ok("Running with appropriate privileges")


def step_preflight(ctx: InstallerContext, **kwargs) -> None:
    """Run preflight checks: disk space, permissions, Python version."""
    # Check Python version
    major, minor = sys.version_info[:2]
    if major < 3 or (major == 3 and minor < 10):
        raise InstallError(
            ctx.current_step,
            f"Python 3.10+ required, found {major}.{minor}",
            hint="Install Python 3.10 or newer from python.org",
        )
    print_ok(f"Python {major}.{minor}.{sys.version_info.micro}")

    # Check disk space (need ~500MB)
    shared_dir, user_dir, _, _ = get_paths()
    try:
        if is_windows():
            free_bytes = ctypes.c_ulonglong(0)
            target_dir = user_dir.parent if user_dir.parent.exists() else Path.home()
            ctypes.windll.kernel32.GetDiskFreeSpaceExW(
                str(target_dir), None, None, ctypes.pointer(free_bytes)
            )
            free_mb = free_bytes.value // (1024 * 1024)
        else:
            target_dir = user_dir.parent if user_dir.parent.exists() else Path.home()
            st = os.statvfs(target_dir)
            free_mb = (st.f_bavail * st.f_frsize) // (1024 * 1024)

        if free_mb < 500:
            raise InstallError(
                ctx.current_step,
                f"Insufficient disk space: {free_mb}MB free, need 500MB",
            )
        print_ok(f"Disk space: {free_mb}MB available")
    except InstallError:
        raise
    except Exception as e:
        print_warn(f"Could not check disk space: {e}")

    # Check write permissions
    user_dir.mkdir(parents=True, exist_ok=True)
    test_file = user_dir / ".write_test"
    try:
        test_file.write_text("test")
        test_file.unlink()
        print_ok("Write permissions verified")
    except Exception:
        raise InstallError(
            ctx.current_step,
            f"Cannot write to {user_dir}",
            hint="Check directory permissions",
        )

    # Store paths in context
    ctx.shared_dir, ctx.user_dir, ctx.venv_path, _ = get_paths()


def step_locate_project(ctx: InstallerContext, **kwargs) -> None:
    """Find the project source directory."""
    # Try relative to this script
    script_dir = Path(__file__).parent.resolve()
    candidates = [
        script_dir.parent,  # scripts/../
        script_dir,
        Path.cwd(),
    ]

    for candidate in candidates:
        if (candidate / "pyproject.toml").exists():
            ctx.project_root = candidate
            print_ok(f"Found project at {candidate}")
            return

    raise InstallError(
        ctx.current_step,
        "Could not find pyproject.toml",
        hint="Run installer from the project directory",
    )


def step_install_uv(ctx: InstallerContext, **kwargs) -> None:
    """Download and install uv package manager."""
    uv_dir = ctx.shared_dir / "uv"
    uv_exe = uv_dir / ("uv.exe" if is_windows() else "uv")

    if uv_exe.exists():
        # Verify it works
        try:
            result = subprocess.run(
                [str(uv_exe), "--version"], capture_output=True, text=True, timeout=10
            )
            if result.returncode == 0:
                print_ok(f"uv already installed: {result.stdout.strip()}")
                ctx.uv_exe = uv_exe
                return
        except Exception:
            print_warn("Existing uv installation is broken, reinstalling...")

    print_info("Downloading uv package manager...")

    # Determine download URL
    system = platform.system()
    machine = platform.machine().lower()

    if system == "Windows":
        binary = "uv-x86_64-pc-windows-msvc.zip"
    elif system == "Darwin":
        binary = (
            "uv-aarch64-apple-darwin.tar.gz"
            if machine in ("arm64", "aarch64")
            else "uv-x86_64-apple-darwin.tar.gz"
        )
    else:
        binary = "uv-x86_64-unknown-linux-gnu.tar.gz"

    url = f"https://github.com/astral-sh/uv/releases/latest/download/{binary}"

    # Download
    uv_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmpdir:
        archive_path = Path(tmpdir) / binary
        try:
            urllib.request.urlretrieve(url, archive_path)
        except Exception as e:
            raise InstallError(ctx.current_step, f"Failed to download uv: {e}")

        # Extract
        try:
            if binary.endswith(".zip"):
                with zipfile.ZipFile(archive_path) as zf:
                    # Extract only the uv.exe file
                    for name in zf.namelist():
                        if name.endswith("uv.exe"):
                            with zf.open(name) as src, open(uv_exe, "wb") as dst:
                                dst.write(src.read())
                            break
            else:
                with tarfile.open(archive_path, "r:gz") as tf:
                    for member in tf.getmembers():
                        if member.isfile() and member.name.endswith("/uv"):
                            member.name = "uv"
                            tf.extract(member, uv_dir)
                            break
        except Exception as e:
            raise InstallError(ctx.current_step, f"Failed to extract uv: {e}")

    # Make executable on Unix
    if not is_windows():
        uv_exe.chmod(0o755)

    # Verify
    result = subprocess.run(
        [str(uv_exe), "--version"], capture_output=True, text=True, timeout=10
    )
    if result.returncode != 0:
        raise InstallError(ctx.current_step, "uv installation verification failed")

    print_ok(f"uv installed: {result.stdout.strip()}")
    ctx.uv_exe = uv_exe


def _configure_pythonservice(ctx: InstallerContext) -> None:
    """Configure pythonservice.exe for Windows service operation.

    pythonservice.exe is a pywin32 component that hosts Python services.
    It loads Python via python{VER}.dll and needs:
    1. python{VER}.dll next to it (from uv's managed Python)
    2. pythoncom{VER}.dll and pywintypes{VER}.dll (from pywin32)
    3. python{VER}._pth file to configure Python path

    This function copies these files to the venv root where pythonservice.exe lives.
    """
    if ctx.venv_path is None:
        return

    venv_path = ctx.venv_path
    venv_python = ctx.venv_python

    if venv_python is None:
        return

    # Determine Python version from venv
    result = subprocess.run(
        [str(venv_python), "-c", "import sys; print(f'{sys.version_info.major}{sys.version_info.minor}')"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if result.returncode != 0:
        print_warn("Could not determine Python version for pythonservice configuration")
        return

    py_ver = result.stdout.strip()  # e.g., "312"
    print_info(f"Configuring pythonservice.exe for Python {py_ver[0]}.{py_ver[1:]}...")

    # Get the base Python directory from pyvenv.cfg
    pyvenv_cfg = venv_path / "pyvenv.cfg"
    if not pyvenv_cfg.exists():
        print_warn("pyvenv.cfg not found, skipping pythonservice configuration")
        return

    base_python_dir = None
    for line in pyvenv_cfg.read_text().splitlines():
        if line.startswith("home"):
            parts = line.split("=", 1)
            if len(parts) == 2:
                base_python_dir = Path(parts[1].strip())
            break

    if not base_python_dir or not base_python_dir.exists():
        print_warn("Base Python directory not found, skipping pythonservice configuration")
        return

    # 1. Copy python{VER}.dll from base Python to venv root
    python_dll = base_python_dir / f"python{py_ver}.dll"
    if python_dll.exists():
        dst = venv_path / f"python{py_ver}.dll"
        if not dst.exists():
            shutil.copy2(python_dll, dst)
            print_info(f"  Copied python{py_ver}.dll")
    else:
        print_warn(f"  python{py_ver}.dll not found in {base_python_dir}")

    # 2. Copy pythonservice.exe from site-packages/win32 to venv root
    pythonservice_src = venv_path / "Lib" / "site-packages" / "win32" / "pythonservice.exe"
    pythonservice_dst = venv_path / "pythonservice.exe"
    if pythonservice_src.exists() and not pythonservice_dst.exists():
        shutil.copy2(pythonservice_src, pythonservice_dst)
        print_info("  Copied pythonservice.exe")
    elif not pythonservice_src.exists():
        print_warn(f"  pythonservice.exe not found at {pythonservice_src}")

    # 3. Copy pywin32 DLLs from site-packages to venv root
    pywin32_system32 = venv_path / "Lib" / "site-packages" / "pywin32_system32"
    for dll_name in [f"pythoncom{py_ver}.dll", f"pywintypes{py_ver}.dll"]:
        src = pywin32_system32 / dll_name
        dst = venv_path / dll_name
        if src.exists() and not dst.exists():
            shutil.copy2(src, dst)
            print_info(f"  Copied {dll_name}")

    # 4. Create ._pth files for pythonservice.exe
    # pythonservice.exe may look for different ._pth filenames depending on version
    # Create multiple variants to ensure compatibility
    base_python_str = str(base_python_dir).replace("/", "\\")
    venv_str = str(venv_path).replace("/", "\\")

    pth_content = f"""# Python path configuration for pythonservice.exe
# Standard library from uv-managed Python
{base_python_str}\\DLLs
{base_python_str}\\Lib
# Venv site-packages
{venv_str}\\Lib\\site-packages
# pywin32 subdirectories
{venv_str}\\Lib\\site-packages\\win32
{venv_str}\\Lib\\site-packages\\win32\\lib
{venv_str}\\Lib\\site-packages\\Pythonwin
# Enable site module
import site
"""

    # Create all ._pth variants (always overwrite to ensure paths are current)
    pth_variants = [
        f"python{py_ver}._pth",    # e.g., python312._pth
        "pythonservice._pth",       # pythonservice.exe may look for this
        "python._pth",              # Generic fallback
    ]

    for pth_name in pth_variants:
        pth_file = venv_path / pth_name
        pth_file.write_text(pth_content)

    print_info(f"  Created ._pth files: {', '.join(pth_variants)}")

    print_ok("pythonservice.exe configured")


def _validate_venv(venv_path: Path) -> tuple[bool, str]:
    """Validate that a venv is healthy and usable.

    Returns:
        Tuple of (is_valid, reason_if_invalid)
    """
    venv_python = (
        venv_path
        / ("Scripts" if is_windows() else "bin")
        / ("python.exe" if is_windows() else "python")
    )
    pyvenv_cfg = venv_path / "pyvenv.cfg"

    # Check venv python exists
    if not venv_python.exists():
        return False, "venv python executable missing"

    # Check pyvenv.cfg exists
    if not pyvenv_cfg.exists():
        return False, "pyvenv.cfg missing"

    # Parse pyvenv.cfg to find base Python
    try:
        cfg_content = pyvenv_cfg.read_text()
        base_python_dir = None
        for line in cfg_content.splitlines():
            if line.startswith("home"):
                # Format: "home = /path/to/python" or "home=/path"
                parts = line.split("=", 1)
                if len(parts) == 2:
                    base_python_dir = parts[1].strip()
                break

        if not base_python_dir:
            return False, "cannot parse pyvenv.cfg (no home)"

        # Check base Python directory exists
        base_path = Path(base_python_dir)
        if not base_path.exists():
            return False, f"base Python no longer exists: {base_python_dir}"

        # Check base Python executable exists
        base_python_exe = base_path / ("python.exe" if is_windows() else "python")
        if not base_python_exe.exists():
            # Try python3 on Unix
            if not is_windows():
                base_python_exe = base_path / "python3"
            if not base_python_exe.exists():
                return False, f"base Python executable missing in {base_python_dir}"

    except Exception as e:
        return False, f"error reading pyvenv.cfg: {e}"

    return True, ""


def step_create_venv(ctx: InstallerContext, force: bool = False, **kwargs) -> None:
    """Create virtual environment using uv."""
    if ctx.venv_path is None:
        raise InstallError(ctx.current_step, "venv_path not set in context")

    venv_path = ctx.venv_path
    venv_python = (
        venv_path
        / ("Scripts" if is_windows() else "bin")
        / ("python.exe" if is_windows() else "python")
    )

    need_create = False
    need_remove = False

    # Check existing venv
    if venv_path.exists():
        if force:
            print_warn("Force flag specified, recreating venv...")
            need_create = True
            need_remove = True
        else:
            is_valid, invalid_reason = _validate_venv(venv_path)
            if is_valid:
                print_ok("Virtual environment already exists and is valid")
                ctx.venv_python = venv_python
                return
            else:
                print_warn(f"Existing venv is corrupted ({invalid_reason}), recreating...")
                need_create = True
                need_remove = True
    else:
        need_create = True

    # Remove corrupted/old venv if needed
    if need_remove and venv_path.exists():
        # Stop service first to release file locks
        _stop_server_processes()

        try:
            shutil.rmtree(venv_path)
            print_info("Removed old venv")
        except Exception as e:
            print_warn(f"Could not fully remove venv: {e}")
            # Will try with --clear flag

    if not need_create:
        return

    # Create venv with uv using managed Python (not system Python)
    # This ensures the venv uses uv's cached Python installation,
    # making it independent of the global Python used to run this installer.
    print_info("Creating virtual environment with uv-managed Python...")

    # Use --managed-python to force uv to use its own Python cache
    # Use --python 3.12 to specify a stable version (uv will download if needed)
    cmd = [
        str(ctx.uv_exe),
        "venv",
        str(venv_path),
        "--python", "3.12",
        "--managed-python",
    ]

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if result.returncode != 0:
        # Try without specific version - let uv pick the best available
        print_warn(f"uv venv with Python 3.12 failed, trying default version...")
        cmd_fallback = [
            str(ctx.uv_exe),
            "venv",
            str(venv_path),
            "--managed-python",
        ]
        result = subprocess.run(cmd_fallback, capture_output=True, text=True, timeout=300)

        if result.returncode != 0:
            # Final fallback to stdlib venv (uses system Python)
            print_warn(f"uv venv failed ({result.stderr[:100]}), using Python venv module...")
            import venv
            venv.create(venv_path, clear=True, with_pip=True)

    if not venv_python.exists():
        raise InstallError(
            ctx.current_step,
            "Failed to create virtual environment",
            hint="Check if another process is using the venv directory",
        )

    print_ok(f"Virtual environment created at {venv_path}")
    ctx.venv_python = venv_python


def step_install_package(ctx: InstallerContext, **kwargs) -> None:
    """Install the package using uv pip."""
    print_info(f"Installing from {ctx.project_root}...")

    # Install with uv pip (frozen/non-editable)
    cmd = [
        str(ctx.uv_exe),
        "pip",
        "install",
        str(ctx.project_root),
        "--python",
        str(ctx.venv_python),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)

    if result.returncode != 0:
        # Fallback to pip
        print_warn(f"uv pip failed ({result.stderr[:100]}), using standard pip...")
        pip_cmd = [
            str(ctx.venv_python),
            "-m",
            "pip",
            "install",
            str(ctx.project_root),
        ]
        result = subprocess.run(pip_cmd, capture_output=True, text=True, timeout=300)

        if result.returncode != 0:
            raise InstallError(
                ctx.current_step,
                "Package installation failed",
                hint=result.stderr[:200] if result.stderr else None,
            )

    # Verify import
    verify_cmd = [str(ctx.venv_python), "-c", f"import {PACKAGE_NAME}"]
    result = subprocess.run(verify_cmd, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        raise InstallError(ctx.current_step, "Package installed but cannot be imported")

    print_ok("Package installed")

    # Install pywin32 on Windows (required for Windows service)
    if is_windows():
        print_info("Installing pywin32 for Windows Service...")
        cmd = [
            str(ctx.uv_exe),
            "pip",
            "install",
            "pywin32>=306",
            "--python",
            str(ctx.venv_python),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode != 0:
            # Fallback to pip
            pip_cmd = [str(ctx.venv_python), "-m", "pip", "install", "pywin32>=306"]
            subprocess.run(pip_cmd, capture_output=True, timeout=120)

        # Run post-install script
        subprocess.run(
            [
                str(ctx.venv_python),
                "-m",
                "pywin32_postinstall",
                "-install",
                "-quiet",
            ],
            capture_output=True,
            timeout=60,
        )
        print_ok("pywin32 configured")

        # Configure pythonservice.exe for Windows service operation
        # pythonservice.exe needs certain DLLs and a ._pth file next to it
        _configure_pythonservice(ctx)


def step_install_service(ctx: InstallerContext, **kwargs) -> None:
    """Install and start the Windows/systemd service."""
    logger.info("step_install_service started")
    print_info("Installing service...")

    # Uninstall existing service first
    subprocess.run(
        [str(ctx.venv_python), "-m", PACKAGE_NAME, "bootstrap", "stop"],
        capture_output=True,
        timeout=30,
    )
    subprocess.run(
        [str(ctx.venv_python), "-m", PACKAGE_NAME, "bootstrap", "uninstall"],
        capture_output=True,
        timeout=30,
    )
    time.sleep(2)

    # Install service
    result = subprocess.run(
        [str(ctx.venv_python), "-m", PACKAGE_NAME, "bootstrap", "install"],
        capture_output=True,
        text=True,
        timeout=60,
    )

    if result.returncode != 0:
        logger.error(f"Service installation failed: returncode={result.returncode}")
        logger.error(f"stdout: {result.stdout}")
        logger.error(f"stderr: {result.stderr}")
        raise InstallError(
            ctx.current_step,
            "Service installation failed",
            hint=result.stderr[:200] if result.stderr else None,
        )
    logger.info("Service installed successfully")
    print_ok("Service installed")

    # Set failure recovery actions (belt-and-suspenders with daemon installer)
    if platform.system() == "Windows":
        subprocess.run(
            ["sc", "failure", SERVICE_NAME,
             "reset=", "86400", "actions=", "restart/5000/restart/10000/restart/30000"],
            capture_output=True, text=True,
        )

    # Start service
    print_info("Starting service...")
    result = subprocess.run(
        [str(ctx.venv_python), "-m", PACKAGE_NAME, "bootstrap", "start"],
        capture_output=True,
        text=True,
        timeout=60,
    )

    if result.returncode != 0:
        logger.warning(f"Service start failed: returncode={result.returncode}")
        logger.warning(f"stdout: {result.stdout}")
        logger.warning(f"stderr: {result.stderr}")
        print_warn("Service start failed - you may need to start it manually")
        ctx.warnings.append("Service not started")
    else:
        logger.info("Service started successfully")
        print_ok("Service started")


def step_configure(ctx: InstallerContext, **kwargs) -> None:
    """Run the setup wizard (which uses typer/rich now that packages are installed)."""
    print_info("Running setup wizard...")

    result = subprocess.run(
        [str(ctx.venv_python), "-m", PACKAGE_NAME, "setup", "--no-interactive"],
        capture_output=True,
        text=True,
        timeout=120,
    )

    if result.returncode != 0:
        print_warn("Setup wizard had issues - configuration may need manual setup")
        ctx.warnings.append("Configuration may need manual setup")
    else:
        print_ok("Configuration complete")


def _read_configured_port(ctx: InstallerContext) -> int:
    """Read configured port from config file.

    Returns:
        Configured port, or DEFAULT_PORT if not found.
    """
    # Config location: %LOCALAPPDATA%\claude-jsonl-mcp\config\config.json
    if is_windows():
        localappdata = os.environ.get("LOCALAPPDATA", "")
        if localappdata:
            config_file = Path(localappdata) / APP_NAME / "config" / "config.json"
        else:
            config_file = Path.home() / "AppData" / "Local" / APP_NAME / "config" / "config.json"
    elif is_macos():
        config_file = Path.home() / "Library" / "Preferences" / APP_NAME / "config.json"
    else:
        xdg_config = os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")
        config_file = Path(xdg_config) / APP_NAME / "config.json"

    if not config_file.exists():
        return ctx.config_port or DEFAULT_PORT

    try:
        with open(config_file) as f:
            config = json.load(f)
        port = config.get("server", {}).get("port", DEFAULT_PORT)
        return int(port)
    except (json.JSONDecodeError, ValueError, KeyError):
        return ctx.config_port or DEFAULT_PORT


def _prompt_user(prompt: str, choices: str = "ync") -> str:
    """Prompt user for input with retry/continue/abort options.

    Args:
        prompt: Question to ask
        choices: Valid single-character responses (default: y/n/c)

    Returns:
        User's choice as lowercase single character
    """
    while True:
        try:
            response = input(f"        {prompt} [{choices}]: ").strip().lower()
            if response and response[0] in choices:
                return response[0]
            print(f"        Please enter one of: {', '.join(choices)}")
        except EOFError:
            # Non-interactive mode
            return choices[0]  # Default to first option


def step_register_manifest(ctx: InstallerContext, **kwargs) -> None:
    """Register the daemon in ~/.claude/mcp-daemons.json manifest."""
    print_info("Registering in MCP daemons manifest...")

    manifest_path = Path.home() / ".claude" / "mcp-daemons.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    manifest: dict = {}
    if manifest_path.exists():
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f)
        except json.JSONDecodeError:
            manifest = {}

    port = _read_configured_port(ctx)
    config_path = str(ctx.project_root) if ctx.project_root else ""

    manifest[APP_NAME] = {
        "defaultPort": port,
        "configPath": config_path,
        "host": "127.0.0.1",
        "urlPath": "/sse",
    }

    try:
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
        print_ok(f"Registered in manifest: {manifest_path}")
    except Exception as e:
        print_warn(f"Could not write manifest: {e}")
        ctx.warnings.append(f"Manifest registration failed: {e}")


def step_run_tests(ctx: InstallerContext, skip: bool = False, **kwargs) -> None:
    """Run server connectivity tests."""
    logger.info(f"step_run_tests started: skip={skip}")
    if skip:
        logger.info("Tests skipped by user request")
        print_warn("Tests skipped by user")
        ctx.warnings.append("Tests skipped")
        return

    print_info("Waiting for server to start...")
    time.sleep(3)

    test_script = ctx.project_root / "scripts" / "test_server.py"
    if not test_script.exists():
        print_warn("Test script not found, skipping tests")
        return

    # Read port from config file (may differ from --port arg)
    test_port = _read_configured_port(ctx)
    if test_port != ctx.config_port:
        print_info(f"Using configured port {test_port} (from config file)")

    max_auto_retries = 3
    attempt = 0

    while True:
        attempt += 1
        result = subprocess.run(
            [
                str(ctx.venv_python),
                str(test_script),
                "--port",
                str(test_port),
                "--skip-logs",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )

        # Show verbose test results (PASS/FAIL lines)
        if result.stdout:
            for line in result.stdout.splitlines():
                if "[FAIL]" in line or "[PASS]" in line:
                    print_info(f"  {line.strip()}")

        if result.returncode == 0:
            logger.info("Server tests passed")
            print_ok("Server tests passed")
            return

        # Log test failure details
        logger.warning(f"Test attempt {attempt} failed: returncode={result.returncode}")
        logger.debug(f"stdout: {result.stdout}")
        logger.debug(f"stderr: {result.stderr}")

        if attempt < max_auto_retries:
            print_warn(f"Tests failed (attempt {attempt}/{max_auto_retries}), retrying...")
            time.sleep(3)
            continue

        # After auto-retries exhausted, prompt user
        print_warn(f"Tests failed after {max_auto_retries} attempts")
        print_info("The server may still be starting, or there may be a configuration issue.")
        print_info("")
        print_info("Options:")
        print_info("  [1] Retry - try tests again")
        print_info("  [2] Continue - finish installation (server tests will be skipped)")
        print_info("  [3] Abort - stop installation")

        try:
            choice = _prompt_user("What would you like to do?", "123")
        except KeyboardInterrupt:
            print("\n")
            ctx.warnings.append("Server tests did not pass (user aborted)")
            raise InstallError(ctx.current_step, "Installation aborted by user")

        if choice == '1':
            print_info("Retrying tests...")
            time.sleep(2)
            attempt = 0  # Reset retry counter
            continue
        elif choice == '2':
            print_warn("Continuing without passing tests")
            ctx.warnings.append("Server tests did not pass")
            return
        else:  # '3'
            raise InstallError(ctx.current_step, "Installation aborted by user")


# ============================================================
# Main Entry Point
# ============================================================


def run_installation(
    force: bool = False, port: int = DEFAULT_PORT, skip_tests: bool = False
) -> int:
    """Execute all installation steps."""
    _rotate_logs()
    logger.info(f"run_installation started: force={force}, port={port}, skip_tests={skip_tests}")
    Colors.init()
    ctx = InstallerContext()
    ctx.config_port = port

    steps: List[Tuple[str, Callable]] = [
        ("Checking privileges", step_check_privileges),
        ("Preflight checks", step_preflight),
        ("Locating project", step_locate_project),
        ("Installing uv", step_install_uv),
        (
            "Creating virtual environment",
            lambda c, **kw: step_create_venv(c, force=force, **kw),
        ),
        ("Installing package", step_install_package),
        ("Installing service", step_install_service),
        ("Configuring", step_configure),
        ("Registering manifest", step_register_manifest),
        ("Running tests", lambda c, **kw: step_run_tests(c, skip=skip_tests, **kw)),
    ]

    print("=" * 48)
    print(f"  {APP_NAME} Installer")
    print("=" * 48)

    try:
        for i, (name, step_func) in enumerate(steps, 1):
            ctx.current_step = name
            print_step(i, len(steps), name)
            step_func(ctx)
            ctx.steps_completed.append(name)

        # Success summary
        print("\n" + "=" * 48)
        print(f"  {Colors.GREEN}Installation Complete!{Colors.RESET}")
        print("=" * 48)
        print(f"\nLocations:")
        print(f"  Project:  {ctx.project_root}")
        print(f"  Venv:     {ctx.venv_path}")
        print(f"  Config:   {ctx.user_dir / 'config'}")
        print(f"\nCommands:")
        print(f"  {APP_NAME} daemon status")
        print(f"  {APP_NAME} daemon logs -f")

        if ctx.warnings:
            print(f"\n{Colors.YELLOW}Warnings:{Colors.RESET}")
            for w in ctx.warnings:
                print(f"  - {w}")

        return 0

    except InstallError as e:
        logger.error(f"InstallError at step '{e.step}': {e.message}")
        if e.hint:
            logger.error(f"Hint: {e.hint}")
        print("\n" + "=" * 48)
        print(f"  {Colors.RED}Installation Failed{Colors.RESET}")
        print("=" * 48)
        print(f"\n  Step:  {e.step}")
        print(f"  Error: {e.message}")
        if e.hint:
            print(f"  Hint:  {e.hint}")
        print(f"\n  Completed: {len(ctx.steps_completed)}/{len(steps)} steps")
        return 1

    except KeyboardInterrupt:
        logger.warning("Installation cancelled by user (Ctrl+C)")
        print(f"\n\n{Colors.YELLOW}Installation cancelled by user{Colors.RESET}")
        return 130

    except Exception as e:
        logger.exception(f"Unexpected error during installation: {e}")
        print(f"\n{Colors.RED}Unexpected error: {e}{Colors.RESET}")
        traceback.print_exc()
        return 1


def run_uninstall(
    remove_all: bool = False,
    remove_system: bool = False,
) -> int:
    """Execute uninstallation steps.

    Args:
        remove_all: Remove user data (config, logs)
        remove_system: Remove system files (uv, shared data)

    Returns:
        Exit code (0 for success)
    """
    logger.info(f"run_uninstall started: remove_all={remove_all}, remove_system={remove_system}")
    Colors.init()
    ctx = InstallerContext()

    print()
    print("=" * 48)
    print(f"  {APP_NAME} Uninstaller")
    print("=" * 48)

    try:
        # Get paths
        ctx.shared_dir, ctx.user_dir, ctx.venv_path, _ = get_paths()

        # Find venv python if it exists
        if ctx.venv_path and ctx.venv_path.exists():
            venv_python = (
                ctx.venv_path
                / ("Scripts" if is_windows() else "bin")
                / ("python.exe" if is_windows() else "python")
            )
            if venv_python.exists():
                ctx.venv_python = venv_python

        print_step(1, 4, "Stopping service")
        _stop_server_processes()
        print_ok("Service stopped (or was not running)")

        print_step(2, 4, "Removing service")
        if ctx.venv_python:
            result = subprocess.run(
                [str(ctx.venv_python), "-m", PACKAGE_NAME, "bootstrap", "uninstall"],
                capture_output=True,
                timeout=30,
            )
            if result.returncode == 0:
                print_ok("Service removed")
            else:
                print_warn("Service removal may have failed")
        else:
            # Try direct service removal on Windows
            if is_windows():
                subprocess.run(
                    ["sc", "delete", "claude-jsonl-mcp-daemon"],
                    capture_output=True,
                    timeout=30,
                )
            print_ok("Service removed (or was not installed)")

        print_step(3, 4, "Removing virtual environment")
        if ctx.venv_path and ctx.venv_path.exists():
            try:
                shutil.rmtree(ctx.venv_path)
                print_ok(f"Removed {ctx.venv_path}")
            except Exception as e:
                print_warn(f"Could not remove venv: {e}")
        else:
            print_info("Venv not found (already removed)")

        print_step(4, 4, "Cleaning up")
        removed_items = []

        if remove_all and ctx.user_dir and ctx.user_dir.exists():
            try:
                shutil.rmtree(ctx.user_dir)
                removed_items.append(f"User data: {ctx.user_dir}")
            except Exception as e:
                print_warn(f"Could not remove user data: {e}")

        if remove_system and ctx.shared_dir and ctx.shared_dir.exists():
            try:
                shutil.rmtree(ctx.shared_dir)
                removed_items.append(f"System data: {ctx.shared_dir}")
            except Exception as e:
                print_warn(f"Could not remove system data: {e}")

        if removed_items:
            for item in removed_items:
                print_ok(f"Removed {item}")
        else:
            print_info("No additional cleanup requested")

        print()
        print("=" * 48)
        print(f"  {Colors.GREEN}Uninstall Complete{Colors.RESET}")
        print("=" * 48)
        return 0

    except KeyboardInterrupt:
        logger.warning("Uninstall cancelled by user (Ctrl+C)")
        print(f"\n\n{Colors.YELLOW}Uninstall cancelled by user{Colors.RESET}")
        return 130

    except Exception as e:
        logger.exception(f"Unexpected error during uninstall: {e}")
        print(f"\n{Colors.RED}Unexpected error: {e}{Colors.RESET}")
        traceback.print_exc()
        return 1


def run_test(port: int = DEFAULT_PORT) -> int:
    """Run server connectivity tests standalone."""
    Colors.init()
    ctx = InstallerContext()
    ctx.config_port = port

    print("\n" + "=" * 48)
    print(f"  {APP_NAME} Server Test")
    print("=" * 48)

    try:
        # Locate project root
        script_dir = Path(__file__).parent.resolve()
        for candidate in [script_dir.parent, script_dir, Path.cwd()]:
            if (candidate / "pyproject.toml").exists():
                ctx.project_root = candidate
                break

        if ctx.project_root is None:
            print_error("Could not find project root (pyproject.toml)")
            return 1

        # Find venv python
        _, _, venv_path, _ = get_paths()
        venv_python = (
            venv_path
            / ("Scripts" if is_windows() else "bin")
            / ("python.exe" if is_windows() else "python")
        )

        if not venv_python.exists():
            print_error(f"Virtual environment not found at {venv_path}")
            print_info("Run 'python installer.py install' first.")
            return 1

        ctx.venv_path = venv_path
        ctx.venv_python = venv_python

        # Read configured port (may override CLI arg)
        test_port = _read_configured_port(ctx)
        if test_port != port:
            print_info(f"Using configured port {test_port} (from config file)")
            ctx.config_port = test_port

        print_step(1, 1, "Running server tests")
        step_run_tests(ctx)

        if ctx.warnings:
            print(f"\n{Colors.YELLOW}Warnings:{Colors.RESET}")
            for w in ctx.warnings:
                print(f"  - {w}")
            return 1

        return 0

    except InstallError as e:
        print_error(f"{e.message}")
        if e.hint:
            print_info(f"Hint: {e.hint}")
        return 1

    except KeyboardInterrupt:
        print(f"\n\n{Colors.YELLOW}Test cancelled by user{Colors.RESET}")
        return 130

    except Exception as e:
        logger.exception(f"Unexpected error during test: {e}")
        print(f"\n{Colors.RED}Unexpected error: {e}{Colors.RESET}")
        traceback.print_exc()
        return 1


def interactive_menu() -> tuple[str, dict]:
    """Display interactive menu and gather user choices.

    Returns:
        Tuple of (command, options_dict)
    """
    Colors.init()

    print()
    print("=" * 48)
    print(f"  {APP_NAME} Setup")
    print(f"  package:   v{detect_package_version()}  (what gets installed)")
    print(f"  installer: v{INSTALLER_VERSION}  (installer.py)")
    print("=" * 48)
    print()
    print("  Select an action:")
    print()
    print(f"    {Colors.BOLD}1{Colors.RESET}) Install (fresh installation)")
    print(f"    {Colors.BOLD}2{Colors.RESET}) Reinstall (force recreate venv)")
    print(f"    {Colors.BOLD}3{Colors.RESET}) Uninstall")
    print(f"    {Colors.BOLD}4{Colors.RESET}) Test (verify server is running)")
    print(f"    {Colors.BOLD}5{Colors.RESET}) Quit")
    print()

    while True:
        choice = input("  Enter choice [1-5]: ").strip().lower()

        if choice in ("5", "q", "quit", "exit"):
            return "quit", {}
        elif choice == "1":
            return "install", _interactive_install_options(force=False)
        elif choice == "2":
            return "install", _interactive_install_options(force=True)
        elif choice == "3":
            return "uninstall", _interactive_uninstall_options()
        elif choice == "4":
            return "test", {"port": DEFAULT_PORT}
        else:
            print(f"  {Colors.RED}Invalid choice. Please enter 1-5.{Colors.RESET}")


def _interactive_install_options(force: bool = False) -> dict:
    """Gather installation options interactively.

    Args:
        force: Whether this is a reinstall (force=True)

    Returns:
        Dict of installation options
    """
    options = {"force": force, "port": DEFAULT_PORT, "skip_tests": False}

    print()
    print("  " + "-" * 44)
    print("  Installation Options")
    print("  " + "-" * 44)

    # Port selection with validation loop
    print()
    while True:
        print(f"  Server port [{DEFAULT_PORT}]: ", end="")
        port_input = input().strip()
        if not port_input:
            break  # Use default
        try:
            port = int(port_input)
            if 1024 <= port <= 65535:
                options["port"] = port
                break
            else:
                print(f"  {Colors.YELLOW}Port must be between 1024 and 65535.{Colors.RESET}")
        except ValueError:
            print(f"  {Colors.YELLOW}Please enter a valid port number.{Colors.RESET}")

    # Skip tests option
    print()
    print("  Run connectivity tests after install? [Y/n]: ", end="")
    while True:
        test_input = input().strip().lower()
        if test_input in ("", "y", "yes"):
            break
        elif test_input in ("n", "no"):
            options["skip_tests"] = True
            break
        else:
            print(f"  {Colors.YELLOW}Please enter y or n.{Colors.RESET}")
            print("  Run connectivity tests after install? [Y/n]: ", end="")

    return options


def _interactive_uninstall_options() -> dict:
    """Gather uninstall options interactively.

    Returns:
        Dict of uninstall options
    """
    options = {"remove_all": False, "remove_system": False}

    print()
    print("  " + "-" * 44)
    print("  Uninstall Options")
    print("  " + "-" * 44)

    # Remove user data
    print()
    print("  Remove user data (config, logs)? [y/N]: ", end="")
    while True:
        user_input = input().strip().lower()
        if user_input in ("", "n", "no"):
            break
        elif user_input in ("y", "yes"):
            options["remove_all"] = True
            break
        else:
            print(f"  {Colors.YELLOW}Please enter y or n.{Colors.RESET}")
            print("  Remove user data (config, logs)? [y/N]: ", end="")

    # Remove system files (requires admin)
    print()
    print("  Remove system files (uv, shared data)? [y/N]: ", end="")
    while True:
        system_input = input().strip().lower()
        if system_input in ("", "n", "no"):
            break
        elif system_input in ("y", "yes"):
            options["remove_system"] = True
            break
        else:
            print(f"  {Colors.YELLOW}Please enter y or n.{Colors.RESET}")
            print("  Remove system files (uv, shared data)? [y/N]: ", end="")

    # Confirmation
    print()
    print(f"  {Colors.YELLOW}This will stop and remove the service.{Colors.RESET}")
    if options["remove_all"]:
        print(f"  {Colors.YELLOW}User data will be deleted.{Colors.RESET}")
    if options["remove_system"]:
        print(f"  {Colors.YELLOW}System files will be deleted.{Colors.RESET}")
    print()
    print("  Continue with uninstall? [y/N]: ", end="")
    while True:
        confirm = input().strip().lower()
        if confirm in ("", "n", "no"):
            return {"cancelled": True}
        elif confirm in ("y", "yes"):
            break
        else:
            print(f"  {Colors.YELLOW}Please enter y or n.{Colors.RESET}")
            print("  Continue with uninstall? [y/N]: ", end="")

    return options


def run_interactive_loop() -> int:
    """Menu loop: every action returns to the main menu until Quit.

    Pre-v1.1.0 the installer ran ONE menu action and exited -- an aborted
    install left the user relaunching the script just to reach Uninstall
    or Test. Now each action's outcome is shown, a keypress returns to the
    menu, and only Quit (or Ctrl+C at the menu) leaves. Per-action errors
    are caught and reported, then the menu resumes -- a failed action must
    never kill the menu.

    Returns the exit code of the last action that ran (0 if none ran).
    """
    last_code = 0
    while True:
        command, options = interactive_menu()
        logger.info(f"Interactive menu returned: command={command}, options={options}")

        if command == "quit":
            logger.info("User chose to quit")
            print("\n  Goodbye!")
            return last_code

        try:
            if command == "install":
                if options.get("cancelled"):
                    logger.info("Installation cancelled by user")
                    print(f"\n  {Colors.YELLOW}Installation cancelled.{Colors.RESET}")
                else:
                    logger.info(f"Starting installation with options: {options}")
                    last_code = run_installation(
                        force=options.get("force", False),
                        port=options.get("port", DEFAULT_PORT),
                        skip_tests=options.get("skip_tests", False),
                    )
            elif command == "uninstall":
                if options.get("cancelled"):
                    logger.info("Uninstall cancelled by user")
                    print(f"\n  {Colors.YELLOW}Uninstall cancelled.{Colors.RESET}")
                else:
                    logger.info(f"Starting uninstall with options: {options}")
                    last_code = run_uninstall(
                        remove_all=options.get("remove_all", False),
                        remove_system=options.get("remove_system", False),
                    )
            elif command == "test":
                logger.info("Starting standalone test")
                last_code = run_test(port=options.get("port", DEFAULT_PORT))
        except KeyboardInterrupt:
            logger.warning(f"Action '{command}' interrupted by user (Ctrl+C)")
            print(f"\n\n  {Colors.YELLOW}Action cancelled (Ctrl+C){Colors.RESET}")
            last_code = 130
        except Exception as e:
            logger.exception(f"Action '{command}' failed: {e}")
            print(f"\n  {Colors.RED}Action failed: {e}{Colors.RESET}")
            print(f"  See {_log_file} for details.")
            last_code = 1

        print()
        try:
            input("  Press Enter to return to the menu...")
        except EOFError:
            # stdin closed under us (headless run) -- the menu cannot
            # continue; leave with the last action's code.
            logger.warning("stdin EOF at menu-return prompt; leaving menu loop")
            return last_code


def main() -> None:
    """Main entry point with comprehensive exception handling."""
    exit_code = 1  # Default to failure
    skip_exit_pause = False  # Set after a deliberate menu Quit

    try:
        logger.info("main() started")
        logger.debug(f"sys.argv: {sys.argv}")

        parser = argparse.ArgumentParser(
            description=f"{APP_NAME} Setup",
            formatter_class=argparse.RawDescriptionHelpFormatter,
            epilog=textwrap.dedent(
                """
                Examples:
                  python installer.py                      # Interactive mode
                  python installer.py install              # Install with defaults
                  python installer.py install --force      # Force reinstall
                  python installer.py install --port 8423  # Custom port
                  python installer.py uninstall            # Uninstall
                  python installer.py uninstall --all      # Uninstall and remove data
                  python installer.py test                 # Verify server is running
                  python installer.py test --port 8423     # Test with custom port
            """
            ),
        )

        parser.add_argument(
            "--version",
            action="version",
            version=(
                f"{APP_NAME} installer v{INSTALLER_VERSION} "
                f"(installs package v{detect_package_version()})"
            ),
        )

        subparsers = parser.add_subparsers(dest="command", help="Command to run")

        # Install command
        install_parser = subparsers.add_parser("install", help=f"Install {APP_NAME}")
        install_parser.add_argument(
            "--force", "-f", action="store_true", help="Force reinstall"
        )
        install_parser.add_argument(
            "--port", "-p", type=int, default=DEFAULT_PORT, help="Daemon port"
        )
        install_parser.add_argument(
            "--skip-tests", action="store_true", help="Skip server tests"
        )

        # Uninstall command
        uninstall_parser = subparsers.add_parser("uninstall", help=f"Uninstall {APP_NAME}")
        uninstall_parser.add_argument(
            "--all", "-a", dest="remove_all", action="store_true",
            help="Remove user data (config, logs)"
        )
        uninstall_parser.add_argument(
            "--system", "-s", dest="remove_system", action="store_true",
            help="Remove system files (uv, shared data)"
        )

        # Test command
        test_parser = subparsers.add_parser("test", help="Verify server is running")
        test_parser.add_argument(
            "--port", "-p", type=int, default=DEFAULT_PORT, help="Server port to test"
        )

        args = parser.parse_args()
        logger.info(f"Parsed command: {args.command}")

        # Interactive mode if no command specified and stdin is a terminal
        if args.command is None and sys.stdin.isatty():
            logger.info("Entering interactive mode (menu loop)")
            exit_code = run_interactive_loop()
            # The user quit the menu deliberately after seeing each
            # action's outcome -- a second "Press Enter to close" would
            # just be a nag.
            skip_exit_pause = True
        elif args.command == "install":
            logger.info(f"CLI install: force={args.force}, port={args.port}, skip_tests={args.skip_tests}")
            exit_code = run_installation(
                force=args.force,
                port=args.port,
                skip_tests=args.skip_tests,
            )
        elif args.command == "uninstall":
            logger.info(f"CLI uninstall: remove_all={args.remove_all}, remove_system={args.remove_system}")
            exit_code = run_uninstall(
                remove_all=args.remove_all,
                remove_system=args.remove_system,
            )
        elif args.command == "test":
            logger.info(f"CLI test: port={args.port}")
            exit_code = run_test(port=args.port)
        elif args.command is None:
            # Non-interactive mode with no command - default to install
            logger.info("Non-interactive mode, defaulting to install")
            exit_code = run_installation()
        else:
            parser.print_help()
            exit_code = 0

        logger.info(f"Operation completed with exit_code={exit_code}")

    except SystemExit as e:
        # argparse exits itself for --help / --version / bad args. Honor
        # its code and skip the close-pause (pre-v1.1.0 the finally block
        # replaced argparse's exit code with the default 1 and nagged for
        # a keypress after --help).
        exit_code = 0 if e.code is None else e.code
        skip_exit_pause = True

    except KeyboardInterrupt:
        logger.warning("Interrupted by user (Ctrl+C)")
        print(f"\n\n{Colors.YELLOW}Operation cancelled by user{Colors.RESET}")
        exit_code = 130

    except Exception as e:
        # Catch-all for any unhandled exceptions
        logger.exception(f"Unhandled exception in main: {e}")
        print(f"\n{Colors.RED}Unexpected error: {e}{Colors.RESET}")
        print(f"\nSee {_log_file} for details.")
        traceback.print_exc()
        exit_code = 1

    finally:
        logger.info(f"Exiting with code {exit_code}")
        logger.info("=" * 60)

        # Pause before exit (unless stdin is not a terminal, or the user
        # already quit the menu loop deliberately)
        if sys.stdin.isatty() and not skip_exit_pause:
            print("\n" + "=" * 48)
            try:
                input("Press Enter to close...")
            except EOFError:
                pass  # stdin closed (headless/piped run) -- don't crash on exit

        sys.exit(exit_code)


if __name__ == "__main__":
    main()
