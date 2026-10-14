# [TEMPLATE:FILE id=01KR6N6EHPRE267ZHFV3G0JKPA]
"""Crash-protected entry point for the MCP server.

This module wraps the import and execution of the server's main logic
in crash protection so that import errors, config failures, and unexpected
exceptions are always logged to a file -- even when stderr is not
available (Windows service context via pythonservice.exe).

All service launchers (dispatcher, ServiceManager, bootstrap) should call:
    python -c "from PACKAGE_NAME.infrastructure.server_entry import main; main()"

This replaces the previous direct call to the server module's main()
which could crash silently if the import of the server module itself
failed (e.g., missing dependency, broken import chain after code change).

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
                      a different name (e.g., main) MUST replace this.

Startup readiness gate: the server is either fully operational or not
accepting clients. Before the server's _main_inner() runs -- so before the
listener binds or readiness is announced -- main() does three things, and
never stops at the first problem, so one restart surfaces every problem:

1. CONSTRUCT every subsystem, recording failures instead of aborting.
2. VERIFY every subsystem by EXERCISING it against a known fixture (an import
   that resolves proves nothing), each check under its own timeout.
3. DECIDE ONCE: any core check that did not pass refuses startup -- the full
   report goes to {logs_dir}/crash.log and stderr and the process exits
   non-zero. Warnings are reported the same way and gate nothing.

Exit code of a refusal: READINESS_EXIT_CODE, unless EVERY blocking result
carries the same non-zero exit_code (a check raises
ReadinessFailure(detail, remedy, exit_code=48) to keep a supervisor contract,
e.g. 48 = port conflict) -- then that code. The report is written either way.

Outcomes: pass | warn | fail, plus `blocked` (a check it depends on failed, so
it could not meaningfully run) and `error` (the check raised something other
than ReadinessFailure -- no verdict on the subsystem, usually a broken check).
A check reports an unhealthy subsystem by raising ReadinessFailure (or
ReadinessWarning for a finding that never refuses). `core=False` puts a check on
the warn side of the core / non-core boundary: its failure is reported, never
refused on. Checks must be local and deterministic; a remote dependency's
reachability is a non-core check at most.

The server module declares its checks through its readiness_checks(). Both
canonical server modules (mcp/server.py, mcp/server_fastapi.py) already define
it, with the exposure warning and the port check (exit_code 48), so never
define a second one: a later def replaces the canonical function and silently
drops those checks. Register a subsystem by appending to the list inside the
[TEMPLATE:APPEND id=readiness_checks] region, with its verify at module level:

    def _verify_store():
        from ..infrastructure.server_entry import ReadinessFailure
        if store.roundtrip(b"probe") != b"probe":
            raise ReadinessFailure("store lost a written record", remedy="check the data dir")

and, appended in that region (trailing comma required):

            ReadinessCheck("store", verify=_verify_store),

A check's construct must be side-effect-light, and its teardown must undo it:
on a refusal every constructed subsystem is torn down before the exit.

Crash text is redacted before it is written: crash.log and stderr are raw writes no
logging filter sees, so _write_crash passes the traceback and the readiness report
through observability/log_redaction.py first (imported lazily, so a broken package
still reaches this code). When redaction cannot run, the REDACTION_UNAVAILABLE event and
a form with every message removed are written instead -- never the raw text.

A refused start (and a crash before _main_inner() runs) also goes, as that same scrubbed
text, to a marker file in the system temp directory -- <app>-startup-refused.txt, the uid
joining the name on POSIX, replaced on each refusal and removed by the next healthy start --
and, when this process is the app's Windows service or a worker it started, to one Event Log
error event. crash.log's directory may be the broken piece and stderr may not exist; these
two channels are best-effort and never change the exit code.
"""

import os
import re
import sys
import threading
import traceback
from dataclasses import dataclass, field
from pathlib import Path
import importlib
from typing import Any, Callable, Iterable, Optional
from ..template_values import APP_NAME, SERVER_PACKAGE, SERVER_MODULE


