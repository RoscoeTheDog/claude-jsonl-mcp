#!/usr/bin/env python3
"""Ratchet checks for claude-jsonl-mcp's local gate (ported from ankrd's, 2026-10-14).

It requires NO REGRESSION against a committed baseline that may only shrink. An empty
known-failures file makes the tests check a plain "the whole suite is green":

  tests   the pytest run's failing/erroring node IDs must equal the baseline in
          .github/gate-baseline/known-test-failures.txt. A failure NOT in it fails the step
          (a regression). A baseline entry that no longer fails ALSO fails the step until it is
          removed, so a fix lands together with its baseline edit and the list only shrinks.
  ruff-f  `ruff check src --select F` (pyflakes: undefined names, unused imports, ...) must not
          exceed the ceiling in .github/gate-baseline/ruff-f-src.txt; a count BELOW it fails
          the same way until the ceiling is lowered.

`--prune` applies the shrink half for you: it rewrites the baseline to drop what got better and
never adds anything. A new failure is never written into the baseline by this tool.

Tests listed in .github/gate-baseline/flaky-tests.txt failed in one of two identical runs and
passed in the other; they count in neither direction.

Usage:
    python .github/gate_baseline.py tests [--prune]
    python .github/gate_baseline.py ruff-f [--prune]
Exit code: 0 when the measurement equals the baseline, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="backslashreplace")
    except (AttributeError, OSError):
        pass

REPO = pathlib.Path(__file__).resolve().parents[1]
BASE = REPO / ".github" / "gate-baseline"
KNOWN_TESTS = BASE / "known-test-failures.txt"
FLAKY_TESTS = BASE / "flaky-tests.txt"
RUFF_F_CEILING = BASE / "ruff-f-src.txt"
# The wrapper every pytest run here goes through (runtime:P12-pytest-execution): it force-kills
# the Windows teardown hang and says when a run was cut short. The gate is local-only, so the
# runtime install on this machine is part of the gate's environment.
RUN_PYTEST = pathlib.Path.home() / ".claude" / "resources" / "claude-runtime" / "scripts" / "run_pytest.py"
# Sized for a machine shared with parallel agent work (kept from ankrd, where at 30 s per test a
# loaded machine timed out tests that pass unloaded).
TEST_TIMEOUT = 120
PROCESS_TIMEOUT = 1800

# What the test step runs. No exclusions -- do not add one to get a merge through.
PYTEST_ARGS = [
    "tests/",
    "--continue-on-collection-errors",
    "-p", "no:cacheprovider",
    "-o", "addopts=",               # drop pyproject's -q/--cov: the summary must print, coverage is not gated
    "--strict-markers", "-q", "--tb=no", "-rfE",
]
_RESULT_RE = re.compile(r"^(FAILED|ERROR) (\S+)")
_SUMMARY_RE = re.compile(r"\b\d+ (passed|failed|errors?)\b.* in [0-9.]+s")


def _ids(path: pathlib.Path) -> list[str]:
    if not path.is_file():
        return []
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]


def read_known() -> list[str]:
    return _ids(KNOWN_TESTS)


def write_known(ids: set[str]) -> None:
    head = [ln for ln in KNOWN_TESTS.read_text(encoding="utf-8").splitlines()
            if ln.lstrip().startswith("#")] if KNOWN_TESTS.is_file() else []
    KNOWN_TESTS.write_text("\n".join(head + sorted(ids)) + "\n", encoding="utf-8", newline="\n")


def run_tests() -> tuple[set[str], str]:
    if not RUN_PYTEST.is_file():
        sys.exit(f"[ERROR] {RUN_PYTEST} missing; the gate runs pytest only through that wrapper")
    # Run pytest with every per-user directory pointed at a scratch folder, so even a test that
    # escapes the conftest isolation cannot reach the live service's config or venv under
    # %LOCALAPPDATA%\claude-jsonl-mcp (the deployed service other sessions depend on).
    import tempfile
    scratch = pathlib.Path(tempfile.mkdtemp(prefix="claude-jsonl-mcp-gate-home-"))
    env = dict(os.environ)
    # not HOME/USERPROFILE: tests check that paths stay under home. Not the XDG_* variables
    # either: the Linux-path tests assume them unset, and the deployed service lives under
    # LOCALAPPDATA on this machine (measured 2026-10-14: setting XDG_* failed 3 such tests).
    for var in ("LOCALAPPDATA", "APPDATA"):
        (scratch / var.lower()).mkdir(parents=True, exist_ok=True)
        env[var] = str(scratch / var.lower())
    proc = subprocess.run(
        [sys.executable, str(RUN_PYTEST), f"--timeout={TEST_TIMEOUT}",
         f"--process-timeout={PROCESS_TIMEOUT}", *PYTEST_ARGS],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
    )
    out = proc.stdout + proc.stderr
    summary = [ln for ln in out.splitlines() if _SUMMARY_RE.search(ln)]
    if not summary or "INCOMPLETE RUN" in out:
        print(out[-4000:])
        sys.exit("[FAIL] the test run did not finish with a pytest summary line; a cut-short run "
                 "proves nothing about what it did not reach")
    failing = {m.group(2) for ln in out.splitlines() if (m := _RESULT_RE.match(ln))}
    return failing, summary[-1].strip("= ").strip()


def cmd_tests(prune: bool) -> int:
    flaky = _ids(FLAKY_TESTS)

    def is_flaky(node: str) -> bool:
        # an entry is one test ID, or a test file path covering every test in it
        return any(node == f or node.startswith(f + "::") for f in flaky)

    raw_known = read_known()
    known = {k for k in raw_known if not is_flaky(k)}
    # A FILE entry (no `::`) is a test file that failed to collect: every test in it was failing,
    # uncounted. When it collects again its remaining failures are not new -- they were covered.
    file_entries = {k for k in known if "::" not in k}

    def covered(node: str) -> bool:
        return node in known or any(node.startswith(fe + "::") for fe in file_entries)

    failing, summary = run_tests()
    # pytest's own summary line, bare: the drain's gate-pass record reads it from the gate output
    print(summary)
    flaky_failed = sorted(f for f in failing if is_flaky(f))
    if flaky_failed:
        print(f"[INFO] {len(flaky_failed)} listed-flaky test(s) failed this run (not counted): "
              + ", ".join(flaky_failed))
    failing = {f for f in failing if not is_flaky(f)}
    new = sorted(f for f in failing if not covered(f))
    fixed = sorted(known - failing)
    # a file entry that now collects is REFINED, not fixed: it is replaced by the tests in it that
    # still fail -- what the baseline tolerates shrinks from "the whole file" to "these tests"
    refined = {fe: sorted(f for f in failing if f.startswith(fe + "::"))
               for fe in fixed if fe in file_entries}
    refined = {fe: under for fe, under in refined.items() if under}
    if new:
        print(f"[FAIL] {len(new)} failure(s) not in the baseline -- a regression:")
        for n in new:
            print(f"    {n}")
    if fixed and prune:
        keep = set(raw_known) - set(fixed)
        for under in refined.values():
            keep |= set(under)
        write_known(keep)
        print(f"[OK] pruned {len(fixed) - len(refined)} entr(y/ies) that no longer fail and refined "
              f"{len(refined)} file entr(y/ies) to the tests in them that still fail "
              f"({len(raw_known)} -> {len(keep)} lines in {KNOWN_TESTS.name})")
        fixed = []
    elif fixed:
        print(f"[FAIL] {len(fixed)} baseline entr(y/ies) changed -- update the baseline "
              f"(`python .github/gate_baseline.py tests --prune`) in the same change:")
        for f in fixed:
            note = (f"  (now collects; {len(refined[f])} test(s) in it still fail and replace it)"
                    if f in refined else "  (no longer fails)")
            print(f"    {f}{note}")
    if not new and not fixed:
        print(f"[OK] failures match the baseline exactly ({len(known)} known)")
    return 1 if (new or fixed) else 0


def cmd_ruff_f(prune: bool) -> int:
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "src", "--select", "F", "--output-format", "json",
         "--exit-zero"],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    try:
        findings = json.loads(proc.stdout or "[]")
    except ValueError:
        print(proc.stdout[-2000:], proc.stderr[-2000:])
        sys.exit("[FAIL] ruff did not return JSON")
    count = len(findings)
    ceiling = int(RUFF_F_CEILING.read_text(encoding="utf-8").split()[0])
    print(f"[INFO] ruff --select F on src: {count} finding(s), ceiling {ceiling}")
    if count > ceiling:
        print(f"[FAIL] {count - ceiling} more than the ceiling -- a regression:")
        for f in findings:
            print(f"    {f.get('filename')}:{(f.get('location') or {}).get('row')} {f.get('code')} "
                  f"{f.get('message')}")
        return 1
    if count < ceiling:
        if prune:
            RUFF_F_CEILING.write_text(f"{count}\n", encoding="utf-8", newline="\n")
            print(f"[OK] ceiling lowered to {count}")
            return 0
        print(f"[FAIL] below the ceiling -- lower it to {count} "
              f"(`python .github/gate_baseline.py ruff-f --prune`) in the same change")
        return 1
    print("[OK] at the ceiling")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("check", choices=["tests", "ruff-f"])
    ap.add_argument("--prune", action="store_true", help="shrink the baseline to what still fails")
    args = ap.parse_args()
    return cmd_tests(args.prune) if args.check == "tests" else cmd_ruff_f(args.prune)


if __name__ == "__main__":
    sys.exit(main())
