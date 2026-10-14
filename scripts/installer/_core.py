# [TEMPLATE:FILE id=01KR6N6EWT6MTNN0B0JNDRKR9Q]
"""Core infrastructure for the installer package.

Contains all shared state, constants, helpers, platform detection, path
resolution, and printing utilities. Every other module in the installer
package imports from here.

IMPORTANT: This file uses ONLY Python stdlib. No third-party imports.
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import platform
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import List, NamedTuple, Optional, Tuple


def _load_template_values():
    """The adopter's values module, loaded BY PATH (src/<pkg>/template_values.py).

    Scripts stay stdlib-only and never import the package; the values module has no
    package imports of its own, so executing it by path is safe before anything is
    installed."""
    import importlib.util
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2]
    hits = sorted(set(root.glob("src/*/template_values.py")) | set(root.glob("*/src/template_values.py")))
    if len(hits) != 1:
        raise SystemExit(f"[ERROR] expected exactly one template_values.py under {root}, found {len(hits)}")
    spec = importlib.util.spec_from_file_location("template_values", hits[0])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_TEMPLATE_VALUES = _load_template_values()
APP_NAME = _TEMPLATE_VALUES.APP_NAME
DEFAULT_PORT = _TEMPLATE_VALUES.DEFAULT_PORT
PACKAGE_NAME = _TEMPLATE_VALUES.PACKAGE_NAME


def _load_log_redactor(root):
    """The adopter's log redaction filter, loaded BY PATH like the values module.

    log_redaction.py and content_scanner.py are stdlib-only precisely so the installer can
    load them before anything is installed. Returns a logging.Filter; raises, naming what
    is missing, when either file is absent or the redactor fails its self-test."""
    import importlib.util

    def _find(patterns, what):
        for pattern in patterns:
            hits = sorted(root.glob(pattern))
            if hits:
                return hits[0]
        error = FileNotFoundError(f"no {what} under {root} (looked for {', '.join(patterns)})")
        error.missing, error.expected = what, "; ".join(str(root / p) for p in patterns)
        raise error

    def _load(name, path):
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module  # dataclasses resolve their module through sys.modules
        spec.loader.exec_module(module)
        return module

    scanner = _load("_installer_content_scanner", _find((
        "src/*/security/common/content_scanner.py", "src/*/security/content_scanner.py",
        "*/src/security/common/content_scanner.py", "*/src/security/content_scanner.py",
    ), "content_scanner.py"))
    redaction = _load("_installer_log_redaction", _find((
        "src/*/observability/log_redaction.py", "*/src/observability/log_redaction.py",
    ), "log_redaction.py"))
    redactor = redaction.load_redactor(scanner)
    # The server's readiness check (server_entry.py) runs this too; an install it would
    # refuse to start is refused here, at install time.
    verify = getattr(redaction, "verify_redaction_chain", None)
    if verify is not None:
        verify(redactor)
    return redaction.RedactingFilter(redactor)


# ============================================================
# LOGGING SETUP
# ============================================================

_script_dir = Path(__file__).parent.parent.resolve()  # scripts/ (one up from installer/)
_log_file = _script_dir / "installer.log"

logger = logging.getLogger('installer')
logger.setLevel(logging.DEBUG)

# The log is written ONLY through the redaction filter (the installer runs elevated and may
# echo configuration). Without it, the log holds ONE line -- the REDACTION_UNAVAILABLE event
# (log_redaction.py), naming what is missing and where it was expected and nothing else, so
# it needs no redaction -- and nothing after it. Fail safe, and say so, loudly.
_root = Path(__file__).resolve().parents[2]
# (missing, expected) when the redactor failed to load; require_log_redaction() refuses an
# install on it. Only installing refuses: uninstall, logs and service control still run.
_redaction_unavailable: Optional[Tuple[str, str]] = None
try:
    _redacting_filter = _load_log_redactor(_root)
except Exception as _exc:
    _file_handler = None
    _redaction_unavailable = (
        str(getattr(_exc, "missing", f"a loadable log redactor ({type(_exc).__name__})")),
        str(getattr(_exc, "expected", "") or _root))
    try:  # inline, not via log_redaction.py: that may be the file that is missing
        with open(_log_file, "a", encoding="utf-8") as _event_file:
            _event_file.write("{0} | CRITICAL | REDACTION_UNAVAILABLE missing={1} expected={2}\n".format(
                time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), *_redaction_unavailable))
    except OSError:
        pass
    _reason = f"{type(_exc).__name__}: {_exc}".encode("ascii", "backslashreplace").decode("ascii")
    print(f"[WARN] installer.log holds only a REDACTION_UNAVAILABLE line: log redaction is unavailable ({_reason}). "
          f"Copy the canonical content_scanner.py to src/{PACKAGE_NAME}/security/common/ so the log "
          "can be redacted; nothing is logged to disk unredacted.", file=sys.stderr)
else:
    _file_handler = logging.FileHandler(_log_file, mode='a', encoding='utf-8')
    _file_handler.setLevel(logging.DEBUG)
    _formatter = logging.Formatter(
        '%(asctime)s | %(levelname)-8s | %(funcName)s:%(lineno)d | %(message)s',
        datefmt='%Y-%m-%dT%H:%M:%SZ'
    )
    _formatter.converter = time.gmtime  # UTC, like the event line (daemon-service P10)
    _file_handler.setFormatter(_formatter)
    _file_handler.addFilter(_redacting_filter)
    logger.addHandler(_file_handler)

logger.info("=" * 60)
logger.info("Installer session started")
logger.info(f"Python: {sys.version}")
logger.info(f"Platform: {platform.platform()}")
logger.info(f"Script: {__file__}")
logger.info("=" * 60)


# ============================================================
# APPLICATION CONSTANTS
# ============================================================
SERVICE_NAME = f"{APP_NAME}-daemon"

# Version of the setup TOOLING (this installer package; setup.bat/.sh carry
# their own launcher version). Independent of the package version being
# installed -- both render in the menu banner so a user always knows WHAT
# is being installed and WITH what tooling. Bump on installer behavior
# changes; template-owned (regenerated on upstream update per P11).
INSTALLER_VERSION = "1.4.0"


def detect_package_version() -> str:
    """Version of the package this installer will install.

    Resolved from the source tree the installer itself installs from
    (same candidate walk as the locate-project step):
    src/{PACKAGE_NAME}/__version__.py first (single source of truth),
    repo-root VERSION as fallback. Returns "unknown" rather than raising
    -- the banner must never block the menu.
    """
    pkg_dir = Path(__file__).parent.resolve()  # scripts/installer/
    candidates = (
        pkg_dir.parent.parent,  # scripts/installer/../.. == project root
        pkg_dir.parent,         # scripts/
        Path.cwd(),
    )
    for candidate in candidates:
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
# Colors & Printing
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
                cls.RESET = cls.RED = cls.GREEN = cls.YELLOW = ""
                cls.BLUE = cls.BOLD = cls.DIM = ""


# Initialize ANSI colors once at module load (idempotent, safe)
Colors.init()


def _print_header(title: str, newline_before: bool = True) -> None:
    """Print a standard section header with === borders."""
    if newline_before:
        print()
    print("=" * 48)
    print(f"  {title}")
    print("=" * 48)


def print_step(step_num: int, total: int, message: str) -> None:
    """Print a step header."""
    print(f"\n[{step_num}/{total}] {message}...")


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


def require_log_redaction() -> int:
    """0 when the log redactor loaded; otherwise say why installing is refused and return 1.

    Ruled 2026-09-23: a missing or broken redactor fails at INSTALL time, not at the
    installed server's first start (its readiness check refuses on the same fault). Called
    before step 1, so nothing is installed or registered; installer.log already holds the
    REDACTION_UNAVAILABLE line.
    """
    if _redaction_unavailable is None:
        return 0
    missing, expected = (part.encode("ascii", "backslashreplace").decode("ascii")
                         for part in _redaction_unavailable)
    print(f"\n{Colors.RED}[ERROR]{Colors.RESET} Installation refused: log redaction is unavailable "
          f"(missing={missing} expected={expected}).", file=sys.stderr)
    print(f"        The server this would install refuses to start without it. Fix: copy the "
          f"canonical content_scanner.py to src/{PACKAGE_NAME}/security/common/ and "
          f"observability/log_redaction.py from the daemon-service template to "
          f"src/{PACKAGE_NAME}/observability/, then run the installer again. Nothing was installed.",
          file=sys.stderr)
    return 1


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
        self.project_root: Optional[Path] = None
        self.shared_dir: Optional[Path] = None
        self.user_dir: Optional[Path] = None
        self.venv_path: Optional[Path] = None
        self.python_exe: Optional[Path] = None
        self.venv_python: Optional[Path] = None
        self.uv_exe: Optional[Path] = None
        self.config_port: int = DEFAULT_PORT
        self.editable: bool = False
        # Editable mode only: the separate clone the service runs from (scripts/service_tree.py).
        self.service_tree: Optional[Path] = None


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


def get_username() -> str:
    """Get the current username."""
    return os.environ.get("USERNAME") or os.environ.get("USER") or "unknown"


# ============================================================
# Path Resolution (NamedTuple for stability)
# ============================================================

class InstallerPaths(NamedTuple):
    """Platform paths resolved by get_paths(). Named fields prevent tuple-unpacking fragility."""
    shared_dir: Path
    user_dir: Path
    venv_path: Path
    config_dir: Path


def get_paths() -> InstallerPaths:
    """Get platform-specific installation paths."""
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
    return InstallerPaths(shared_dir, user_dir, venv_path, config_dir)


# ============================================================
# Shared Helpers (single source of truth)
# ============================================================

def _venv_python_path(venv_path: Path) -> Path:
    """Resolve the python executable inside a venv. Single source of truth."""
    return (
        venv_path
        / ("Scripts" if is_windows() else "bin")
        / ("python.exe" if is_windows() else "python")
    )


def _find_config_file(config_dir: Path) -> Optional[Path]:
    """Find the config file in config_dir. Single source of truth for naming."""
    for filename in [f"{APP_NAME}.config.json", "config.json"]:
        candidate = config_dir / filename
        if candidate.exists():
            return candidate
    return None


def _read_port_from_config(config_dir: Path) -> int:
    """Read configured port from config file. Falls back to DEFAULT_PORT."""
    config_file = _find_config_file(config_dir)
    if config_file is not None:
        try:
            with open(config_file) as f:
                config = json.load(f)
            port = config.get("daemon", {}).get("port")
            if isinstance(port, int) and 1 <= port <= 65535:
                return port
        except (json.JSONDecodeError, ValueError, KeyError, OSError):
            pass
    return DEFAULT_PORT


# Bootstrap CLI subcommands that accept --force to skip interactive
# confirmation. The installer always passes --force for these because
# the user already confirmed at the top-level installer menu; the nested
# CLI prompt is redundant and would hang on captured stdin.
#
# When adding a new bootstrap subcommand that accepts --force, add it
# to this set. Subcommands NOT in this set are invoked as-is.
_BOOTSTRAP_FORCE_SUBCOMMANDS = frozenset({
    "install",
    "uninstall",
})


def _run_bootstrap(venv_python: Path, subcmd: str, timeout: int = 30) -> Tuple[bool, str]:
    """Run a bootstrap CLI subcommand. Returns (success, output).

    Auto-injects ``--force`` for subcommands listed in
    ``_BOOTSTRAP_FORCE_SUBCOMMANDS`` so the nested CLI skips its
    interactive confirmation prompt (which would hang on captured stdin).
    The installer already confirmed at the top-level menu.

    If the caller already passed ``--force`` explicitly, the flag is not
    duplicated. Other flags pass through unchanged.

    Args:
        venv_python: Path to the venv python executable.
        subcmd: Bootstrap subcommand string (e.g. "install", "uninstall",
            or "start --no-wait"). Split on whitespace before being
            appended to the command.
        timeout: Subprocess timeout in seconds. Windows SCM operations
            (especially service removal) may need >30s.

    Returns:
        (success, output) tuple. success is True iff returncode == 0.
        output contains stdout+stderr combined, stripped.
    """
    parts = subcmd.split()
    base_subcmd = parts[0] if parts else ""
    if base_subcmd in _BOOTSTRAP_FORCE_SUBCOMMANDS and "--force" not in parts:
        parts.append("--force")
    cmd = [str(venv_python), "-m", PACKAGE_NAME, "bootstrap"] + parts
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
        )
        output = (result.stdout + result.stderr).strip()
        return result.returncode == 0, output
    except subprocess.TimeoutExpired:
        return False, f"bootstrap {subcmd} timed out after {timeout}s"
    except Exception as e:
        return False, f"bootstrap {subcmd} failed: {e}"


def _resolve_venv_python() -> Optional[Path]:
    """Locate the installed venv python. Returns None if not installed."""
    try:
        paths = get_paths()
    except Exception:
        return None
    if not paths.venv_path or not paths.venv_path.exists():
        return None
    venv_python = _venv_python_path(paths.venv_path)
    return venv_python if venv_python.exists() else None


def _resolve_logs_dir() -> Optional[Path]:
    """Resolve the logs directory. Returns None if not found."""
    try:
        paths = get_paths()
        logs_dir = paths.user_dir / "logs"
        return logs_dir if logs_dir.exists() else None
    except Exception:
        return None


def _find_project_root() -> Optional[Path]:
    """Find the project root by searching for pyproject.toml."""
    for candidate in [_script_dir.parent, _script_dir, Path.cwd()]:
        if (candidate / "pyproject.toml").exists():
            return candidate
    return None


def _load_service_tree():
    """scripts/service_tree.py, loaded BY PATH (stdlib-only; it never imports this package).

    The service tree is the separate clone an editable service runs from; the module owns its
    clone, refusal and record rules, so the installer and `service_tree.py refresh` share them.
    """
    import importlib.util
    path = _script_dir / "service_tree.py"
    if not path.is_file():
        raise FileNotFoundError(f"{path} is missing; copy snippets/python/scripts/service_tree.py "
                                "from the daemon-service template to scripts/")
    spec = importlib.util.spec_from_file_location("service_tree", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["service_tree"] = module
    spec.loader.exec_module(module)
    return module


def _stop_server_processes(timeout: int = 15) -> bool:
    """Stop the MCP service and kill any remaining server processes.

    Returns True if all processes were stopped successfully.
    """
    if not is_windows():
        return True

    logger.info(f"Stopping service: {SERVICE_NAME}")
    try:
        subprocess.run(
            ["sc", "stop", SERVICE_NAME],
            capture_output=True, text=True, timeout=30,
        )
    except Exception as e:
        logger.warning(f"sc stop failed: {e}")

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

    # Kill any remaining python.exe from our venv
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-Process python -ErrorAction SilentlyContinue | "
             f"Where-Object {{ $_.Path -like '*{APP_NAME}*' }} | "
             "Select-Object -ExpandProperty Id"],
            capture_output=True, text=True, timeout=10,
        )
        pids = [p.strip() for p in result.stdout.strip().split('\n') if p.strip()]
        for pid in pids:
            try:
                subprocess.run(
                    ["taskkill", "/F", "/PID", pid],
                    capture_output=True, timeout=10,
                )
                logger.info(f"Killed process {pid}")
            except Exception:
                pass
    except Exception:
        pass

    return True


# ============================================================
# Service start/stop grant (Windows)
# ============================================================
# A service's default descriptor lets only SYSTEM and Administrators start or
# stop it, so without this grant the installing user can start the daemon only
# from an elevated shell or by rebooting. One allow ACE for the installing
# user's SID: the interactive-user (IU) rights plus RP (start) and WP (stop).
SERVICE_CONTROL_RIGHTS = "CCLCSWRPWPLOCRRC"


def _sddl_sections(sddl: str) -> dict:
    """Split an SDDL string into its O:/G:/D:/S: sections -> {letter: (start, end)}.

    Outside parentheses a colon appears only after a section letter (SIDs and
    DACL flags carry none), so each depth-0 colon starts a section.
    """
    sections, key, start, depth = {}, None, 0, 0
    for i, ch in enumerate(sddl):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and ch == ":" and i > 0 and sddl[i - 1] in "OGDS":
            if key is not None:
                sections[key] = (start, i - 1)
            key, start = sddl[i - 1], i + 1
    if key is not None:
        sections[key] = (start, len(sddl))
    return sections


def _ace_grants_start_stop(ace: str, sid: str) -> bool:
    """True when ``ace`` (no parentheses) is an allow ACE for ``sid`` carrying start and stop."""
    fields = ace.split(";")
    if len(fields) < 6 or fields[0].upper() != "A" or fields[5].upper() != sid.upper():
        return False
    rights = fields[2].upper()
    if rights.startswith("0X"):
        mask = int(rights, 16)
        return mask & 0x10000000 != 0 or mask & 0x30 == 0x30  # GENERIC_ALL, or START|STOP
    codes = {rights[j:j + 2] for j in range(0, len(rights), 2)}
    return "GA" in codes or {"RP", "WP"} <= codes


def add_service_control_ace(sddl: str, sid: str) -> str:
    """Return ``sddl`` with one allow ACE granting ``sid`` start and stop appended to its DACL.

    Pure. Idempotent: a DACL that already holds an allow ACE for ``sid`` with start and stop
    comes back unchanged. Raises ValueError for a SID that is not ``S-1-...``, for a descriptor
    with no DACL section, and for a NULL DACL (``D:NO_ACCESS_CONTROL``) -- adding an ACE to a
    NULL DACL would replace "everyone may do anything" with "only this user may".
    """
    import re
    sid = sid.strip()
    if not re.fullmatch(r"S-1(-\d+)+", sid):
        raise ValueError(f"not a SID string: {sid!r}")
    sddl = sddl.strip()
    sections = _sddl_sections(sddl)
    if "D" not in sections:
        raise ValueError(f"descriptor has no DACL section: {sddl!r}")
    start, end = sections["D"]
    dacl = sddl[start:end]
    if "NO_ACCESS_CONTROL" in dacl.split("(", 1)[0].upper():
        raise ValueError("descriptor has a NULL DACL (D:NO_ACCESS_CONTROL); refusing to restrict it")
    if any(_ace_grants_start_stop(ace, sid) for ace in re.findall(r"\(([^()]*)\)", dacl)):
        return sddl
    return f"{sddl[:end]}(A;;{SERVICE_CONTROL_RIGHTS};;;{sid}){sddl[end:]}"


def _current_user_sid() -> str:
    """SID of the account this process runs as (the installing user, also when elevated)."""
    import csv
    whoami = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "whoami.exe"
    result = subprocess.run(
        [str(whoami), "/user", "/fo", "csv", "/nh"],
        capture_output=True, text=True, timeout=15,
    )
    rows = list(csv.reader(result.stdout.strip().splitlines()))
    if result.returncode != 0 or not rows or len(rows[0]) < 2:
        raise RuntimeError(f"whoami /user failed: {(result.stdout + result.stderr).strip()[:200]}")
    return rows[0][1]


def grant_service_control(service_name: str = SERVICE_NAME) -> Tuple[bool, str]:
    """Grant the installing user start and stop on ``service_name`` (Windows; needs elevation).

    Reads the service's current descriptor (``sc sdshow``), appends one ACE with
    ``add_service_control_ace`` and writes it back (``sc sdset``, i.e.
    SetServiceObjectSecurity) -- never a hard-coded full SDDL, which would drop
    the defaults. Re-running is a no-op. Uninstall needs nothing: the descriptor
    goes with the service. Returns (ok, message); never raises.
    """
    if not is_windows():
        return True, "not applicable on this platform"
    try:
        sid = _current_user_sid()
        shown = subprocess.run(
            ["sc", "sdshow", service_name],
            capture_output=True, text=True, timeout=30,
        )
        current = shown.stdout.strip()
        if shown.returncode != 0 or not current:
            return False, f"sc sdshow failed: {(shown.stdout + shown.stderr).strip()[:200]}"
        updated = add_service_control_ace(current, sid)
        if updated == current:
            return True, f"start/stop already granted to {sid}"
        result = subprocess.run(
            ["sc", "sdset", service_name, updated],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode != 0:
            return False, f"sc sdset failed: {(result.stdout + result.stderr).strip()[:200]}"
        logger.info(f"Service descriptor for {service_name}: {updated}")
        return True, f"start/stop granted to {sid}"
    except Exception as e:
        return False, f"start/stop grant failed: {e}"


def _robust_rmtree(path: Path, retries: int = 3, delay: int = 2) -> bool:
    """Remove a directory tree with retry logic for Windows file locking."""
    for attempt in range(retries):
        try:
            def _handle_readonly(func, path, exc_info):
                os.chmod(path, stat.S_IWRITE)
                func(path)

            shutil.rmtree(path, onerror=_handle_readonly)
            return True
        except (PermissionError, OSError) as e:
            if attempt < retries - 1:
                logger.warning(f"rmtree attempt {attempt + 1} failed: {e}, retrying in {delay}s")
                time.sleep(delay)
            else:
                logger.error(f"rmtree failed after {retries} attempts: {e}")
                return False
    return False


def _prompt_user(prompt: str, choices: str = "ync") -> str:
    """Prompt user for input with single-character choices."""
    while True:
        try:
            hint = "/".join(choices)
            response = input(f"        {prompt} ({hint}): ").strip().lower()
            if response and response[0] in choices:
                return response[0]
            print(f"  {Colors.YELLOW}Please enter one of: {', '.join(choices)}{Colors.RESET}")
        except EOFError:
            return choices[0]


def _rotate_logs(max_age_days: int = 7) -> None:
    """Rotate existing log files at install time as a version checkpoint.

    Renames current log files with a timestamp suffix, then purges any
    rotated logs older than max_age_days. This ensures logs always start
    fresh from the moment of installation while preserving recent history.

    Only operates on the user logs directory. Never raises — best-effort.
    """
    logs_dir = _resolve_logs_dir()
    if logs_dir is None:
        return

    import datetime

    now = datetime.datetime.now()
    timestamp = now.strftime("%Y%m%d_%H%M%S")
    cutoff = now - datetime.timedelta(days=max_age_days)

    # 1. Rotate current log files (rename with timestamp)
    rotated = 0
    for log_file in logs_dir.glob("*.log"):
        # Skip already-rotated files (contain a timestamp pattern)
        if log_file.stem.count("_") >= 2 and any(c.isdigit() for c in log_file.stem.split("_")[-1]):
            continue
        try:
            dest = log_file.with_name(f"{log_file.stem}_{timestamp}.log")
            log_file.rename(dest)
            rotated += 1
            logger.info(f"Rotated {log_file.name} -> {dest.name}")
        except OSError as e:
            logger.warning(f"Could not rotate {log_file.name}: {e}")

    if rotated > 0:
        print_ok(f"Rotated {rotated} log file(s)")

    # 2. Purge old rotated logs and compressed archives beyond max age
    purged = 0
    for old_file in list(logs_dir.glob("*_*.log")) + list(logs_dir.glob("*.log.gz")):
        try:
            mtime = datetime.datetime.fromtimestamp(old_file.stat().st_mtime)
            if mtime < cutoff:
                old_file.unlink()
                purged += 1
                logger.info(f"Purged old log: {old_file.name} (age: {(now - mtime).days}d)")
        except OSError as e:
            logger.warning(f"Could not purge {old_file.name}: {e}")

    if purged > 0:
        print_info(f"Purged {purged} old log file(s) (>{max_age_days} days)")