PASS, WARN, FAIL, BLOCKED, ERROR = "pass", "warn", "fail", "blocked", "error"
READINESS_EXIT_CODE = 1        # the same code an entry-point crash has always exited with
DEFAULT_CHECK_TIMEOUT = 10.0   # seconds; a hang must never stop the report from printing
SERVER_MODULE_CHECK = "server-module"



def _crash_log_dir() -> Path:
    """The directory crash.log is written to, using only stdlib; not created here."""
    if sys.platform == "win32":
        localappdata = os.environ.get("LOCALAPPDATA")
        if localappdata:
            return Path(localappdata) / APP_NAME / "logs"
        return Path.home() / "AppData" / "Local" / APP_NAME / "logs"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / APP_NAME
    # The same rule as paths.get_logs_dir(), copied rather than imported: this runs when the
    # package is broken, and crash.log must land beside every other log.
    xdg_state = os.environ.get("XDG_STATE_HOME")
    if xdg_state and Path(xdg_state).is_absolute():
        return Path(xdg_state) / APP_NAME / "logs"
    return Path.home() / ".local" / "state" / APP_NAME / "logs"


def _get_crash_log_path() -> Path | None:
    """Best-effort crash log path using only stdlib (no package imports).

    Works even if the package's paths module fails to import, because it
    uses raw environment variables and platform detection.
    """
    try:
        log_dir = _crash_log_dir()
        log_dir.mkdir(parents=True, exist_ok=True)
        return log_dir / "crash.log"
    except Exception:
        return None


def _scrub_crash_text(message: str, withheld: str) -> str:
    """The crash text as it may reach disk: redacted through the package's log redactor.

    A crash write never passes through a logger, so the sink filter never sees it -- and a
    traceback ends in the exception's message, which carries whatever values the failing
    code put there. Redaction cannot run (log_redaction.py missing, or no working detector):
    the text is NOT written raw. The REDACTION_UNAVAILABLE event (what is missing, where it
    was expected -- no payload) goes first, then ``withheld``, a form of the crash that
    carries no message text, so the crash is still recorded and still says why.
    """
    try:
        from ..observability import log_redaction
    except Exception as exc:
        # The event's own text format, written here because THIS is the file that is missing.
        return ("REDACTION_UNAVAILABLE missing=observability/log_redaction.py ({0}) "
                "expected={1}.observability.log_redaction\n{2}".format(
                    type(exc).__name__, (__package__ or "").rpartition(".")[0] or "?", withheld))
    try:
        return log_redaction.get_redactor().redact_text(message, "crash")[0]
    except Exception as exc:
        return "{0}\n{1}".format(log_redaction.unavailable_message(
            getattr(exc, "missing", type(exc).__name__), getattr(exc, "expected", "")), withheld)


def _withheld_crash(exc: BaseException) -> str:
    """A crash with every message removed: exception types and where each was raised."""
    lines = [f"[CRASH] {APP_NAME} server (PID {os.getpid()}) crashed"
             " -- exception text withheld, redaction unavailable"]
    seen: set = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        lines.append(f"  {type(exc).__qualname__}{_where(exc)}")
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    return "\n".join(lines) + "\n"


_CRASH_SEPARATOR = b"=" * 60
_CRASH_HEADER = re.compile(rb"\r?\n(\S+) \| PID \d+(\r?\n)")
_CRASH_REPEAT = re.compile(
    rb"(?:\r?\n)?\(repeated (\d+) times since \S+, last \S+ PID \d+\)\r?\n\Z")
_PID = re.compile(r"\(PID \d+\)")


