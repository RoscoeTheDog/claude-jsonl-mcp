#!/usr/bin/env python3
# [TEMPLATE:FILE id=01M4S7XSN1ENRSTNBNDJTQ61DH]
"""The SERVICE TREE: the separate clone an editable (dev-mode) service runs from.

An editable install links the service's venv to a source tree, so the service runs whatever
that tree holds. Linked to the project's own work checkout, the checkout cannot move: switching
a branch, a half-written edit or a conflicted merge changes the code a running service imports
(workers re-import, the parent does not), and the checkout gets pinned to keep the service alive
-- on a commit nobody gated. So the editable install points at a dedicated clone instead,
DETACHED at the last commit promoted to the primary branch, and the clone moves only when a
promote lands.

Never a worktree: a linked worktree shares the work checkout's repository, and branch-lifecycle
tooling prunes landed worktrees, which would delete the code the service runs from. The tree is
always a separate clone; ``prepare`` and ``refresh`` refuse a worktree.

Usage (from the project's scripts/ directory, or any checkout of the project):
    python scripts/service_tree.py show       # the service tree this machine declares (exit 3: none)
    python scripts/service_tree.py refresh    # fetch, check out the newly promoted SHA, restart

Run ``refresh`` after every promote. The installer creates the tree and its record:
    python -m installer install --editable --service-tree <path>

The record is ``service-tree.json`` in the installer's per-user directory (beside the venv whose
editable link it describes). Exit codes: 0 done | 1 refused or failed | 3 no service tree declared.

IMPORTANT: This file uses ONLY Python stdlib. No third-party imports.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional, Tuple

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="backslashreplace")
    except (AttributeError, OSError):
        pass

RECORD_NAME = "service-tree.json"


class ServiceTreeError(Exception):
    """A refusal: the tree (or the repository) is not one a service may run from."""


# ============================================================
# git
# ============================================================

def _git(cwd: Path, *args: str, check: bool = True, timeout: int = 300) -> str:
    env = dict(os.environ)
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):  # never inherit another checkout's
        env.pop(name, None)
    result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                            timeout=timeout, env=env)
    if check and result.returncode != 0:
        raise ServiceTreeError(f"git {' '.join(args)} failed in {cwd}: "
                               f"{(result.stderr or result.stdout).strip()[:300]}")
    return result.stdout.strip() if result.returncode == 0 else ""


def _same_path(a: Path, b: Path) -> bool:
    return os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve()))


def _toplevel(path: Path) -> Optional[Path]:
    top = _git(path, "rev-parse", "--show-toplevel", check=False)
    return Path(top) if top else None


def _roots(path: Path) -> set:
    return set(_git(path, "rev-list", "--max-parents=0", "--all", check=False).split())


def remote_default(tree: Path, timeout: int = 60) -> Tuple[Optional[str], str]:
    """origin's default branch, asked of the remote itself -> (name, why-not when None).

    Never the tree's local ``refs/remotes/origin/HEAD``: git writes that once, at clone, and no
    fetch updates it, so it names whatever the default was when the tree was cloned (#506).
    """
    try:
        out = _git(tree, "ls-remote", "--symref", "origin", "HEAD", check=False, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, f"git ls-remote origin did not answer within {timeout}s"
    for line in out.splitlines():
        ref, _, name = line.partition("\t")
        if name == "HEAD" and ref.startswith("ref: refs/heads/"):
            return ref[len("ref: refs/heads/"):], ""
    return None, "git ls-remote origin named no default branch (origin unreachable, or HEAD not advertised)"


def primary_branch(tree: Path, declared: Optional[str] = None) -> str:
    """The primary branch the tree follows: origin's default, as the remote reports it NOW.

    ``declared`` is the primary already on record (``service-tree.json``). When the remote and
    the record disagree this REFUSES, naming both, rather than guess which one was promoted to.
    When the remote cannot say, the declared primary is used and a warning names why; with
    nothing declared either, it refuses -- the local origin/HEAD alone is never trusted.
    """
    remote, why = remote_default(tree)
    if remote and declared and remote != declared:
        raise ServiceTreeError(f"{tree}: origin's default branch is {remote}, but the service tree "
                               f"record declares {declared}; correct 'primary' in {RECORD_NAME} (or "
                               "re-run the installer) once you know which one promotes land on")
    if remote:
        if not _git(tree, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{remote}", check=False):
            raise ServiceTreeError(f"{tree}: origin's default branch {remote} is not fetched (origin/{remote} missing)")
        return remote
    if declared:
        print(f"[WARN] {why}; using the declared primary {declared}", file=sys.stderr)
        return declared
    raise ServiceTreeError(f"{tree}: cannot tell origin's primary branch: {why}; "
                           "the local origin/HEAD is not trusted (git never updates it after clone)")


def check_tree(tree: Path, repo: Path, *, require_detached: bool = True) -> None:
    """Refuse a tree a service must not run from. Raises ServiceTreeError naming why.

    - not the top of a git checkout;
    - a linked worktree (its git dir differs from its common dir): the service tree is a CLONE;
    - not a clone of ``repo`` (no root commit in common);
    - on a branch, when ``require_detached``: the installer leaves the tree detached, so a branch
      means someone is working in it;
    - tracked changes: a checkout would carry or lose them.
    """
    top = _toplevel(tree) if tree.is_dir() else None
    if top is None or not _same_path(top, tree):
        raise ServiceTreeError(f"{tree} is not the top of a git checkout")
    git_dir = (tree / _git(tree, "rev-parse", "--git-dir")).resolve()
    common = (tree / _git(tree, "rev-parse", "--git-common-dir")).resolve()
    if not _same_path(git_dir, common):
        raise ServiceTreeError(f"{tree} is a linked worktree: a service tree is a separate clone "
                               "(worktrees are pruned once their branch lands, deleting the code the service runs)")
    if not (_roots(tree) & _roots(repo)):
        raise ServiceTreeError(f"{tree} is not a clone of {repo} (no root commit in common)")
    if require_detached:
        branch = _git(tree, "symbolic-ref", "-q", "--short", "HEAD", check=False)
        if branch:
            raise ServiceTreeError(f"{tree} is on branch {branch}: a service tree is always detached "
                                   "at a promoted commit; someone is working in it")
    dirty = _git(tree, "status", "--porcelain", "--untracked-files=no")
    if dirty:
        raise ServiceTreeError(f"{tree} has uncommitted changes to tracked files:\n{dirty[:500]}")


def prepare(tree: Path, repo: Path) -> dict:
    """Create or reuse the service tree and detach it at origin's primary branch.

    ``repo`` is the checkout the installer runs from; the tree is cloned from ITS origin, so it
    fetches promoted commits from where they are published. An absent or empty ``tree`` is cloned;
    an existing one must pass ``check_tree`` (a clean clone on a branch is accepted and detached).
    Returns the record: path, origin, primary, sha.
    """
    tree = Path(tree).expanduser().resolve()
    repo_top = _toplevel(Path(repo))
    if repo_top is None:
        raise ServiceTreeError(f"{repo} is not a git checkout; a service tree is cloned from one")
    if _same_path(tree, repo_top) or repo_top.resolve() in tree.parents:
        raise ServiceTreeError(f"{tree} is the checkout the installer runs from (or inside it): "
                               "the service tree is a separate clone")
    origin = _git(repo_top, "remote", "get-url", "origin", check=False)
    if not origin:
        raise ServiceTreeError(f"{repo_top} has no origin remote to clone the service tree from")
    if not tree.exists() or (tree.is_dir() and not any(tree.iterdir())):
        tree.parent.mkdir(parents=True, exist_ok=True)
        _git(tree.parent, "clone", "--no-checkout", origin, str(tree), timeout=1800)
    else:
        check_tree(tree, repo_top, require_detached=False)
        _git(tree, "fetch", "origin", timeout=600)
    primary = primary_branch(tree)
    sha = _git(tree, "rev-parse", f"refs/remotes/origin/{primary}")
    _git(tree, "checkout", "--quiet", "--detach", sha)
    return {"path": str(tree), "origin": origin, "primary": primary, "sha": sha}


# ============================================================
# The record (machine-local; beside the venv)
# ============================================================

def user_dir(app_name: str) -> Path:
    """The installer's per-user directory -- the same rule as installer/_core.py get_paths()."""
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / app_name
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support" / app_name
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / app_name


def read_record(directory: Path) -> Optional[dict]:
    path = Path(directory) / RECORD_NAME
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def write_record(directory: Path, record: dict) -> Path:
    path = Path(directory) / RECORD_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    data = dict(record, updated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def forget_record(directory: Path) -> bool:
    path = Path(directory) / RECORD_NAME
    if path.is_file():
        path.unlink()
        return True
    return False


# ============================================================
# The service manager
# ============================================================

def _wait_sc(service: str, want: str, timeout: float) -> str:
    deadline = time.time() + timeout
    state = "UNKNOWN"
    while True:
        out = subprocess.run(["sc", "query", service], capture_output=True, text=True, timeout=30)
        text = out.stdout + out.stderr
        state = next((s for s in ("STOP_PENDING", "START_PENDING", "RUNNING", "STOPPED") if s in text),
                     "NOT INSTALLED" if "1060" in text else "UNKNOWN")
        if state == want or time.time() >= deadline:
            return state
        time.sleep(1)


def restart_service(app_name: str) -> Tuple[bool, str]:
    """Restart the installed service through the platform's service manager -> (ok, state).

    Windows: ``sc stop`` then ``sc start``; the installer granted the installing user start and
    stop on the service, so no elevation is needed. Linux: ``systemctl --user restart``. macOS:
    ``launchctl kickstart -k``.
    """
    service = f"{app_name}-daemon"
    if sys.platform == "win32":
        subprocess.run(["sc", "stop", service], capture_output=True, text=True, timeout=60)
        state = _wait_sc(service, "STOPPED", 60)
        if state != "STOPPED":
            return False, state
        started = subprocess.run(["sc", "start", service], capture_output=True, text=True, timeout=60)
        state = _wait_sc(service, "RUNNING", 60)
        if state != "RUNNING":
            return False, f"{state} ({(started.stdout + started.stderr).strip()[:200]})"
        return True, state
    if sys.platform == "darwin":
        label = f"gui/{os.getuid()}/com.{app_name}.daemon"
        out = subprocess.run(["launchctl", "kickstart", "-k", label], capture_output=True, text=True, timeout=60)
        return out.returncode == 0, "RUNNING" if out.returncode == 0 else (out.stderr.strip()[:200] or "FAILED")
    out = subprocess.run(["systemctl", "--user", "restart", service], capture_output=True, text=True, timeout=120)
    state = subprocess.run(["systemctl", "--user", "is-active", service], capture_output=True, text=True,
                           timeout=30).stdout.strip() or "unknown"
    return out.returncode == 0 and state == "active", state


# ============================================================
# refresh
# ============================================================

def refresh(tree: Path, repo: Path, *, primary: Optional[str] = None, expect: Optional[str] = None,
            restart: Callable[[], Tuple[bool, str]]) -> dict:
    """Move the service tree to origin's newly promoted primary SHA and restart the service.

    Refuses (ServiceTreeError, nothing changed) a tree ``check_tree`` refuses, a failed fetch, an
    origin default branch that is not the recorded ``primary``, and an origin primary that is not
    ``expect`` when given. An unchanged SHA is not restarted. Returns
    old, new, changed, restarted, state; ``ok`` is False when the restart failed -- the tree has
    then moved but the service still runs the old code until it restarts.
    """
    tree = Path(tree).expanduser().resolve()
    check_tree(tree, Path(repo))
    old = _git(tree, "rev-parse", "HEAD")
    _git(tree, "fetch", "origin", timeout=600)
    branch = primary_branch(tree, declared=primary)
    new = _git(tree, "rev-parse", f"refs/remotes/origin/{branch}")
    if expect and not new.startswith(expect.strip()):
        raise ServiceTreeError(f"origin/{branch} is {new}, not the expected {expect}: "
                               "fetch again after the promote lands, or check what was pushed")
    result = {"tree": str(tree), "primary": branch, "old": old, "new": new,
              "changed": new != old, "restarted": False, "state": None, "ok": True}
    if new == old:
        return result
    _git(tree, "checkout", "--quiet", "--detach", new)
    ok, state = restart()
    result.update(restarted=ok, state=state, ok=ok)
    return result


# ============================================================
# CLI
# ============================================================

def _load_app_name(repo: Path) -> str:
    """APP_NAME from the project's values module, loaded BY PATH (src/<pkg>/template_values.py)."""
    import importlib.util
    hits = sorted(set(repo.glob("src/*/template_values.py")) | set(repo.glob("*/src/template_values.py")))
    if len(hits) != 1:
        raise ServiceTreeError(f"expected exactly one template_values.py under {repo}, found {len(hits)}")
    spec = importlib.util.spec_from_file_location("template_values", hits[0])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.APP_NAME


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description="The service tree an editable service runs from")
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1],
                        help="the project checkout (default: the one holding this script)")
    sub = parser.add_subparsers(dest="command", required=True)
    show = sub.add_parser("show", help="print the service tree this machine declares (exit 3: none)")
    show.add_argument("--json", action="store_true")
    ref = sub.add_parser("refresh", help="move the tree to the promoted SHA and restart the service")
    ref.add_argument("--tree", type=Path, help="the service tree (default: the declared one)")
    ref.add_argument("--expect", help="the SHA the promote pushed; refuse when origin's primary differs")
    ref.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        app_name = _load_app_name(args.repo)
        directory = user_dir(app_name)
        record = read_record(directory)
        if args.command == "show":
            if record is None:
                print(f"[INFO] no service tree declared on this machine ({directory / RECORD_NAME})")
                return 3
            print(json.dumps(record, indent=2) if args.json else
                  f"[OK] service tree {record['path']} at {record.get('sha', '?')[:12]} "
                  f"(origin/{record.get('primary', '?')}); record {directory / RECORD_NAME}")
            return 0
        if args.tree is None and record is None:
            print(f"[INFO] no service tree declared on this machine ({directory / RECORD_NAME}); nothing to refresh")
            return 3
        tree = args.tree or Path(record["path"])
        result = refresh(tree, args.repo, primary=(record or {}).get("primary"), expect=args.expect,
                         restart=lambda: restart_service(app_name))
        if record is not None and _same_path(Path(record["path"]), tree):
            write_record(directory, dict(record, sha=result["new"]))
    except ServiceTreeError as exc:
        print(f"[ERROR] refused: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2))
    elif not result["changed"]:
        print(f"[OK] service tree {result['tree']} already at origin/{result['primary']} "
              f"{result['new'][:12]}; service not restarted")
    else:
        tag = "[OK]" if result["ok"] else "[ERROR]"
        print(f"{tag} service tree {result['tree']}: {result['old'][:12]} -> {result['new'][:12]} "
              f"(origin/{result['primary']}); service {app_name}-daemon: {result['state']}")
        if not result["ok"]:
            print("        the tree moved but the service did not restart: it runs the old code until it does",
                  file=sys.stderr)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
