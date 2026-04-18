#!/usr/bin/env python3
"""Build portable installer package using Python Embeddable and uv.

Creates a standalone distribution with:
- Python Embeddable (complete isolation via ._pth)
- uv package manager (10-100x faster than pip)
- All vendored dependencies
- Launcher scripts
- Install/uninstall scripts

Usage:
    python build_installer.py
    python build_installer.py --python-version 3.12.3
    python build_installer.py --output dist/myapp-v1.0.0-win64

Output:
    dist/claude-jsonl-mcp-v{VERSION}-win64.zip (~50-60 MB)

Placeholders:
    claude-jsonl-mcp - app name (e.g., graphiti)
    claude_jsonl_mcp - Python package name (e.g., graphiti_mcp)
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

# Configuration - Replace these placeholders
APP_NAME = "claude-jsonl-mcp"
PACKAGE_NAME = "claude_jsonl_mcp"
DEFAULT_PYTHON_VERSION = "3.12.3"

# Python embeddable download URL pattern
PYTHON_EMBED_URL = (
    "https://www.python.org/ftp/python/{version}/python-{version}-embed-amd64.zip"
)

# uv download URL (Windows x64)
UV_DOWNLOAD_URL = "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip"


def get_version() -> str:
    """Get version from package (__version__.py preferred, __init__.py fallback)."""
    try:
        import importlib.util

        spec = importlib.util.find_spec(PACKAGE_NAME)
        if spec and spec.origin:
            init_file = Path(spec.origin)
            # Prefer dedicated __version__.py if present.
            version_file = init_file.parent / "__version__.py"
            candidates = [version_file, init_file] if version_file.exists() else [init_file]
            for src in candidates:
                for line in src.read_text().splitlines():
                    stripped = line.lstrip()
                    if stripped.startswith("__version__") and "=" in stripped:
                        return stripped.split("=", 1)[1].strip().strip("\"'")
    except Exception:
        pass
    return "0.0.0"


def download_python_embeddable(version: str, dest: Path) -> Path:
    """Download Python embeddable package."""
    url = PYTHON_EMBED_URL.format(version=version)
    embed_zip = dest / f"python-{version}-embed-amd64.zip"

    if embed_zip.exists():
        print(f"Using cached: {embed_zip}")
        return embed_zip

    print(f"Downloading Python {version} embeddable...")
    print(f"  URL: {url}")
    dest.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(url, embed_zip)
    print(f"  Saved: {embed_zip}")

    return embed_zip


def download_uv(dest: Path) -> Path:
    """Download uv package manager."""
    uv_zip = dest / "uv-windows.zip"

    if uv_zip.exists():
        print(f"Using cached: {uv_zip}")
        return uv_zip

    print("Downloading uv package manager...")
    print(f"  URL: {UV_DOWNLOAD_URL}")
    dest.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(UV_DOWNLOAD_URL, uv_zip)
    print(f"  Saved: {uv_zip}")

    return uv_zip


def extract_python(embed_zip: Path, python_dir: Path) -> None:
    """Extract Python embeddable to destination."""
    if python_dir.exists():
        print(f"Removing existing: {python_dir}")
        shutil.rmtree(python_dir)

    print(f"Extracting to: {python_dir}")
    python_dir.mkdir(parents=True)

    with zipfile.ZipFile(embed_zip) as z:
        z.extractall(python_dir)


def extract_uv(uv_zip: Path, uv_dir: Path) -> None:
    """Extract uv to destination."""
    if uv_dir.exists():
        print(f"Removing existing: {uv_dir}")
        shutil.rmtree(uv_dir)

    print(f"Extracting uv to: {uv_dir}")
    uv_dir.mkdir(parents=True)

    with zipfile.ZipFile(uv_zip) as z:
        z.extractall(uv_dir)

    # Verify uv.exe exists
    uv_exe = uv_dir / "uv.exe"
    if not uv_exe.exists():
        raise RuntimeError(f"uv.exe not found in {uv_dir}")
    print(f"  uv.exe: {uv_exe}")


def configure_pth_file(python_dir: Path, version: str) -> None:
    """Configure ._pth file for complete isolation."""
    # Find the ._pth file (e.g., python312._pth)
    major_minor = version.rsplit(".", 1)[0].replace(".", "")
    pth_file = python_dir / f"python{major_minor}._pth"

    print(f"Configuring: {pth_file}")

    # Enable site-packages and set isolated paths
    pth_content = """\
