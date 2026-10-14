#!/usr/bin/env python3
# [TEMPLATE:FILE id=01KR6N6EDBHRPNDXPSV7CNAK90]
"""Cross-platform uv bootstrap utility.

Downloads and installs the uv package manager for Python.
Provides deterministic, 10-100x faster package installation than pip.

Usage:
    python bootstrap_uv.py                    # Install uv to default location
    python bootstrap_uv.py --system           # Install to system-wide location (admin)
    python bootstrap_uv.py --target /path     # Install to specific directory
    python bootstrap_uv.py --check            # Check if uv is available

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""
from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Optional


def _load_template_values():
    """The adopter's values module, loaded BY PATH (src/<pkg>/template_values.py).

    Scripts stay stdlib-only and never import the package; the values module has no
    package imports of its own, so executing it by path is safe before anything is
    installed."""
    import importlib.util
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    hits = sorted(set(root.glob("src/*/template_values.py")) | set(root.glob("*/src/template_values.py")))
    if len(hits) != 1:
        raise SystemExit(f"[ERROR] expected exactly one template_values.py under {root}, found {len(hits)}")
    spec = importlib.util.spec_from_file_location("template_values", hits[0])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_TEMPLATE_VALUES = _load_template_values()
APP_NAME = _TEMPLATE_VALUES.APP_NAME

# uv download URLs by platform
UV_RELEASES_URL = "https://github.com/astral-sh/uv/releases/latest/download"
UV_BINARIES = {
    "Windows": "uv-x86_64-pc-windows-msvc.zip",
    "Darwin": "uv-aarch64-apple-darwin.tar.gz",  # Apple Silicon
    "Darwin_x86": "uv-x86_64-apple-darwin.tar.gz",  # Intel Mac
    "Linux": "uv-x86_64-unknown-linux-gnu.tar.gz",
}


def get_platform_binary() -> str:
    """Get the appropriate uv binary for the current platform."""
    system = platform.system()

    if system == "Darwin":
        # Check for Apple Silicon vs Intel
        machine = platform.machine()
        if machine == "arm64":
            return UV_BINARIES["Darwin"]
        return UV_BINARIES["Darwin_x86"]

    if system in UV_BINARIES:
        return UV_BINARIES[system]

    raise RuntimeError(f"Unsupported platform: {system}")


def get_default_install_dir(system_wide: bool = False) -> Path:
    """Get default installation directory for uv."""
    system = platform.system()

    if system_wide:
        if system == "Windows":
            # System-wide: C:\ProgramData\APP_NAME\uv
            return Path(os.environ.get("PROGRAMDATA", "C:\\ProgramData")) / APP_NAME / "uv"
        elif system == "Darwin":
            # System-wide: /Library/Application Support/APP_NAME/uv
            return Path(f"/Library/Application Support/{APP_NAME}/uv")
        else:
            # Linux system-wide: /opt/APP_NAME/uv
            return Path(f"/opt/{APP_NAME}/uv")
    else:
        # User-local installation
        if system == "Windows":
            return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / APP_NAME / "uv"
        elif system == "Darwin":
            return Path.home() / ".local" / "share" / APP_NAME / "uv"
        else:
            return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_NAME / "uv"


def get_uv_executable(install_dir: Path) -> Path:
    """Get path to uv executable."""
    system = platform.system()
    if system == "Windows":
        return install_dir / "uv.exe"
    return install_dir / "uv"


def check_uv_available(install_dir: Optional[Path] = None) -> tuple[bool, Optional[Path]]:
    """Check if uv is available.

    Returns:
        Tuple of (available, path_to_uv)
    """
    # Check in specified directory first
    if install_dir:
        uv_path = get_uv_executable(install_dir)
        if uv_path.exists():
            return True, uv_path

    # Check in PATH
    uv_in_path = shutil.which("uv")
    if uv_in_path:
        return True, Path(uv_in_path)

    # Check common locations
    common_locations = [
        get_default_install_dir(system_wide=True),
        get_default_install_dir(system_wide=False),
        Path.home() / ".cargo" / "bin",  # Rust install location
    ]

    for location in common_locations:
        uv_path = get_uv_executable(location)
        if uv_path.exists():
            return True, uv_path

    return False, None


def download_uv(target_dir: Path, verbose: bool = True) -> Path:
    """Download and extract uv to the target directory.

    Returns:
        Path to uv executable.
    """
    system = platform.system()
    binary_name = get_platform_binary()
    download_url = f"{UV_RELEASES_URL}/{binary_name}"

    if verbose:
        print(f"Downloading uv from {download_url}...")

    target_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmppath = Path(tmpdir)
        archive_path = tmppath / binary_name

        # Download
        urllib.request.urlretrieve(download_url, archive_path)

        if verbose:
            print(f"Extracting to {target_dir}...")

        # Extract based on archive type
        if binary_name.endswith(".zip"):
            with zipfile.ZipFile(archive_path) as zf:
                zf.extractall(target_dir)
        else:
            # tar.gz
            import tarfile
            with tarfile.open(archive_path, "r:gz") as tf:
                # uv tar archives contain a directory, extract contents
                for member in tf.getmembers():
                    if member.isfile():
                        member.name = Path(member.name).name  # Strip directory prefix
                        tf.extract(member, target_dir)

    uv_path = get_uv_executable(target_dir)

    # Make executable on Unix
    if system != "Windows":
        uv_path.chmod(0o755)

    if verbose:
        print(f"uv installed to {uv_path}")

    return uv_path


def verify_uv(uv_path: Path) -> bool:
    """Verify uv works by running --version."""
    try:
        result = subprocess.run(
            [str(uv_path), "--version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return result.returncode == 0
    except Exception:
        return False


def install_uv(
    target_dir: Optional[Path] = None,
    system_wide: bool = False,
    force: bool = False,
    verbose: bool = True,
) -> Path:
    """Install uv package manager.

    Args:
        target_dir: Installation directory. If None, uses default.
        system_wide: If True and target_dir is None, install to system location.
        force: If True, reinstall even if uv exists.
        verbose: Print progress messages.

    Returns:
        Path to uv executable.
    """
    if target_dir is None:
        target_dir = get_default_install_dir(system_wide)

    uv_path = get_uv_executable(target_dir)

    # Check if already installed
    if not force and uv_path.exists():
        if verify_uv(uv_path):
            if verbose:
                print(f"uv already installed at {uv_path}")
            return uv_path

    # Download and install
    return download_uv(target_dir, verbose=verbose)


def create_venv_with_uv(
    uv_path: Path,
    venv_path: Path,
    python_path: Optional[Path] = None,
    verbose: bool = True,
) -> Path:
    """Create a virtual environment using uv.

    Args:
        uv_path: Path to uv executable.
        venv_path: Path for the new virtual environment.
        python_path: Path to Python interpreter. If None, uv uses system Python.
        verbose: Print progress messages.

    Returns:
        Path to Python executable in venv.
    """
    if verbose:
        print(f"Creating virtual environment at {venv_path}...")

    cmd = [str(uv_path), "venv", str(venv_path)]

    if python_path:
        cmd.extend(["--python", str(python_path)])

    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        raise RuntimeError(f"Failed to create venv: {result.stderr}")

    # Return path to Python in venv
    system = platform.system()
    if system == "Windows":
        return venv_path / "Scripts" / "python.exe"
    return venv_path / "bin" / "python"


def pip_install_with_uv(
    uv_path: Path,
    packages: list[str],
    python_path: Optional[Path] = None,
    quiet: bool = True,
    verbose: bool = True,
) -> None:
    """Install packages using uv pip.

    Args:
        uv_path: Path to uv executable.
        packages: List of packages to install.
        python_path: Path to Python interpreter (for specific venv).
        quiet: Suppress pip output.
        verbose: Print progress messages.
    """
    if verbose:
        print(f"Installing packages: {', '.join(packages)}...")

    cmd = [str(uv_path), "pip", "install"]
    cmd.extend(packages)

    if python_path:
        cmd.extend(["--python", str(python_path)])

    if quiet:
        cmd.append("--quiet")

    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        raise RuntimeError(f"Failed to install packages: {result.stderr}")

    if verbose:
        print(f"Installed: {', '.join(packages)}")


def main() -> int:
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Bootstrap uv package manager",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--target",
        type=Path,
        help="Installation directory",
    )
    parser.add_argument(
        "--system",
        action="store_true",
        help="Install to system-wide location (requires admin)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Reinstall even if uv exists",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check if uv is available (exit 0 if yes, 1 if no)",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress output",
    )
    args = parser.parse_args()

    verbose = not args.quiet

    # Check mode
    if args.check:
        available, path = check_uv_available(args.target)
        if available:
            if verbose:
                print(f"uv available at: {path}")
            return 0
        else:
            if verbose:
                print("uv not found")
            return 1

    # Install mode
    try:
        uv_path = install_uv(
            target_dir=args.target,
            system_wide=args.system,
            force=args.force,
            verbose=verbose,
        )

        if verify_uv(uv_path):
            if verbose:
                result = subprocess.run(
                    [str(uv_path), "--version"],
                    capture_output=True,
                    text=True,
                )
                print(f"Successfully installed: {result.stdout.strip()}")
            return 0
        else:
            print("ERROR: uv installation verification failed", file=sys.stderr)
            return 1

    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