def _record_repeat(crash_log: Path, message: str) -> bool:
    """When ``message`` is the report crash.log ends with, count it instead of writing it again.

    A supervisor restarting a server that refuses startup would otherwise append the same
    full report on every restart (owner ruling 2026-10-09). The last report gets ONE line
    under it, ``(repeated N times since <first ts>, last <ts> PID <pid>)``, rewritten in
    place on each repeat. Reports are compared ignoring line endings and ``(PID n)``.
    Returns False -- the caller writes the full report -- when the last report differs or
    crash.log cannot be read or rewritten.
    """
    try:
        wanted = message.encode("utf-8")
        with open(crash_log, "r+b") as f:
            size = f.seek(0, os.SEEK_END)
            start = max(0, size - (2 * len(wanted) + 4096))
            f.seek(start)
            tail = f.read()
            at = tail.rfind(_CRASH_SEPARATOR)
            header = _CRASH_HEADER.match(tail, at + len(_CRASH_SEPARATOR)) if at >= 0 else None
            if header is None:
                return False
            rest = tail[header.end():]
            repeat = _CRASH_REPEAT.search(rest)
            body = rest[:repeat.start()] if repeat else rest

            def norm(text: str) -> str:
                return _PID.sub("(PID)", text.replace("\r\n", "\n")).rstrip("\n")

            if norm(body.decode("utf-8", "replace")) != norm(message):
                return False
            count = int(repeat.group(1)) + 1 if repeat else 1
            newline = header.group(2)
            from datetime import datetime, timezone
            line = "(repeated {0} times since {1}, last {2} PID {3})".format(
                count, header.group(1).decode("ascii", "replace"),
                datetime.now(timezone.utc).isoformat(), os.getpid()).encode("utf-8")
            f.seek(start + header.end() + len(body))
            f.truncate()
            f.write((b"" if body.endswith(b"\n") else newline) + line + newline)
        return True
    except Exception:
        return False


def _write_crash(crash_log: Path | None, message: str, withheld: str = "",
                 refused: bool = False) -> None:
    """Write crash message to log file and stderr (best-effort both), redacted first.

    ``withheld`` is what is written instead of ``message`` when redaction cannot run.
    A report identical to the one crash.log ends with is counted, not repeated
    (_record_repeat); stderr still carries it in full.
    ``refused``: the server did not start, so the same scrubbed text also goes to the
    fallback channels (_report_refused_start).
    """
    message = _scrub_crash_text(message, withheld)
    crash_log_note = "(NOT written: its directory could not be created)"
    if crash_log and _record_repeat(crash_log, message):
        crash_log_note = "(written) -- counted as a repeat of the last report"
    elif crash_log:
        try:
            with open(crash_log, "a", encoding="utf-8") as f:
                from datetime import datetime, timezone
                f.write(f"\n{'='*60}\n")
                f.write(f"{datetime.now(timezone.utc).isoformat()} | PID {os.getpid()}\n")
                f.write(message)
            crash_log_note = "(written)"
        except Exception as exc:
            crash_log_note = f"(NOT written: {type(exc).__name__})"

    if sys.stderr is not None:
        try:
            sys.stderr.write(message)
        except Exception:
            pass

    if refused:
        _report_refused_start(message, crash_log_note)


# ---------------------------------------------------------------------------
# A refused start's fallback channels
# ---------------------------------------------------------------------------
# crash.log lives in the per-user logs directory, and there may be no stderr (pythonservice.exe,
# a hidden dispatcher-spawned worker): when that directory is the broken piece, a refused start
# was written nowhere and only the exit code remained. Ruled 2026-10-09 (decision
# 01M4FBG0EGH01N48M3D0W0B7FM): a refused start ALSO goes to a marker file in the system temp
# directory on every platform, and to the Windows Event Log when running as a Windows service.
# Both carry the text _write_crash wrote -- redacted, or the withheld form -- never raw text.
# Both are best-effort and silent on their own failure: neither replaces the refusal or changes
# its exit code. A healthy start removes the marker, because a stale one says the server is down.

_EVENT_LOG_MAX_CHARS = 8000    # an event's text is capped near 32K; the marker keeps the whole report
_EVENT_ID_TEXT = 0xC00000FF    # servicemanager's error message "%1": the event shows the text itself


def _refusal_marker_path() -> Path:
    """<system temp>/<app>-startup-refused.txt; on POSIX the uid joins the name (/tmp is shared)."""
    import tempfile
    uid = f"-{os.getuid()}" if hasattr(os, "getuid") else ""
    return Path(tempfile.gettempdir()) / f"{APP_NAME}-startup-refused{uid}.txt"


