# [TEMPLATE:FILE id=01KR6N6EXKYG0BZZZXZ8NTRAS7]
"""Installation pipeline steps and run_* entry points.

Contains all step_* functions for the installation pipeline, plus
run_installation, run_uninstall, and run_test top-level commands.

IMPORTANT: This file uses ONLY Python stdlib. No third-party imports.
"""
from __future__ import annotations

import ctypes
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import traceback
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from installer._core import (
    APP_NAME,
    DEFAULT_PORT,
    PACKAGE_NAME,
    SERVICE_NAME,
    Colors,
    InstallError,
    InstallerContext,
    _find_project_root,
    _load_service_tree,
    _print_header,
    _prompt_user,
    _read_port_from_config,
    _robust_rmtree,
    _rotate_logs,
    _run_bootstrap,
    _stop_server_processes,
    _venv_python_path,
    get_paths,
    grant_service_control,
    is_admin,
    is_windows,
    logger,
    print_error,
    print_info,
    print_ok,
    print_step,
    print_warn,
    require_log_redaction,
)


def step_check_privileges(ctx: InstallerContext, **kwargs) -> None:
    """Check for admin privileges on Windows."""
    if is_windows() and not is_admin():
        raise InstallError(
            ctx.current_step,
            "Administrator privileges required",
            hint="Right-click setup.bat and select 'Run as administrator'",
        )
    print_ok("Running with appropriate privileges")


def step_preflight(ctx: InstallerContext, **kwargs) -> None:
    """Run preflight checks: disk space, permissions, Python version."""
    major, minor = sys.version_info[:2]
    if major < 3 or (major == 3 and minor < 10):
        raise InstallError(
            ctx.current_step,
            f"Python 3.10+ required, found {major}.{minor}",
            hint="Install Python 3.10 or newer from python.org",
        )
    print_ok(f"Python {major}.{minor}.{sys.version_info.micro}")

    # Check disk space (need ~500MB)
    paths = get_paths()
    user_dir = paths.user_dir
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

    paths = get_paths()
    ctx.shared_dir = paths.shared_dir
    ctx.user_dir = paths.user_dir
    ctx.venv_path = paths.venv_path


def step_locate_project(ctx: InstallerContext, **kwargs) -> None:
    """Find the project source directory."""
    ctx.project_root = _find_project_root()
    if ctx.project_root is None:
        raise InstallError(
            ctx.current_step,
            "Could not find pyproject.toml",
            hint="Run installer from the project directory",
        )
    print_ok(f"Found project at {ctx.project_root}")

    if ctx.service_tree is None:
        if ctx.editable:
            print_warn("Editable install from this checkout: the service runs whatever it holds. "
                       "Pass --service-tree <path> to run it from a clone that moves only at promote.")
        return
    # The editable service runs from a separate clone detached at the promoted primary SHA,
    # so this checkout stays an ordinary work checkout. Every later step installs from it.
    try:
        service_tree = _load_service_tree()
        record = service_tree.prepare(ctx.service_tree, ctx.project_root)
        service_tree.write_record(ctx.user_dir, record)
    except Exception as e:  # ServiceTreeError, a missing service_tree.py, a failed git call
        raise InstallError(ctx.current_step, f"Service tree refused: {e}",
                           hint="Give a new path (it is cloned) or a clean clone of this repository; "
                                "never a worktree") from e
    ctx.project_root = Path(record["path"])
    print_ok(f"Service tree {record['path']} at origin/{record['primary']} {record['sha'][:12]}")


def step_install_uv(ctx: InstallerContext, **kwargs) -> None:
    """Download and install uv package manager."""
    uv_dir = ctx.shared_dir / "uv"
    uv_exe = uv_dir / ("uv.exe" if is_windows() else "uv")

    if uv_exe.exists():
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

    uv_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmpdir:
        archive_path = Path(tmpdir) / binary
        try:
            urllib.request.urlretrieve(url, archive_path)
        except Exception as e:
            raise InstallError(ctx.current_step, f"Failed to download uv: {e}")

        try:
            if binary.endswith(".zip"):
                with zipfile.ZipFile(archive_path) as zf:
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

    if not is_windows():
        uv_exe.chmod(0o755)

    result = subprocess.run(
        [str(uv_exe), "--version"], capture_output=True, text=True, timeout=10
    )
    if result.returncode != 0:
        raise InstallError(ctx.current_step, "uv installation verification failed")

    print_ok(f"uv installed: {result.stdout.strip()}")
    ctx.uv_exe = uv_exe


