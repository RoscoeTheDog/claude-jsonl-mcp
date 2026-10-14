#!/usr/bin/env python3
"""Run claude-jsonl-mcp's local gate workflow on this machine.

GitHub Actions is disabled on this repository, so nothing runs on GitHub. The
workflow file `.github/workflows/local-gate.yml` stays the SINGLE list of gate
steps; this runner executes each step's `run:` block through bash from the repo
root and reports per-step pass/fail, so the local gate and the dormant remote
definition cannot drift apart. Ported verbatim from ankrd's runner (itself ported
from claude-code-tooling's runner of the same name); the promote procedure and the
drain's gate-pass record look for this exact path and its last summary line.

Skipped on purpose: `uses:` steps (checkout / setup-python) and `pip install`
steps (environment setup -- dependencies are expected to be present already;
installing them is a runtime:P9-dependency-isolation decision, not a CI step).

Usage:
    python .github/run_workflow_local.py               # stop at first FAIL
    python .github/run_workflow_local.py --keep-going  # run every step
    python .github/run_workflow_local.py --only marker # substring filter on step name
Exit code: 0 when every executed step passed, 1 otherwise.
"""

from __future__ import annotations

import argparse
import pathlib
import re
import shutil
import subprocess
import sys
import time

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="backslashreplace")
    except (AttributeError, OSError):
        pass

REPO = pathlib.Path(__file__).resolve().parents[1]
WORKFLOW = REPO / ".github" / "workflows" / "local-gate.yml"
# A step that names its own `--process-timeout` is reported against it, so a test step creeping
# toward its limit is seen before it starts failing every merge.
_LIMIT_RE = re.compile(r"--process-timeout[= ](\d+)")
NEAR_LIMIT = 0.75


def load_steps(path: pathlib.Path) -> list[tuple[str, dict]]:
    try:
        import yaml  # PyYAML
    except ImportError:
        sys.exit(
            "[ERROR] PyYAML is not importable; install it in the active environment "
            "(pip install pyyaml) or run the workflow's `run:` steps by hand"
        )
    if not path.is_file():
        sys.exit(f"[ERROR] workflow file missing: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    steps: list[tuple[str, dict]] = []
    for job_name, job in (data.get("jobs") or {}).items():
        for step in (job or {}).get("steps") or []:
            steps.append((job_name, step))
    return steps


def time_report(results: list[tuple[str, str, str, float]], limits: dict[str, int]) -> list[str]:
    """One line per executed step that names a `--process-timeout`: its time against that limit.
    WARN at NEAR_LIMIT of the limit."""
    out = []
    for name, verdict, _note, elapsed in results:
        if verdict not in ("PASS", "FAIL") or name not in limits:
            continue
        limit = limits[name]
        tag = "WARN" if elapsed >= NEAR_LIMIT * limit else "INFO"
        out.append(f"[{tag}] {name}: {elapsed:.1f}s of its {limit}s --process-timeout "
                   f"({elapsed / limit:.0%})")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Execute the workflow's run: steps locally.")
    ap.add_argument("--workflow", default=str(WORKFLOW), help="workflow yaml to execute")
    ap.add_argument("--only", help="run only steps whose name contains this substring")
    ap.add_argument("--keep-going", action="store_true", help="run every step even after a failure")
    args = ap.parse_args()

    bash = shutil.which("bash")
    if not bash:
        sys.exit("[ERROR] bash not found on PATH (on Windows, Git Bash provides it)")

    steps = load_steps(pathlib.Path(args.workflow))
    results: list[tuple[str, str, str, float]] = []
    limits: dict[str, int] = {}
    stopped_early = False

    for _job, step in steps:
        name = str(step.get("name") or step.get("uses") or "<unnamed>")
        run = step.get("run")
        if run is None:
            results.append((name, "SKIP", "uses: step", 0.0))
            continue
        if run.strip().startswith("pip install"):
            results.append((name, "SKIP", "env setup", 0.0))
            continue
        if args.only and args.only.lower() not in name.lower():
            results.append((name, "SKIP", "--only filter", 0.0))
            continue

        if m := _LIMIT_RE.search(run):
            limits[name] = int(m.group(1))
        print(f"== {name}", flush=True)
        t0 = time.monotonic()
        proc = subprocess.run([bash, "-e", "-o", "pipefail", "-c", run], cwd=REPO)
        elapsed = time.monotonic() - t0
        ok = proc.returncode == 0
        results.append((name, "PASS" if ok else "FAIL", f"exit {proc.returncode}", elapsed))
        if not ok and not args.keep_going:
            stopped_early = True
            break

    width = max(len(r[0]) for r in results) if results else 0
    print("\n== summary", flush=True)
    for name, verdict, note, elapsed in results:
        print(f"[{verdict}] {name.ljust(width)}  {note}  ({elapsed:.1f}s)")
    for ln in time_report(results, limits):
        print(ln)

    executed = [r for r in results if r[1] in ("PASS", "FAIL")]
    failed = [r for r in results if r[1] == "FAIL"]
    line = f"\n{len(executed) - len(failed)}/{len(executed)} executed steps passed"
    if failed:
        line += f"; {len(failed)} FAILED"
    if stopped_early:
        line += " (stopped at first failure; use --keep-going to run the rest)"
    print(line)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