def _write_refusal_marker(text: str) -> Path | None:
    """Replace the marker with ``text``; the marker's path, or None when it could not be written.

    A new private file is renamed over the fixed name, so the last refusal is all the marker
    holds, and a link planted at that name in a shared temp directory is replaced, never
    written through.
    """
    tmp = None
    try:
        import tempfile
        marker = _refusal_marker_path()
        fd, tmp = tempfile.mkstemp(prefix=marker.name + ".", dir=str(marker.parent))
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, marker)
        return marker
    except Exception:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        return None


def _clear_refusal_marker() -> None:
    """A healthy start removes the last refusal's marker (best-effort, silent)."""
    try:
        _refusal_marker_path().unlink()
    except Exception:
        pass


def _windows_service_name() -> str | None:
    """This app's service name when this process is its Windows service, or was started by it.

    The server normally runs in a worker the service spawns (lifecycle/dispatcher.py), so the
    service's own process id is compared with this process's parent, not only with itself.
    """
    if sys.platform != "win32":
        return None
    service_name = f"{APP_NAME}-daemon"   # lifecycle/windows_service.py SERVICE_NAME
    try:
        import servicemanager
        import win32service
        if servicemanager.RunningAsService():
            return service_name
        scm = win32service.OpenSCManager(None, None, win32service.SC_MANAGER_CONNECT)
        try:
            svc = win32service.OpenService(scm, service_name, win32service.SERVICE_QUERY_STATUS)
            try:
                pid = win32service.QueryServiceStatusEx(svc)["ProcessId"]
            finally:
                win32service.CloseServiceHandle(svc)
        finally:
            win32service.CloseServiceHandle(scm)
    except Exception:
        return None
    return service_name if pid and pid in (os.getpid(), os.getppid()) else None


def _report_to_event_log(service_name: str, text: str) -> None:
    """One error event in the Application log under the service's name (best-effort, silent)."""
    try:
        import win32evtlog
        import win32evtlogutil
        if len(text) > _EVENT_LOG_MAX_CHARS:
            text = text[:_EVENT_LOG_MAX_CHARS] + "\n[truncated -- the marker file holds the whole report]\n"
        win32evtlogutil.ReportEvent(service_name, _EVENT_ID_TEXT,
                                    eventType=win32evtlog.EVENTLOG_ERROR_TYPE, strings=[text])
    except Exception:
        pass


def _report_refused_start(message: str, crash_log_note: str) -> None:
    """Send a refused start's scrubbed ``message`` to the marker and, as a service, the Event Log."""
    try:
        from datetime import datetime, timezone
        try:
            crash_log_path = str(_crash_log_dir() / "crash.log")
        except Exception:
            crash_log_path = "crash.log (path unresolved)"
        head = (f"{datetime.now(timezone.utc).isoformat()} | PID {os.getpid()} | "
                f"{APP_NAME} refused to start\ncrash.log: {crash_log_path} {crash_log_note}\n")
        marker = _write_refusal_marker(head + message)
        service_name = _windows_service_name()
        if service_name:
            _report_to_event_log(service_name, f"{head}marker: {marker or '(NOT written)'}\n{message}")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Startup readiness gate
# ---------------------------------------------------------------------------

class ReadinessFailure(Exception):
    """Raised by a check: the subsystem was exercised and is unhealthy.

    A core check refuses startup on it; a non-core check reports it as a warning.
    ``exit_code`` asks for the process to exit with that code instead of
    READINESS_EXIT_CODE when the refusal is this check's alone (or every
    refusing check asks for the same code); the report is written regardless.
    """

    def __init__(self, detail: str, remedy: str = "", exit_code: Optional[int] = None) -> None:
        super().__init__(detail)
        self.remedy = remedy
        self.exit_code = exit_code


class ReadinessWarning(ReadinessFailure):
    """Raised by a check: a real finding that does not justify refusing clients."""