def _configure_pythonservice(ctx: InstallerContext) -> None:
    """Configure pythonservice.exe for Windows service operation (ADR-018).

    Copies required DLLs and creates a pythonXY._pth file so
    pythonservice.exe can find Python stdlib and the application's packages.

    The ._pth file REPLACES the entire sys.path -- it must include both
    the base Python stdlib (for 'encodings', 'os', etc.) and the venv's
    site-packages. Without stdlib paths, Py_Initialize() crashes with
    'No module named encodings' before any application code runs.

    Only pythonXY._pth (matching the DLL name) is recognized by CPython's
    embedded interpreter path resolution. Other variants like
    pythonservice._pth or python._pth have no effect.
    """
    if ctx.venv_path is None or ctx.venv_python is None:
        return

    venv_path = ctx.venv_path

    # Determine Python version from venv
    result = subprocess.run(
        [str(ctx.venv_python), "-c",
         "import sys; print(f'{sys.version_info.major}{sys.version_info.minor}')"],
        capture_output=True, text=True, timeout=10,
    )
    if result.returncode != 0:
        print_warn("Could not determine Python version for pythonservice configuration")
        return

    py_ver = result.stdout.strip()  # e.g., "312"
    print_info(f"Configuring pythonservice.exe for Python {py_ver[0]}.{py_ver[1:]}...")

    # Get base Python directory from pyvenv.cfg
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

    # 1. Copy core Python DLLs from base Python to venv root (ADR-015 C2)
    for dll_file in base_python_dir.glob("python3*.dll"):
        dst = venv_path / dll_file.name
        if not dst.exists():
            shutil.copy2(dll_file, dst)
            print_info(f"  Copied {dll_file.name}")

    # 1b. Copy vcruntime DLLs if present (ADR-015 C7)
    for vcrt_name in ["vcruntime140.dll", "vcruntime140_1.dll"]:
        vcrt_file = base_python_dir / vcrt_name
        if vcrt_file.exists():
            dst = venv_path / vcrt_name
            if not dst.exists():
                shutil.copy2(vcrt_file, dst)
                print_info(f"  Copied {vcrt_name}")

    # 2. Copy pythonservice.exe from site-packages/win32 to venv root
    pythonservice_src = venv_path / "Lib" / "site-packages" / "win32" / "pythonservice.exe"
    pythonservice_dst = venv_path / "pythonservice.exe"
    if pythonservice_src.exists() and not pythonservice_dst.exists():
        shutil.copy2(pythonservice_src, pythonservice_dst)
        print_info("  Copied pythonservice.exe")

    # 3. Copy pywin32 DLLs from site-packages to venv root (ADR-015 C3)
    pywin32_system32 = venv_path / "Lib" / "site-packages" / "pywin32_system32"
    for dll_name in [f"pythoncom{py_ver}.dll", f"pywintypes{py_ver}.dll"]:
        src = pywin32_system32 / dll_name
        dst = venv_path / dll_name
        if src.exists() and not dst.exists():
            shutil.copy2(src, dst)
            print_info(f"  Copied {dll_name}")

    # 4. Create pythonXY._pth file (ADR-018)
    #
    # The ._pth file REPLACES the entire sys.path for pythonservice.exe.
    # It must contain:
    #   - Base Python stdlib paths (absolute -- they live outside the venv)
    #   - Venv-local paths (relative -- resolved from the ._pth file location)
    #
    # Only pythonXY._pth is recognized (must match the DLL name).
    # pythonservice._pth and python._pth have NO effect.

    pth_lines = []

    # Base Python stdlib (absolute paths -- these live outside the venv)
    base_python_str = str(base_python_dir).replace("/", "\\")
    zip_file = base_python_dir / f"python{py_ver}.zip"
    if zip_file.exists():
        pth_lines.append(str(zip_file).replace("/", "\\"))
    stdlib_dir = base_python_dir / "Lib"
    if stdlib_dir.exists():
        pth_lines.append(f"{base_python_str}\\Lib")
    dlls_dir = base_python_dir / "DLLs"
    if dlls_dir.exists():
        pth_lines.append(f"{base_python_str}\\DLLs")

    # Venv-local paths (relative to venv root where the ._pth file lives)
    pth_lines.append(".")
    pth_lines.append("Lib\\site-packages")
    pth_lines.append("Lib\\site-packages\\win32")
    pth_lines.append("Lib\\site-packages\\win32\\lib")
    pth_lines.append("Lib\\site-packages\\Pythonwin")

    # For editable installs, add the source path directly to ._pth so
    # pythonservice.exe can find the package without relying on .pth file
    # processing (which may not work in all embedded/service contexts)
    if ctx.editable and ctx.project_root:
        src_dir = ctx.project_root / "src"
        if src_dir.exists():
            pth_lines.append(str(src_dir).replace("/", "\\"))
            print_info(f"  Added editable source path: {src_dir}")

    pth_lines.append("import site")

    pth_file = venv_path / f"python{py_ver}._pth"
    pth_file.write_text("\n".join(pth_lines) + "\n", encoding="utf-8")

    print_info(f"  Created {pth_file.name}")
    print_ok("pythonservice.exe configured")