python{major_minor}.zip
.
Lib
Lib\\site-packages
import site
""".format(major_minor=major_minor)

    pth_file.write_text(pth_content)


def create_site_packages(python_dir: Path) -> Path:
    """Create Lib/site-packages directory."""
    site_packages = python_dir / "Lib" / "site-packages"
    site_packages.mkdir(parents=True, exist_ok=True)
    return site_packages


def install_pip(python_dir: Path, cache_dir: Path) -> None:
    """Install pip into embedded Python."""
    python_exe = python_dir / "python.exe"
    get_pip = cache_dir / "get-pip.py"

    if not get_pip.exists():
        print("Downloading get-pip.py...")
        urllib.request.urlretrieve(
            "https://bootstrap.pypa.io/get-pip.py",
            get_pip,
        )

    print("Installing pip...")
    result = subprocess.run(
        [str(python_exe), str(get_pip), "--no-warn-script-location"],
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        print(f"pip install failed: {result.stderr}")
        sys.exit(1)


def install_package_with_uv(
    uv_exe: Path,
    python_exe: Path,
    source_dir: Path,
) -> None:
    """Install the application package and dependencies using uv."""
    print(f"Installing {PACKAGE_NAME} with uv...")

    result = subprocess.run(
        [
            str(uv_exe),
            "pip",
            "install",
            "--quiet",
            "--python", str(python_exe),
            str(source_dir),
        ],
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        print(f"uv install failed: {result.stderr}")
        print("Falling back to pip...")
        install_package_with_pip(python_exe, source_dir)
        return

    print("  Package installed with uv")


def install_package_with_pip(python_exe: Path, source_dir: Path) -> None:
    """Install the application package and dependencies using pip."""
    print(f"Installing {PACKAGE_NAME} with pip...")
    result = subprocess.run(
        [
            str(python_exe),
            "-m",
            "pip",
            "install",
            "--no-warn-script-location",
            str(source_dir),
        ],
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        print(f"Package install failed: {result.stderr}")
        sys.exit(1)


def install_pywin32(uv_exe: Path, python_exe: Path) -> None:
    """Ensure pywin32 is installed for Windows Service support."""
    print("Installing pywin32 for Windows Service support...")

    result = subprocess.run(
        [
            str(uv_exe),
            "pip",
            "install",
            "--quiet",
            "--python", str(python_exe),
            "pywin32>=306",
        ],
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        print(f"pywin32 install warning: {result.stderr}")
        # Try with pip as fallback
        subprocess.run(
            [str(python_exe), "-m", "pip", "install", "pywin32>=306", "--quiet"],
            capture_output=True,
        )

    # Run post-install script
    subprocess.run(
        [str(python_exe), "-m", "pywin32_postinstall", "-install", "-quiet"],
        capture_output=True,
    )

    print("  pywin32 installed")


def create_launcher_scripts(dist_dir: Path) -> None:
    """Create launcher batch scripts."""
    bin_dir = dist_dir / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)

    # Main launcher
    launcher = bin_dir / f"{APP_NAME}.bat"
    launcher.write_text(f"""\
@echo off
"%~dp0..\\python\\python.exe" -m {PACKAGE_NAME} %*
""")

    # Bootstrap launcher (no console window)
    bootstrap = bin_dir / f"{APP_NAME}-bootstrap.bat"
    bootstrap.write_text(f"""\