@dataclass
class ReadinessCheck:
    """One subsystem: how to build it, how to exercise it, how to undo it.

    construct runs first for every check (inline, so it may do main-thread-only
    work); verify runs after every construct, under ``timeout`` seconds. Either
    may be omitted. ``depends_on`` names checks that must be healthy for this one
    to run at all (otherwise it is ``blocked``). ``abort_on_fail`` is for the
    short explicit list of failures after which nothing else can even be
    configured (an unparseable config): every check not yet run is ``blocked``.
    """

    name: str
    verify: Optional[Callable[[], Any]] = None
    construct: Optional[Callable[[], Any]] = None
    teardown: Optional[Callable[[], Any]] = None
    core: bool = True
    depends_on: tuple = ()
    timeout: float = DEFAULT_CHECK_TIMEOUT
    abort_on_fail: bool = False
    remedy: str = ""


@dataclass
class CheckResult:
    name: str
    outcome: str
    detail: str = ""
    remedy: str = ""
    core: bool = True
    blocked_by: str = ""
    healthy: bool = False   # may a dependent rely on this subsystem?
    exit_code: Optional[int] = None   # from ReadinessFailure(exit_code=...)

    @property
    def blocks_startup(self) -> bool:
        return self.core and self.outcome in (FAIL, ERROR, BLOCKED)


@dataclass
class ReadinessReport:
    app_name: str
    results: list = field(default_factory=list)
    teardown_problems: list = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not any(r.blocks_startup for r in self.results)

    @property
    def clean(self) -> bool:
        return all(r.outcome == PASS for r in self.results) and not self.teardown_problems

    @property
    def exit_code(self) -> int:
        """The code a refusal exits with: the blocking results' shared code, else the gate's."""
        codes = {r.exit_code for r in self.results if r.blocks_startup}
        if len(codes) == 1:
            (code,) = codes
            if isinstance(code, int) and code != 0:   # a refusal never exits 0
                return code
        return READINESS_EXIT_CODE

    def render(self, withhold: bool = False) -> str:
        """The report; ``withhold`` drops every detail, remedy and teardown text."""
        blocking = [r for r in self.results if r.blocks_startup]
        warnings = [r for r in self.results if not r.blocks_startup and r.outcome != PASS]
        if blocking:
            head = (f"refusing to start -- {len(blocking)} of {len(self.results)} checks "
                    f"did not pass (exit {self.exit_code})")
        else:
            head = f"ready -- {len(self.results)} checks"
        if warnings:
            head += f", {len(warnings)} warning(s) (warnings gate nothing)"
        width = max((len(r.name) for r in self.results), default=0)
        lines = [f"[READINESS] {self.app_name}: {head}"]
        for r in self.results:
            tag = "[" + r.outcome.upper() + "]"
            if r.outcome == BLOCKED:
                text = f"blocked by: {r.blocked_by}"
            else:
                text = "(detail withheld: redaction unavailable)" if withhold and r.detail else r.detail
            if not r.core:
                text = "(non-core) " + text
            body = text.splitlines() or [""]
            lines.append(f"  {tag:<9} {r.name:<{width}}  {body[0]}".rstrip())
            pad = " " * (14 + width)
            lines.extend(pad + extra for extra in body[1:])
            if r.remedy and r.outcome in (FAIL, WARN) and not withhold:
                lines.append(f"{pad}fix: {r.remedy}")
        if withhold and self.teardown_problems:
            lines.append(f"  [TEARDOWN] {len(self.teardown_problems)} problem(s), detail withheld")
        elif not withhold:
            lines.extend(f"  [TEARDOWN] {p}" for p in self.teardown_problems)
        return "\n".join(lines) + "\n"


def _reraise_exit(exc: BaseException) -> None:
    # A raw SystemExit and Ctrl-C keep their meaning, and end the gate without a report.
    # A check wanting its own exit code WITH the report raises ReadinessFailure(exit_code=).
    if isinstance(exc, (SystemExit, KeyboardInterrupt)):
        raise exc