def _validate_venv(venv_path: Path) -> tuple:
    """Validate that a venv is healthy and usable.

    Returns:
        Tuple of (is_valid: bool, reason_if_invalid: str)
    """
    venv_python = _venv_python_path(venv_path)
    pyvenv_cfg = venv_path / "pyvenv.cfg"

    if not venv_python.exists():
        return False, "venv python executable missing"

    if not pyvenv_cfg.exists():
        return False, "pyvenv.cfg missing"

    try:
        cfg_content = pyvenv_cfg.read_text()
        base_python_dir = None
        for line in cfg_content.splitlines():
            if line.startswith("home"):
                parts = line.split("=", 1)
                if len(parts) == 2:
                    base_python_dir = parts[1].strip()
                break

        if not base_python_dir:
            return False, "cannot parse pyvenv.cfg (no home)"

        base_path = Path(base_python_dir)
        if not base_path.exists():
            return False, f"base Python no longer exists: {base_python_dir}"

    except Exception as e:
        return False, f"error reading pyvenv.cfg: {e}"

    return True, ""


def step_create_venv(ctx: InstallerContext, force: bool = False, **kwargs) -> None:
    """Create virtual environment using uv with --managed-python."""
    if ctx.venv_path is None:
        raise InstallError(ctx.current_step, "venv_path not set in context")

    venv_path = ctx.venv_path
    venv_python = _venv_python_path(venv_path)

    need_create = False
    need_remove = False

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

    if need_remove and venv_path.exists():
        _stop_server_processes()
        if _robust_rmtree(venv_path):
            print_info("Removed old venv")
        else:
            raise InstallError(
                ctx.current_step,
                f"Cannot remove existing venv at {venv_path}",
                hint="A process may still be locking files. Close any terminals or editors using the venv and retry.",
            )

    if not need_create:
        return

    # Create venv with uv using managed Python (ADR-010)
    # --managed-python ensures venv is independent of installer's Python
    print_info("Creating virtual environment with uv-managed Python...")
    cmd = [
        str(ctx.uv_exe), "venv", str(venv_path),
        "--python", "3.12", "--managed-python",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)

    if result.returncode != 0:
        print_warn("uv venv with Python 3.12 failed, trying default version...")
        cmd_fallback = [
            str(ctx.uv_exe), "venv", str(venv_path), "--managed-python",
        ]
        result = subprocess.run(cmd_fallback, capture_output=True, text=True, timeout=300)

        if result.returncode != 0:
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
    """Install the package using uv pip.

    Normal mode: --reinstall to copy code into venv site-packages.
    Editable mode: -e to link venv to source tree for live editing.

    Editable Install (Development Mode):
        When ctx.editable is True, the package is installed with ``pip install -e``.
        This creates a .pth file in site-packages pointing to the source tree,
        so source changes are reflected immediately without reinstalling.

        For Windows Service compatibility, the source path is also added to the
        pythonXY._pth file (see _configure_pythonservice) because pythonservice.exe
        does not reliably process .pth files from site-packages.

        Agent workflow after editable install:
        - Edit source files -> changes are live (no reinstall needed)
        - Run server directly (no admin required):
            <venv>/Scripts/python.exe -c "from PACKAGE_NAME.mcp.server import main; main()"
        - Restart service if running (requires admin):
            sc stop APP_NAME-daemon && sc start APP_NAME-daemon
    """
    if ctx.editable:
        print_info(f"Installing (editable/dev) from {ctx.project_root}...")
        cmd = [
            str(ctx.uv_exe), "pip", "install", "-e",
            str(ctx.project_root), "--python", str(ctx.venv_python),
        ]
    else:
        print_info(f"Installing from {ctx.project_root}...")
        cmd = [
            str(ctx.uv_exe), "pip", "install", "--reinstall",
            str(ctx.project_root), "--python", str(ctx.venv_python),
        ]

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)

    if result.returncode != 0:
        print_warn(f"uv pip failed ({result.stderr[:100]}), using standard pip...")
        if ctx.editable:
            pip_cmd = [
                str(ctx.venv_python), "-m", "pip", "install",
                "-e", str(ctx.project_root),
            ]
        else:
            pip_cmd = [
                str(ctx.venv_python), "-m", "pip", "install",
                "--force-reinstall", str(ctx.project_root),
            ]
        result = subprocess.run(pip_cmd, capture_output=True, text=True, timeout=300)
        if result.returncode != 0:
            raise InstallError(
                ctx.current_step, "Package installation failed",
                hint=result.stderr[:200] if result.stderr else None,
            )

    # Verify import
    verify_cmd = [str(ctx.venv_python), "-c", f"import {PACKAGE_NAME}"]
    result = subprocess.run(verify_cmd, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        raise InstallError(ctx.current_step, "Package installed but cannot be imported")

    if ctx.editable:
        print_ok(f"Package installed (editable -> {ctx.project_root})")
        print_info("Source changes will be reflected immediately (restart service to apply)")
    else:
        # Verify not installed as editable (production installs must be non-editable)
        if not verify_not_editable(ctx.venv_path):
            raise InstallError(
                ctx.current_step,
                "Package is installed as editable (pip install -e)",
                hint="Reinstall without -e flag. Editable installs add the developer's "
                     "source directory to sys.path, which LocalSystem cannot access.",
            )
        print_ok("Package installed")

    # Install pywin32 on Windows (required for Windows service)
    if is_windows():
        print_info("Installing pywin32 for Windows Service...")
        cmd = [
            str(ctx.uv_exe), "pip", "install", "pywin32>=306",
            "--python", str(ctx.venv_python),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode != 0:
            pip_cmd = [str(ctx.venv_python), "-m", "pip", "install", "pywin32>=306"]
            subprocess.run(pip_cmd, capture_output=True, timeout=120)

        # Run post-install script
        subprocess.run(
            [str(ctx.venv_python), "-m", "pywin32_postinstall", "-install", "-quiet"],
            capture_output=True, timeout=60,
        )
        print_ok("pywin32 configured")

        # Configure pythonservice.exe DLLs and ._pth files (GAP-5, BUG-08)
        _configure_pythonservice(ctx)


def verify_not_editable(venv_dir: Path) -> bool:
    """Verify the package is NOT installed as editable.

    Editable installs add the developer's source directory to sys.path.
    On Windows, LocalSystem cannot access user home directories, so the
    Windows service fails to import the package. This guard catches
    accidental editable installs before they cause runtime failures.

    Args:
        venv_dir: Path to the virtual environment directory

    Returns:
        True if the package is a normal (non-editable) install, False if editable
    """
    print_info("Checking package is not editable...")

    if is_windows():
        python_path = venv_dir / "Scripts" / "python.exe"
    else:
        python_path = venv_dir / "bin" / "python"

    check_script = (
        "import importlib.metadata, json, sys; "
        f"d = importlib.metadata.distribution('{PACKAGE_NAME}').read_text('direct_url.json'); "
        "sys.exit(1) if d and json.loads(d).get('dir_info', {}).get('editable') else sys.exit(0)"
    )

    try:
        result = subprocess.run(
            [str(python_path), "-c", check_script],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode == 0:
            print_ok("Package is a normal (non-editable) install")
            return True
        else:
            print_error(
                "Package is installed as EDITABLE. This will break the "
                "Windows service."
            )
            print_info("The package must be installed without -e flag.")
            return False
    except subprocess.TimeoutExpired:
        print_warn("Editable check timed out, skipping")
        return True  # Don't block install on timeout
    except Exception as e:
        print_warn(f"Editable check error: {e}")
        return True  # Don't block install on unexpected errors


def step_install_service(ctx: InstallerContext, **kwargs) -> None:
    """Install and start the Windows/systemd service.

    Idempotent: kills existing processes, removes stale registrations,
    installs fresh, starts, and verifies the server is actually listening.
    """
    logger.info("step_install_service started")

    # 1. Stop existing service (canonical stop)
    print_info("Stopping existing service (if running)...")
    from installer._service_tools import run_stop_service; run_stop_service()

    # 2. Rotate logs (version checkpoint — fresh logs from this install)
    print_info("Rotating log files...")
    _rotate_logs()

    # 3. Remove old registration (best-effort)
    # _run_bootstrap auto-injects --force for 'uninstall' (see _core.py
    # _BOOTSTRAP_FORCE_SUBCOMMANDS). 120s timeout accommodates Windows
    # SCM service removal latency.
    print_info("Removing old service registration...")
    _run_bootstrap(ctx.venv_python, "uninstall", timeout=120)
    print_ok("Old registration cleared")
    time.sleep(2)

    # 4. Register new service
    # _run_bootstrap auto-injects --force for 'install' (see _core.py
    # _BOOTSTRAP_FORCE_SUBCOMMANDS).
    print_info("Registering new service...")
    ok, output = _run_bootstrap(ctx.venv_python, "install", timeout=60)
    if not ok:
        raise InstallError(
            ctx.current_step, "Service installation failed",
            hint=output[:300] if output else None,
        )
    print_ok("Service registered")

    # 4b. Let the installing user start and stop it without elevation
    # (the default descriptor reserves both for SYSTEM and Administrators).
    # A failed grant leaves a working service an elevated shell can start: warn.
    if is_windows():
        granted, message = grant_service_control(SERVICE_NAME)
        if granted:
            print_ok(f"Service control: {message}")
        else:
            print_warn(f"Service control: {message}")
            ctx.warnings.append("Starting/stopping the service will need an elevated shell")

    # 5. Start service (canonical start)
    from installer._service_tools import run_start_service; run_start_service()

    # 6. Verify the server is actually listening (post-start health check)
    test_port = _read_configured_port(ctx)
    print_info(f"Verifying server is listening on port {test_port}...")
    server_up = False
    for attempt in range(6):  # up to 30 seconds
        time.sleep(5)
        try:
            # `localhost`, not the literal: a daemon on the IPv6 loopback is
            # invisible to an AF_INET socket and would read as never starting.
            with socket.create_connection(("localhost", test_port), timeout=2):
                server_up = True
                break
        except (ConnectionRefusedError, TimeoutError, OSError):
            logger.debug(f"Port check attempt {attempt + 1}/6: not yet listening")
    if server_up:
        print_ok(f"Server is listening on port {test_port}")
    else:
        print_warn(f"Server not detected on port {test_port} after 30s")
        ctx.warnings.append("Server may not be running - check logs")


def step_configure(ctx: InstallerContext, **kwargs) -> None:
    """Generate config file, prompting if one already exists."""
    paths = get_paths()
    config_dir = paths.config_dir

    # Check for existing config
    existing_config = None
    for filename in [f"{APP_NAME}.config.json", "config.json"]:
        candidate = config_dir / filename
        if candidate.exists():
            existing_config = candidate
            break

    if existing_config is not None:
        print_warn(f"Existing config found: {existing_config}")
        choice = _prompt_user("Overwrite with new defaults?", "yn")
        if choice == "n":
            print_ok("Keeping existing config")
            return
        # Rotate backups (keep max 3)
        import glob
        backup_pattern = str(existing_config.parent / existing_config.stem) + ".backup-*"
        existing_backups = sorted(glob.glob(backup_pattern), reverse=True)
        while len(existing_backups) >= 3:
            old = existing_backups.pop()
            try:
                Path(old).unlink()
            except OSError:
                pass
        backup_name = existing_config.stem + f".backup-{time.strftime('%Y%m%d-%H%M%S')}.json"
        backup_path = existing_config.parent / backup_name
        shutil.copy2(existing_config, backup_path)
        print_ok(f"Old config backed up: {backup_path.name}")

    # Generate new config via CLI
    print_info("Generating default config...")
    try:
        result = subprocess.run(
            [str(ctx.venv_python), "-m", PACKAGE_NAME, "setup", "--no-interactive"],
            capture_output=True, text=True, timeout=120,
        )
        if result.returncode != 0:
            print_warn("Config generation had issues - may need manual setup")
            ctx.warnings.append("Configuration may need manual setup")
        else:
            print_ok("Configuration complete")
    except subprocess.TimeoutExpired:
        print_warn("Config generation timed out")
        ctx.warnings.append("Config generation timed out")


def _read_configured_port(ctx: InstallerContext) -> int:
    """Read configured port from config file. Falls back to DEFAULT_PORT."""
    paths = get_paths()
    return _read_port_from_config(paths.config_dir)



def _display_test_results(json_output: str) -> tuple:
    """Parse and display test results from test_server.py JSON output.

    Args:
        json_output: JSON string from test_server.py --json

    Returns:
        Tuple of (all_passed: bool, passed_count: int, total_count: int)
    """
    try:
        data = json.loads(json_output)
    except (json.JSONDecodeError, ValueError):
        print_warn("Could not parse test results")
        return False, 0, 0

    tests = data.get("tests", [])
    summary = data.get("summary", {})
    passed_count = summary.get("passed", 0)
    total_count = summary.get("total", 0)
    all_passed = summary.get("success", False)

    for test in tests:
        name = test.get("name", "Unknown")
        passed = test.get("passed", False)
        message = test.get("message", "")
        details = test.get("details", {})

        if passed:
            print_ok(f"{name}: {message}")
        else:
            print_error(f"{name}: {message}")
            # Show failure details
            for key, val in details.items():
                if key not in ("host",):  # Skip redundant fields
                    print_info(f"    {key}: {val}")

    print()
    if all_passed:
        print_ok(f"All tests passed ({passed_count}/{total_count})")
    else:
        print_warn(f"Tests: {passed_count}/{total_count} passed")

    return all_passed, passed_count, total_count


def step_register_mcp(ctx: InstallerContext, **kwargs) -> None:
    """Register MCP server in Claude Code CLI config (~/.claude.json)."""
    configure_script = ctx.project_root / "scripts" / "configure_claude_code.py"
    if not configure_script.exists():
        print_warn("configure_claude_code.py not found, skipping MCP registration")
        ctx.warnings.append("MCP server not registered in Claude Code CLI")
        return

    test_port = _read_configured_port(ctx)
    print_info(f"Registering {APP_NAME} MCP server (port {test_port})...")
    try:
        result = subprocess.run(
            [str(ctx.venv_python), str(configure_script), "--port", str(test_port)],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode == 0:
            print_ok("MCP server registered in Claude Code CLI")
        else:
            print_warn("MCP registration had issues")
            if result.stderr:
                logger.warning(f"configure_claude_code stderr: {result.stderr[:200]}")
            ctx.warnings.append("MCP server registration may need manual setup")
    except subprocess.TimeoutExpired:
        print_warn("MCP registration timed out")
        ctx.warnings.append("MCP server registration timed out")
    except Exception as e:
        print_warn(f"MCP registration error: {e}")
        ctx.warnings.append("MCP server registration failed")


def step_run_tests(ctx: InstallerContext, skip: bool = False, standalone: bool = False, **kwargs) -> None:
    """Run server connectivity tests with verbose per-test results.

    Args:
        ctx: Installer context with project_root, venv_python, config_port.
        skip: Skip tests entirely (used during install with --skip-tests).
        standalone: True when called from menu "Test Server" or CLI "test".
            Changes the retry prompt to omit install-specific language.
    """
    if skip:
        print_warn("Tests skipped by user")
        ctx.warnings.append("Tests skipped")
        return

    if not standalone:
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
        print_info(f"Running tests (attempt {attempt})...")
        try:
            result = subprocess.run(
                [str(ctx.venv_python), str(test_script),
                 "--port", str(test_port), "--no-prompt", "--json"],
                capture_output=True, text=True, timeout=30,
            )
        except subprocess.TimeoutExpired:
            print_warn("Test script timed out")
            result = type('R', (), {'returncode': 1, 'stdout': '', 'stderr': ''})()

        # Parse and display results
        if result.stdout.strip():
            all_passed, passed, total = _display_test_results(result.stdout)
        else:
            all_passed = False
            if result.stderr:
                print_error(f"Test error: {result.stderr[:200]}")

        if all_passed:
            return

        if attempt < max_auto_retries:
            print_warn("Retrying in 5 seconds...")
            time.sleep(5)
            continue

        # After auto-retries exhausted, prompt user
        print()
        print_warn(f"Tests did not pass after {max_auto_retries} attempts")
        print_info("The server may still be starting, or there may be a configuration issue.")
        print_info("")
        print_info("Options:")
        print()
        print(f"    {Colors.BOLD}1{Colors.RESET}) Retry - try tests again")
        print(f"    {Colors.BOLD}2{Colors.RESET}) Done  - return to menu")
        print()

        while True:
            try:
                choice = input("  Enter choice (1-2): ").strip()
            except KeyboardInterrupt:
                print("\n")
                if not standalone:
                    ctx.warnings.append("Server tests did not pass")
                return

            if choice == '1':
                print_info("Retrying tests...")
                time.sleep(2)
                attempt = 0
                break
            elif choice == '2':
                if not standalone:
                    ctx.warnings.append("Server tests did not pass")
                return
            else:
                print(f"  {Colors.RED}Invalid choice. Please enter 1-2.{Colors.RESET}")


# ============================================================
# Main Entry Point
# ============================================================


def run_installation(
    force: bool = False, port: int = DEFAULT_PORT, skip_tests: bool = False,
    editable: bool = False, service_tree: Optional[Path] = None,
) -> int:
    """Execute all installation steps.

    ``service_tree`` (editable only): install from that separate clone, created or reused and
    detached at origin's primary branch, instead of from this checkout (scripts/service_tree.py).
    """

    ctx = InstallerContext()
    ctx.editable = editable
    ctx.service_tree = Path(service_tree) if service_tree else None
    ctx.config_port = port

    steps: List[Tuple[str, Callable]] = [
        ("Checking privileges", step_check_privileges),
        ("Preflight checks", step_preflight),
        ("Locating project", step_locate_project),
        ("Installing uv", step_install_uv),
        ("Creating virtual environment", lambda c, **kw: step_create_venv(c, force=force, **kw)),
        ("Installing package", step_install_package),
        ("Configuring", step_configure),          # Config BEFORE service start
        ("Installing service", step_install_service),
        ("Registering MCP server", step_register_mcp),
        ("Running tests", lambda c, **kw: step_run_tests(c, skip=skip_tests, **kw)),
    ]

    _print_header(f"{APP_NAME} Installer", newline_before=False)

    if require_log_redaction() != 0:  # before step 1: nothing installed, nothing registered
        return 1

    try:
        for i, (name, step_func) in enumerate(steps, 1):
            ctx.current_step = name
            print_step(i, len(steps), name)
            step_func(ctx)
            ctx.steps_completed.append(name)

        print("\n" + "=" * 48)
        print(f"  {Colors.GREEN}Installation Complete!{Colors.RESET}")
        print("=" * 48)
        print("\nLocations:")
        print(f"  Project:  {ctx.project_root}")
        print(f"  Venv:     {ctx.venv_path}")
        print(f"  Config:   {ctx.user_dir / 'config'}")
        print("\nCommands:")
        print(f"  {APP_NAME} daemon status")
        print(f"  {APP_NAME} daemon logs -f")

        if ctx.warnings:
            print(f"\n{Colors.YELLOW}Warnings:{Colors.RESET}")
            for w in ctx.warnings:
                print(f"  - {w}")

        return 0

    except InstallError as e:
        print("\n" + "=" * 48)
        print(f"  {Colors.RED}Installation Failed{Colors.RESET}")
        print("=" * 48)
        print(f"\n  Step:  {e.step}")
        print(f"  Error: {e.message}")
        if e.hint:
            print(f"  Hint:  {e.hint}")
        return 1

    except KeyboardInterrupt:
        print(f"\n\n{Colors.YELLOW}Installation cancelled by user{Colors.RESET}")
        return 130

    except Exception as e:
        print(f"\n{Colors.RED}Unexpected error: {e}{Colors.RESET}")
        traceback.print_exc()
        return 1


def run_uninstall(remove_all: bool = False, remove_system: bool = False) -> int:
    """Execute uninstallation steps."""

    ctx = InstallerContext()

    _print_header(f"{APP_NAME} Uninstaller")

    try:
        paths = get_paths()
        ctx.shared_dir = paths.shared_dir
        ctx.user_dir = paths.user_dir
        ctx.venv_path = paths.venv_path

        if ctx.venv_path and ctx.venv_path.exists():
            venv_python = _venv_python_path(ctx.venv_path)
            if venv_python.exists():
                ctx.venv_python = venv_python

        print_step(1, 4, "Stopping service")
        # Lazy import to avoid circular dependency with _service_tools
        # (which imports run_test from this module via server tools menu).
        from installer._service_tools import run_stop_service
        run_stop_service()

        print_step(2, 4, "Removing service")
        # _run_bootstrap auto-injects --force for 'uninstall' (see _core.py
        # _BOOTSTRAP_FORCE_SUBCOMMANDS) so the nested CLI skips its
        # confirmation prompt. 120s timeout accommodates Windows SCM
        # service-removal latency.
        service_removed = False
        if ctx.venv_python:
            ok, output = _run_bootstrap(
                ctx.venv_python, "uninstall", timeout=120,
            )
            if ok:
                print_ok("Service removed")
                service_removed = True
            else:
                print_warn(f"Service removal via bootstrap failed: {output[:200]}")

        # Fallback: direct `sc delete` on Windows, regardless of whether
        # the venv path was tried. This catches the case where bootstrap
        # uninstall hangs or fails but the service still exists in SCM.
        if not service_removed and is_windows():
            try:
                result = subprocess.run(
                    ["sc", "delete", SERVICE_NAME],
                    capture_output=True, text=True, timeout=30,
                )
                output = (result.stdout + result.stderr).strip()
                if result.returncode == 0 or "does not exist" in output.lower():
                    print_ok("Service removed via sc delete fallback")
                    service_removed = True
                else:
                    print_warn(f"sc delete returned {result.returncode}: {output[:200]}")
            except subprocess.TimeoutExpired:
                print_warn("sc delete timed out after 30s")
            except Exception as e:
                print_warn(f"sc delete failed: {e}")

        if not service_removed:
            print_warn(
                f"Service '{SERVICE_NAME}' may still be registered. "
                "Check services.msc and remove manually if needed."
            )

        print_step(3, 4, "Removing virtual environment")
        if ctx.venv_path and ctx.venv_path.exists():
            if _robust_rmtree(ctx.venv_path):
                print_ok(f"Removed {ctx.venv_path}")
            else:
                print_warn(f"Could not fully remove venv at {ctx.venv_path}")
        else:
            print_info("Venv not found (already removed)")
        # The service-tree record describes the venv's editable link; it goes with the venv.
        try:
            if _load_service_tree().forget_record(ctx.user_dir):
                print_ok("Removed the service-tree record (the clone itself is left in place)")
        except FileNotFoundError:
            pass  # no service_tree.py in this project: it never declared one
        except Exception as e:
            print_warn(f"Could not remove the service-tree record: {e}")

        print_step(4, 4, "Cleaning up")
        if remove_all and ctx.user_dir and ctx.user_dir.exists():
            try:
                shutil.rmtree(ctx.user_dir)
                print_ok(f"Removed user data: {ctx.user_dir}")
            except Exception as e:
                print_warn(f"Could not remove user data: {e}")

        if remove_system and ctx.shared_dir and ctx.shared_dir.exists():
            try:
                shutil.rmtree(ctx.shared_dir)
                print_ok(f"Removed system data: {ctx.shared_dir}")
            except Exception as e:
                print_warn(f"Could not remove system data: {e}")

        print("\n" + "=" * 48)
        print(f"  {Colors.GREEN}Uninstall Complete{Colors.RESET}")
        print("=" * 48)
        return 0

    except KeyboardInterrupt:
        print(f"\n\n{Colors.YELLOW}Uninstall cancelled by user{Colors.RESET}")
        return 130

    except Exception as e:
        print(f"\n{Colors.RED}Unexpected error: {e}{Colors.RESET}")
        traceback.print_exc()
        return 1


def run_test(port: int = DEFAULT_PORT) -> int:
    """Run server connectivity tests standalone."""

    ctx = InstallerContext()
    ctx.config_port = port

    _print_header(f"{APP_NAME} Server Test")

    try:
        # Locate project root
        ctx.project_root = _find_project_root()
        if ctx.project_root is None:
            print_error("Could not find project root (pyproject.toml)")
            return 1

        # Find venv python
        paths = get_paths()
        venv_python = _venv_python_path(paths.venv_path)

        if not venv_python.exists():
            print_error(f"Virtual environment not found at {paths.venv_path}")
            print_info("Run 'python installer.py install' first.")
            return 1

        ctx.venv_path = paths.venv_path
        ctx.venv_python = venv_python

        # Read configured port (may override CLI arg)
        test_port = _read_configured_port(ctx)
        if test_port != port:
            print_info(f"Using configured port {test_port} (from config file)")
            ctx.config_port = test_port

        print_step(1, 1, "Running server tests")
        step_run_tests(ctx, standalone=True)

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
        print(f"\n{Colors.RED}Unexpected error: {e}{Colors.RESET}")
        traceback.print_exc()
        return 1