@echo off
"%~dp0..\\python\\pythonw.exe" -m {PACKAGE_NAME}.daemon.bootstrap %*
""")

    print(f"Created launchers in: {bin_dir}")


def copy_installer_scripts(dist_dir: Path, scripts_dir: Path) -> None:
    """Copy install/uninstall scripts to distribution."""
    for script in ["install.bat", "uninstall.bat"]:
        src = scripts_dir / script
        if src.exists():
            shutil.copy(src, dist_dir / script)
            print(f"Copied: {script}")
        else:
            print(f"Warning: {script} not found in {scripts_dir}")


def create_version_file(dist_dir: Path, version: str) -> None:
    """Create VERSION file."""
    version_file = dist_dir / "VERSION"
    version_file.write_text(version)
    print(f"Created: VERSION ({version})")


def create_archive(dist_dir: Path, output_path: Path) -> Path:
    """Create final ZIP archive."""
    print(f"Creating archive: {output_path}.zip")

    archive = shutil.make_archive(
        str(output_path),
        "zip",
        root_dir=dist_dir.parent,
        base_dir=dist_dir.name,
    )

    # Report size
    size_mb = Path(archive).stat().st_size / (1024 * 1024)
    print(f"Created: {archive} ({size_mb:.1f} MB)")

    return Path(archive)


def main() -> None:
    """Build the installer package."""
    parser = argparse.ArgumentParser(description="Build portable installer")
    parser.add_argument(
        "--python-version",
        default=DEFAULT_PYTHON_VERSION,
        help=f"Python version (default: {DEFAULT_PYTHON_VERSION})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Output path (without extension)",
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=Path.cwd(),
        help="Source directory containing pyproject.toml",
    )
    parser.add_argument(
        "--scripts",
        type=Path,
        help="Directory containing install.bat, uninstall.bat",
    )
    parser.add_argument(
        "--no-uv",
        action="store_true",
        help="Don't bundle uv (use pip only)",
    )
    args = parser.parse_args()

    version = get_version()
    print(f"Building {APP_NAME} v{version} installer")
    print(f"  Python: {args.python_version}")
    print(f"  Source: {args.source}")
    print(f"  Include uv: {not args.no_uv}")
    print()

    # Directories
    build_dir = Path("build") / "installer"
    cache_dir = Path("build") / "cache"
    dist_dir = build_dir / f"{APP_NAME}-v{version}-win64"

    # Clean previous build
    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    dist_dir.mkdir(parents=True)

    python_dir = dist_dir / "python"
    uv_dir = dist_dir / "uv"

    # Step 1: Download Python embeddable
    embed_zip = download_python_embeddable(args.python_version, cache_dir)

    # Step 2: Extract Python
    extract_python(embed_zip, python_dir)

    # Step 3: Configure ._pth for isolation
    configure_pth_file(python_dir, args.python_version)

    # Step 4: Create site-packages
    create_site_packages(python_dir)

    # Step 5: Install pip (needed as fallback)
    install_pip(python_dir, cache_dir)

    python_exe = python_dir / "python.exe"
    uv_exe = None

    # Step 6: Download and extract uv
    if not args.no_uv:
        uv_zip = download_uv(cache_dir)
        extract_uv(uv_zip, uv_dir)
        uv_exe = uv_dir / "uv.exe"

    # Step 7: Install package and dependencies
    if uv_exe and uv_exe.exists():
        install_package_with_uv(uv_exe, python_exe, args.source)
        install_pywin32(uv_exe, python_exe)
    else:
        install_package_with_pip(python_exe, args.source)
        # Install pywin32 with pip
        subprocess.run(
            [str(python_exe), "-m", "pip", "install", "pywin32>=306", "--quiet"],
            capture_output=True,
        )

    # Step 8: Create launcher scripts
    create_launcher_scripts(dist_dir)

    # Step 9: Copy installer scripts
    scripts_dir = args.scripts or (args.source / "scripts")
    copy_installer_scripts(dist_dir, scripts_dir)

    # Step 10: Create VERSION file
    create_version_file(dist_dir, version)

    # Step 11: Create archive
    output_path = args.output or (Path("dist") / f"{APP_NAME}-v{version}-win64")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    archive = create_archive(dist_dir, output_path)

    print()
    print("Build complete!")
    print(f"  Archive: {archive}")
    print(f"  Size: {archive.stat().st_size / (1024 * 1024):.1f} MB")
    print()
    print("Bundle contents:")
    print(f"  python/     - Embedded Python {args.python_version}")
    if not args.no_uv:
        print("  uv/         - uv package manager")
    print("  bin/        - Launcher scripts")
    print("  install.bat - One-click installer")
    print("  VERSION     - Version file")


if __name__ == "__main__":
    main()