def _describe(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def _where(exc: BaseException) -> str:
    frames = traceback.extract_tb(exc.__traceback__)
    return f" (at {Path(frames[-1].filename).name}:{frames[-1].lineno})" if frames else ""


def _bounded(fn: Callable[[], Any], timeout: float) -> tuple:
    """Run fn in a daemon thread; return (finished, exception or None)."""
    box: dict = {}

    def _target() -> None:
        try:
            fn()
        except BaseException as exc:  # carried to the caller, never swallowed
            box["exc"] = exc

    worker = threading.Thread(target=_target, name="readiness-check", daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        return False, None
    return True, box.get("exc")


def _failed(check: ReadinessCheck, detail: str, remedy: str = "",
            exit_code: Optional[int] = None) -> CheckResult:
    # The core / non-core boundary: the same finding refuses startup or rides along.
    return CheckResult(check.name, FAIL if check.core else WARN, detail,
                       remedy or check.remedy, check.core, exit_code=exit_code)


def _dependency_order(checks: list, known: dict) -> tuple:
    """Order checks so every dependency runs first; definition defects become errors."""
    errors: dict = {}
    by_name: dict = {}
    for check in checks:
        if check.name in by_name or check.name in known:
            errors[id(check)] = CheckResult(
                check.name, ERROR, f"duplicate check name {check.name!r}", core=check.core)
        else:
            by_name[check.name] = check
    ordered: list = []
    state: dict = {}

    def visit(check: ReadinessCheck, trail: tuple) -> None:
        if state.get(check.name) == "done" or id(check) in errors:
            return
        if check.name in trail:
            for name in trail[trail.index(check.name):]:
                errors[id(by_name[name])] = CheckResult(
                    name, ERROR, "dependency cycle: " + " -> ".join(trail + (check.name,)),
                    core=by_name[name].core)
            return
        for dep in check.depends_on:
            if dep in by_name:
                visit(by_name[dep], trail + (check.name,))
            elif dep not in known:
                errors[id(check)] = CheckResult(
                    check.name, ERROR, f"depends on unknown check {dep!r}", core=check.core)
        state[check.name] = "done"
        if id(check) not in errors:
            ordered.append(check)

    for check in checks:
        visit(check, ())
    return ordered, errors, by_name


def run_readiness(checks: Iterable[ReadinessCheck], *, app_name: str = APP_NAME,
                  prior: Iterable[CheckResult] = ()) -> ReadinessReport:
    """Construct every subsystem, verify every subsystem, decide once.

    ``prior`` carries results concluded before the checks were known (the server
    module's own construction). Nothing here exits: the caller acts on
    ``report.ready``. On a refusal every constructed subsystem is torn down here.
    """
    checks = list(checks)
    concluded: dict = {r.name: r for r in prior}
    known = dict(concluded)
    ordered, definition_errors, by_name = _dependency_order(checks, known)
    for name, check in by_name.items():
        if id(check) in definition_errors:
            concluded[name] = definition_errors[id(check)]
    constructed: list = []
    aborted_by = ""

    def unhealthy_dependency(check: ReadinessCheck, verified: bool) -> str:
        # While constructing, a dependency not yet concluded was built fine; once
        # verifying, every dependency has concluded and must be healthy.
        for dep in check.depends_on:
            result = concluded.get(dep)
            if (result is None and verified) or (result is not None and not result.healthy):
                return dep
        return ""

    def blocked(check: ReadinessCheck, by: str) -> CheckResult:
        return CheckResult(check.name, BLOCKED, core=check.core, blocked_by=by)

    def conclude(check: ReadinessCheck, result: CheckResult) -> None:
        nonlocal aborted_by
        concluded[check.name] = result
        if check.abort_on_fail and result.blocks_startup and not aborted_by:
            aborted_by = check.name

    # Phase 1: construct everything, tolerating failures.
    for check in ordered:
        if aborted_by:
            conclude(check, blocked(check, aborted_by))
            continue
        dep = unhealthy_dependency(check, verified=False)
        if dep:
            conclude(check, blocked(check, dep))
            continue
        if check.construct is None:
            continue
        try:
            check.construct()
        except BaseException as exc:
            _reraise_exit(exc)
            conclude(check, _failed(check, "construction failed: " + _describe(exc)
                                    + _where(exc)))
            continue
        constructed.append(check)

    # Phase 2: verify everything that was built, each under its own timeout.
    for check in ordered:
        if check.name in concluded:
            continue
        if aborted_by:
            conclude(check, blocked(check, aborted_by))
            continue
        dep = unhealthy_dependency(check, verified=True)
        if dep:
            conclude(check, blocked(check, dep))
            continue
        if check.verify is None:
            conclude(check, CheckResult(check.name, PASS, core=check.core, healthy=True))
            continue
        finished, exc = _bounded(check.verify, check.timeout)
        if not finished:
            result = _failed(check, f"did not finish within {check.timeout:g}s -- a hang, "
                                    "reported instead of waited on")
        elif exc is None:
            result = CheckResult(check.name, PASS, core=check.core, healthy=True)
        elif isinstance(exc, ReadinessWarning):
            result = CheckResult(check.name, WARN, str(exc), exc.remedy or check.remedy,
                                 check.core, healthy=True)
        elif isinstance(exc, ReadinessFailure):
            result = _failed(check, str(exc), exc.remedy, exc.exit_code)
        else:
            _reraise_exit(exc)
            result = CheckResult(
                check.name, ERROR, "the check raised " + _describe(exc) + _where(exc)
                + " -- not a verdict: the subsystem is UNVERIFIED (the check is broken, or"
                " it does not translate this failure into ReadinessFailure)",
                core=check.core)
        conclude(check, result)

    # Phase 3: decide once.
    results = list(prior) + [definition_errors.get(id(c)) or concluded[c.name] for c in checks]
    report = ReadinessReport(app_name, results)
    if not report.ready:
        for check in reversed(constructed):
            if check.teardown is None:
                continue
            try:
                check.teardown()
            except BaseException as exc:
                _reraise_exit(exc)
                report.teardown_problems.append(f"{check.name}: {_describe(exc)}")
    return report


def _construct_server_module() -> tuple:
    """Import the server module (constructing what it builds at import time)."""
    try:
        # SERVER_PACKAGE is "" for a project whose server module sits directly
        # under the package root, so the segment is omitted rather than empty.
        _rel = f"..{SERVER_PACKAGE}.{SERVER_MODULE}" if SERVER_PACKAGE else f"..{SERVER_MODULE}"
        server = importlib.import_module(_rel, __package__)
    except BaseException as exc:
        _reraise_exit(exc)
        return None, CheckResult(SERVER_MODULE_CHECK, FAIL,
                                 "construction failed: " + traceback.format_exc().rstrip())
    return server, CheckResult(SERVER_MODULE_CHECK, PASS, healthy=True)


def _server_checks(server: Any) -> tuple:
    """The checks the server module declares via its optional readiness_checks()."""
    declare = getattr(server, "readiness_checks", None)
    if server is None or declare is None:
        return [], []
    try:
        return list(declare()), []
    except BaseException as exc:
        _reraise_exit(exc)
        return [], [CheckResult("readiness_checks", ERROR,
                                "the server module's readiness_checks() raised "
                                + _describe(exc) + _where(exc))]


# ---------------------------------------------------------------------------
# The logging chain: core checks the gate runs for EVERY server module
# ---------------------------------------------------------------------------
# A degraded log is a failed server (ruled 2026-09-23): if the logging chain cannot come up,
# the whole server refuses to start, before it serves. Each check EXERCISES its part --
# a planted secret must come back redacted with a placeholder the scanner recognises, and
# every log directory must take a write -- because an import that resolves proves nothing.
# The self-tests live in observability/log_redaction.py, imported lazily like _write_crash's.

LOG_REDACTION_CHECK = "log-redaction"
LOG_SINKS_CHECK = "log-sinks"

# Static on purpose: with redaction unavailable the report withholds every detail and remedy
# (they may carry data), but these carry none, so the refusal still names its fix.
_LOGGING_FIXES = {
    LOG_REDACTION_CHECK: (
        "restore the logging chain from the daemon-service template -- "
        "observability/log_redaction.py, and the canonical content scanner "
        "(components/runtime/resources/claude-runtime/scripts/content_scanner.py in the "
        "template's source repo) at security/common/content_scanner.py -- then restart"),
    LOG_SINKS_CHECK: (
        "make each named log directory writable by the account the server runs as "
        "(a path that is a file, a full disk or a permission change), then restart; "
        "an enabled reveal buffer must also be owner-only and have the cryptography "
        "package installed (it encrypts every entry) -- or set "
        "reveal_buffer.retention_minutes to 0 in config.json to turn it off"),
}


def _log_redaction() -> Any:
    """observability/log_redaction.py, or a ReadinessFailure naming it."""
    try:
        from ..observability import log_redaction
    except Exception as exc:
        raise ReadinessFailure(
            "observability/log_redaction.py could not be imported (" + _describe(exc) + ")",
            remedy=_LOGGING_FIXES[LOG_REDACTION_CHECK]) from exc
    return log_redaction


def _verify_log_redaction() -> None:
    log_redaction = _log_redaction()
    try:
        log_redaction.verify_redaction_chain()
    except log_redaction.RedactionUnavailable as exc:
        raise ReadinessFailure(
            f"{exc} [missing: {exc.missing}; expected: {exc.expected or '?'}]",
            remedy=_LOGGING_FIXES[LOG_REDACTION_CHECK]) from exc


def _verify_log_sinks() -> None:
    log_redaction = _log_redaction()
    sinks, problems = [], []
    try:
        sinks.append(_crash_log_dir())
    except Exception as exc:
        problems.append("the crash.log directory could not be resolved (" + _describe(exc) + ")")
    try:
        from .paths import get_logs_dir
        sinks.append(get_logs_dir())
    except Exception as exc:
        problems.append("the logs directory could not be resolved (infrastructure/paths.py "
                        "get_logs_dir: " + _describe(exc) + ")")
    try:
        log_redaction.verify_log_sinks(sinks)
    except log_redaction.LogSinkUnwritable as exc:
        problems.append(str(exc))
    # The reveal buffer is a raw sink: when enabled it must write, stay owner-only and fit
    # its bound, or the server refuses rather than silently recording nothing. Off: no-op.
    try:
        log_redaction.verify_reveal_buffer()
    except log_redaction.RevealBufferUnavailable as exc:
        problems.append(str(exc))
    if problems:
        raise ReadinessFailure("; ".join(problems), remedy=_LOGGING_FIXES[LOG_SINKS_CHECK])


def _logging_checks() -> list:
    return [ReadinessCheck(LOG_REDACTION_CHECK, verify=_verify_log_redaction),
            ReadinessCheck(LOG_SINKS_CHECK, verify=_verify_log_sinks)]


def _logging_fixes(report: ReadinessReport) -> str:
    """The failed logging checks' static fixes, for the report written with detail withheld."""
    return "".join(f"  fix ({r.name}): {_LOGGING_FIXES[r.name]}\n" for r in report.results
                   if r.name in _LOGGING_FIXES and r.outcome == FAIL)


def main() -> None:
    """Crash-protected server entry point.

    Catches ALL exceptions -- including import errors from the server
    module itself -- and logs them to {logs_dir}/crash.log before exiting.

    SystemExit is re-raised so exit codes (e.g., 48 for port conflict)
    propagate correctly to the bootstrap/dispatcher for handling.

    The readiness gate runs first: _main_inner() -- and with it the listener
    bind -- is reached only when every core check passed.
    """
    crash_log = _get_crash_log_path()
    serving = False

    try:
        _server, server_result = _construct_server_module()
        checks, collection_errors = _server_checks(_server)
        report = run_readiness(_logging_checks() + checks,
                               prior=[server_result, *collection_errors])
        if not report.ready:
            _write_crash(crash_log, report.render(),
                         report.render(withhold=True) + _logging_fixes(report), refused=True)
            sys.exit(report.exit_code)
        _clear_refusal_marker()
        if not report.clean:
            # warnings ride along; they gate nothing
            _write_crash(crash_log, report.render(), report.render(withhold=True))
        _main_inner = _server._main_inner
        serving = True
        _main_inner()
    except SystemExit:
        raise  # Let exit codes propagate (e.g., 48 = port conflict)
    except Exception as exc:
        _write_crash(
            crash_log,
            f"[CRASH] {APP_NAME} server (PID {os.getpid()}) crashed\n"
            f"{traceback.format_exc()}\n",
            _withheld_crash(exc),
            refused=not serving,   # a crash before _main_inner() is a start that never happened
        )
        sys.exit(1)
