#!/usr/bin/env python3
# [TEMPLATE:FILE id=01KR6NJHDTSA7BZV8WMNGBRAHR]
"""
validate_urds.py - URDS v1.1 compliance validator.

Machine-checks an adopter repo against URDS v1.1 rules (see
urds/resources/SSOT/urds.md). Invoked by urds
init flows, by PULL_URDS_PROTOCOL post-fetch step, and manually by
adopter agents / developers.

Usage:
    python scripts/validate_urds.py [--json] [--fix-safe] [--rule <RULE_ID>]

Exit codes:
    0 = all rules pass
    1 = one or more rules failed (error-level)
    2 = warnings only (no errors)
    3 = validator internal or usage error, e.g. a bad --root or an unknown
        --rule (not a compliance issue)
    A SKIPPED rule (one that could not check this repo) changes no exit code.

STATUS: v1.0 scaffolding. Not all rule checks are implemented yet; each
rule function has a clear TODO for its check logic. The structure is
complete and reflects URDS v1.1's full rule set.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Callable


SCHEMA_VERSION = "1.1"

# Directory names never graded as adopter scaffolding (dependency trees, build
# output, VCS internals, the P8 recycle bin).
_SKIP_DIR_NAMES = ("node_modules", ".venv", "vendor", ".git", "target", "build", ".agent-recycle")

# The PUSH protocols park a full clone of the upstream repo INSIDE the adopter
# (default `.claude-tooling/upstream-clone`; urds fs v2.8.0 / daemon-service
# v2.17.0). It is a NESTED git repository: its `.git` sits at its own root, so
# the ".git" name never appears in the parts of a file inside it, and
# `.gitignore` is irrelevant to a filesystem walk. Every rglob in this
# validator must skip it, or upstream's own templates get graded as the
# adopter's (#59: AM1 failed on four upstream CLAUDE.md files, and PULL STEP
# 7.1 HALTs every sync on that).
_SKIP_REL_PREFIXES = ((".claude-tooling", "upstream-clone"),)


def _skip_path(path: Path, root: Path) -> bool:
    """True when `path` must not be graded as part of the adopter's tree.

    Three tests, cheapest first: a skip-listed directory name anywhere in the
    path; a known nested-clone prefix under `root`; a nested git repository
    (any ancestor strictly below `root` that carries `.git` -- a directory, or
    the pointer file a worktree leaves).
    """
    if any(p in path.parts for p in _SKIP_DIR_NAMES):
        return True
    try:
        rel_parts = path.relative_to(root).parts
    except ValueError:
        rel_parts = ()
    if any(rel_parts[: len(prefix)] == prefix for prefix in _SKIP_REL_PREFIXES):
        return True
    for parent in path.parents:
        if parent == root or len(parent.parts) <= len(root.parts):
            break
        if (parent / ".git").exists():
            return True
    return False


# ==========================================================================
# Rule result types
# ==========================================================================


@dataclass
class RuleResult:
    """Outcome of a single rule check."""
    rule_id: str
    rule_name: str
    severity: str  # "error" | "warning" | "info"
    passed: bool
    message: str
    offending_paths: list[str] = field(default_factory=list)
    # True when the rule could not check this repo: never a pass, never a failure.
    skipped: bool = False


@dataclass
class ValidationReport:
    """Aggregate validation outcome."""
    schema_version: str
    adopter_root: str
    results: list[RuleResult] = field(default_factory=list)

    @property
    def errors(self) -> list[RuleResult]:
        return [r for r in self.results if r.severity == "error" and not r.passed and not r.skipped]

    @property
    def warnings(self) -> list[RuleResult]:
        return [r for r in self.results if r.severity == "warning" and not r.passed and not r.skipped]

    @property
    def passed(self) -> list[RuleResult]:
        return [r for r in self.results if r.passed]

    @property
    def skipped(self) -> list[RuleResult]:
        return [r for r in self.results if r.skipped]

    def exit_code(self) -> int:
        if self.errors:
            return 1
        if self.warnings:
            return 2
        return 0


# ==========================================================================
# Rule registry
# ==========================================================================


RULES: dict[str, Callable[[Path], RuleResult]] = {}


def rule(rule_id: str, name: str, severity: str = "error"):
    """Decorator: register a rule check.

    A check returns (passed, message, offending). passed=None means the rule
    could not check this repo: reported as SKIPPED, counted neither passed nor
    failed, and the exit code is unchanged by it.
    """
    def decorator(func: Callable[[Path], tuple[bool | None, str, list[str]]]):
        def wrapper(adopter_root: Path) -> RuleResult:
            try:
                passed, message, offending = func(adopter_root)
            except Exception as e:
                return RuleResult(rule_id, name, severity, False,
                                  f"validator error: {e}", [])
            return RuleResult(rule_id, name, severity, passed is True, message, offending,
                              skipped=passed is None)
        RULES[rule_id] = wrapper
        return wrapper
    return decorator


# ==========================================================================
# Rule implementations
# ==========================================================================


@rule("S1", "Required root files present", severity="error")
def check_required_root_files(root: Path) -> tuple[bool, str, list[str]]:
    """URDS Rule S1 + validation-schema.required_root_files.always"""
    required = ["README.md", "LICENSE", "CLAUDE.md", "DEVELOPER.md",
                "VERSION", ".gitignore"]
    missing = [f for f in required if not (root / f).exists()]
    if missing:
        return False, f"missing required root files: {missing}", missing
    return True, "all required root files present", []


@rule("S2", "docs/ tree present", severity="error")
def check_docs_tree(root: Path) -> tuple[bool, str, list[str]]:
    """URDS Rule S1 + validation-schema.required_directories.always.docs/"""
    docs = root / "docs"
    if not docs.is_dir():
        return False, "docs/ directory missing", ["docs/"]
    # Subdirectories required by URDS when applicable -- TODO: refine per conditional rules
    required_subdirs = ["getting-started", "reference"]
    missing = [d for d in required_subdirs if not (docs / d).is_dir()]
    if missing:
        return False, f"missing docs/ subdirectories: {missing}", [f"docs/{d}" for d in missing]
    return True, "docs/ tree present", []


@rule("S5", "ADR numbering uses 4-digit zero-padded prefix", severity="error")
def check_adr_numbering(root: Path) -> tuple[bool, str, list[str]]:
    """URDS Rule S5 -- ADRs at docs/decisions/ must use 0001-slug.md format."""
    decisions = root / "docs" / "decisions"
    if not decisions.is_dir():
        return True, "no decisions/ dir -- skipped", []
    bad = []
    for adr in decisions.glob("*.md"):
        if adr.name == "0000-adr-template.md" or adr.name == "index.md":
            continue
        # Must match NNNN-<slug>.md with exactly 4 digits
        if not (len(adr.name) >= 6 and adr.name[:4].isdigit() and adr.name[4] == "-"):
            bad.append(str(adr.relative_to(root)))
    if bad:
        return False, f"ADRs not using 4-digit prefix: {bad}", bad
    return True, "all ADRs correctly numbered", []


# URDS Rule CD3 -- remediation guidance emitted with every word-cap failure.
# A breach is a SCOPE signal, not a verbosity signal. Reducing the number while
# deleting load-bearing content satisfies the metric and defeats the rule.
_CD3_HINT = (
    " | CD3 is a SCOPE signal, not a verbosity signal. Trim ONLY genuinely"
    " duplicated or superseded content, and only ONCE per file. If the overflow"
    " is load-bearing, or this file has breached before, SPLIT it: one file per"
    " reader entry point plus an index. Landing just under the cap guarantees the"
    " next edit re-breaches."
)


@rule("CD3-README", "README.md word cap (<=1500, strict)", severity="error")
def check_readme_word_cap(root: Path) -> tuple[bool, str, list[str]]:
    """URDS Rule CD3 -- README <=1500 words, strict error."""
    readme = root / "README.md"
    if not readme.exists():
        return True, "README.md missing (covered by S1)", []
    words = len(readme.read_text(encoding="utf-8").split())
    if words > 1500:
        return False, f"README.md is {words} words (cap: 1500)" + _CD3_HINT, ["README.md"]
    return True, f"README.md word count: {words}", []


@rule("CD3-DEVELOPER", "DEVELOPER.md word cap (<=5000, advisory)", severity="warning")
def check_developer_word_cap(root: Path) -> tuple[bool, str, list[str]]:
    """URDS Rule CD3 -- DEVELOPER.md <=5000 words, advisory warning."""
    dev = root / "DEVELOPER.md"
    if not dev.exists():
        return True, "DEVELOPER.md missing (covered by S1)", []
    words = len(dev.read_text(encoding="utf-8").split())
    if words > 5000:
        return False, f"DEVELOPER.md is {words} words (cap: 5000 advisory)" + _CD3_HINT, ["DEVELOPER.md"]
    return True, f"DEVELOPER.md word count: {words}", []


@rule("CD3-DOCS", "Individual docs/*.md word cap (<=3000, strict)", severity="error")
def check_doc_pages_word_cap(root: Path) -> tuple[bool, str, list[str]]:
    """URDS Rule CD3 -- doc pages <=3000 words, strict error."""
    docs = root / "docs"
    if not docs.is_dir():
        return True, "no docs/ -- skipped", []
    oversized = []
    for md in docs.rglob("*.md"):
        if _skip_path(md, root):
            continue
        words = len(md.read_text(encoding="utf-8").split())
        if words > 3000:
            oversized.append(f"{md.relative_to(root)} ({words} words)")
    if oversized:
        return False, f"doc pages over 3000 words: {oversized}" + _CD3_HINT, oversized
    return True, "all doc pages within word cap", []


@rule("Q5", "Root VERSION matches primary adapter manifest", severity="error")
def check_version_matches_manifest(root: Path) -> tuple[bool | None, str, list[str]]:
    """URDS Rule Q5 -- root VERSION must match primary language-adapter manifest."""
    version_file = root / "VERSION"
    manifest_file = root / ".template-manifest.json"
    if not version_file.exists():
        return True, "no VERSION file -- covered by S1", []
    if not manifest_file.exists():
        return True, "no .template-manifest.json -- brownfield mid-migration?", []

    try:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        comp = manifest["components"]["urds"]
        adapters = comp.get("adapters", [])
    except (KeyError, json.JSONDecodeError) as e:
        return False, f"cannot parse .template-manifest.json: {e}", [str(manifest_file.relative_to(root))]

    if not adapters:
        return True, "no adapters registered -- no manifest-version comparison", []

    primary = adapters[0]
    reader = _Q5_MANIFEST_READERS.get(primary)
    if reader is None:
        # go tags its versions in git; c/cpp/java/csharp/ruby/php keep theirs in
        # build files with no single field to read. Not compared is not passed.
        return None, (f"Q5 not compared: no manifest-version reader for primary adapter "
                      f"'{primary}' (compared: {', '.join(_Q5_MANIFEST_READERS)})"), []
    manifest_name, read_version = reader
    pkg_manifest = root / manifest_name
    if not pkg_manifest.exists():
        return None, f"Q5 not compared: no {manifest_name} for primary adapter '{primary}'", []
    try:
        manifest_version = read_version(pkg_manifest.read_text(encoding="utf-8"))
    except _Q5Unreadable as e:
        return None, f"Q5 not compared: {manifest_name} {e}", []
    except (ValueError, TypeError) as e:  # json.JSONDecodeError / tomllib.TOMLDecodeError are ValueErrors
        return False, f"cannot parse {manifest_name}: {e}", [manifest_name]

    root_version = version_file.read_text(encoding="utf-8").strip()
    if root_version != manifest_version:
        return False, (f"root VERSION is {root_version!r} but {manifest_name} version is "
                       f"{manifest_version!r} (primary adapter '{primary}')"), ["VERSION", manifest_name]
    return True, f"root VERSION {root_version!r} matches {manifest_name}", []


class _Q5Unreadable(Exception):
    """The manifest parsed but carries no single version string to compare."""


def _q5_version_string(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Q5Unreadable(f"has no literal {where} string (dynamic or inherited?)")
    return value.strip()


def _q5_toml(text: str) -> dict:
    try:
        import tomllib  # Python 3.11+
    except ModuleNotFoundError:
        raise _Q5Unreadable("cannot be read: tomllib needs Python 3.11+") from None
    return tomllib.loads(text)


def _q5_pyproject(text: str) -> str:
    return _q5_version_string(_q5_toml(text).get("project", {}).get("version"), "[project].version")


def _q5_package_json(text: str) -> str:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise _Q5Unreadable("is not a JSON object")
    return _q5_version_string(data.get("version"), '"version"')


def _q5_cargo(text: str) -> str:
    return _q5_version_string(_q5_toml(text).get("package", {}).get("version"), "[package].version")


# Primary adapter -> (manifest at the repo root, reader of its version string).
# Same fields scripts/bump_version.sh writes in lockstep with VERSION.
_Q5_MANIFEST_READERS: dict[str, tuple[str, Callable[[str], str]]] = {
    "python": ("pyproject.toml", _q5_pyproject),
    "javascript": ("package.json", _q5_package_json),
    "typescript": ("package.json", _q5_package_json),
    "rust": ("Cargo.toml", _q5_cargo),
}


@rule("AM1", "Directory VERSION files exist where CLAUDE.md exists", severity="error")
def check_directory_version_files(root: Path) -> tuple[bool, str, list[str]]:
    """URDS Rule AM1 -- every directory with CLAUDE.md has a sibling VERSION."""
    missing = []
    for claude in root.rglob("CLAUDE.md"):
        if _skip_path(claude, root):  # dependency trees + the nested upstream clone (#59)
            continue
        version_sibling = claude.parent / "VERSION"
        if not version_sibling.exists():
            missing.append(str(claude.relative_to(root)))
    if missing:
        return False, f"CLAUDE.md without sibling VERSION: {missing}", missing
    return True, "all CLAUDE.md files have sibling VERSION", []


@rule("AM7", ".claude-tooling/ directory present", severity="error")
def check_claude_tooling_dir(root: Path) -> tuple[bool, str, list[str]]:
    """URDS Rule AM7 -- .claude-tooling/ umbrella exists."""
    tooling = root / ".claude-tooling"
    if not tooling.is_dir():
        return False, ".claude-tooling/ directory missing", [".claude-tooling/"]
    return True, ".claude-tooling/ present", []


@rule("AM8", "Upstream sync pointer present", severity="error")
def check_upstream_sync_pointer(root: Path) -> tuple[bool, str, list[str]]:
    """URDS Rule AM8 -- .claude-tooling/upstream-fetch/urds.md present."""
    pointer = root / ".claude-tooling" / "upstream-fetch" / "urds.md"
    if not pointer.exists():
        return False, "sync pointer missing", [str(pointer.relative_to(root))]
    return True, "sync pointer present", []


@rule("AM11", "CLAUDE.md declares deliberate deviations (populated or `(none declared)`)", severity="warning")
def check_deliberate_deviations(root: Path) -> tuple[bool, str, list[str]]:
    """URDS Rule AM11 (fs v2.17.0; runtime P-INTENT, issue #176) -- the planted CLAUDE.md
    carries a `## Deliberate Deviations` section that is either populated (at least one
    table row or bullet that is not the template placeholder) or explicitly reads
    `(none declared)`. Intent an agent cannot find is intent it will read as a defect."""
    path = root / "CLAUDE.md"
    if not path.is_file():
        return False, "CLAUDE.md missing", ["CLAUDE.md"]
    text = path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"^## Deliberate Deviations[ \t]*$", text, re.MULTILINE)
    if not m:
        return False, "no `## Deliberate Deviations` section (add it: populate, or write `(none declared)`)", ["CLAUDE.md"]
    body = text[m.end():]
    nxt = re.search(r"^## ", body, re.MULTILINE)
    body = body[:nxt.start()] if nxt else body
    body = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)
    if re.search(r"\(none declared\)", body):
        return True, "deliberate deviations: none declared (explicit)", []
    rows = [ln for ln in body.splitlines()
            if (ln.strip().startswith("|") or ln.strip().startswith("- "))
            and not re.match(r"^\|\s*-{2,}", ln.strip())
            and "Deviation" not in ln and "[e.g." not in ln and "[private repo" not in ln]
    if rows:
        return True, f"deliberate deviations: {len(rows)} declared", []
    return False, "`## Deliberate Deviations` is present but holds only the template placeholder -- populate it, or write `(none declared)`", ["CLAUDE.md"]


@rule("TM", ".template-manifest.json present and valid", severity="error")
def check_template_manifest(root: Path) -> tuple[bool, str, list[str]]:
    """Validation schema -- .template-manifest.json required + schema check."""
    manifest = root / ".template-manifest.json"
    if not manifest.exists():
        return False, ".template-manifest.json missing", [".template-manifest.json"]
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return False, f"manifest is not valid JSON: {e}", [".template-manifest.json"]
    if "schema_version" not in data or "components" not in data:
        return False, "manifest missing top-level keys (schema_version, components)", [".template-manifest.json"]
    if "urds" not in data.get("components", {}):
        return False, "manifest does not register urds component", [".template-manifest.json"]
    return True, ".template-manifest.json valid", []


@rule("L5", ".editorconfig present and has root=true", severity="warning")
def check_editorconfig(root: Path) -> tuple[bool, str, list[str]]:
    """URDS Rule L5 -- .editorconfig with universal header."""
    ec = root / ".editorconfig"
    if not ec.exists():
        return False, ".editorconfig missing", [".editorconfig"]
    content = ec.read_text(encoding="utf-8")
    if "root = true" not in content:
        return False, ".editorconfig missing 'root = true' directive", [".editorconfig"]
    return True, ".editorconfig present with root=true", []


# ==========================================================================
# Backport-related rules (Q6 manifest schema; URDS v1.1 backport flow)
# ==========================================================================


_VALID_OUTPUT_MODES = {"auto", "direct-commit", "pr-mode"}
_VALID_HISTORY_STATUSES = {
    "proposed", "approved", "applied", "pr_open",
    "rejected", "failed", "cancelled",
}

# Mirrors _meta/registration-spec/SSOT/manifest.schema.json $defs/backport,
# which is the OWNING authority for manifest shape -- a real JSON Schema with
# additionalProperties:false. NOT components/urds/resources/SSOT/urds.md, which
# carries an illustrative copy; writing this list against that copy is what
# shipped the v2.1.0 regression.
#
# Equality with the schema is enforced by
# _meta/registration-spec/resources/scripts/validate_schema_sync.py, which runs in
# CI. Editing this set without the same edit to the schema fails the build --
# which is the point. Do not "fix" a sync failure by widening here; widen the
# schema, or the validator goes back to certifying manifests the schema rejects.
_BACKPORT_KNOWN_KEYS = {
    "enabled", "hooks", "preferred_output_mode", "upstream_clone_path",
    "always_review_diff", "always_check_pending_prs", "deny_patterns",
    "last_backport_attempt", "last_backport_completed", "history",
}


@rule("TM-BP1", "Backport sub-object schema valid (if present)", severity="warning")
def check_backport_schema(root: Path) -> tuple[bool, str, list[str]]:
    """If manifest's urds component has a backport sub-object,
    validate its shape against schema 1.1 $defs.backport. Per registration-spec
    v1.1 (BL-002 fix): 'enabled' is the only required key; all others optional.

    The key set is _BACKPORT_KNOWN_KEYS, mirroring the registration-spec JSON
    Schema and held equal to it by validate_schema_sync.py in CI (see its comment).

    An unrecognised key is therefore a typo, or a manifest written by a newer spec
    than this validator ships for. Warning-level, never error-level: this rule
    reports shape drift, which on an evolving manifest is advisory, not a
    compliance failure.
    """
    manifest = root / ".template-manifest.json"
    if not manifest.exists():
        return True, "no manifest -- covered by TM rule", []
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return True, "manifest invalid JSON -- covered by TM rule", []

    component = (data.get("components") or {}).get("urds") or {}
    backport = component.get("backport")
    if backport is None:
        return True, "no backport section -- optional", []

    if "enabled" not in backport:
        return False, "backport sub-object missing required key: 'enabled'", [".template-manifest.json"]

    extra = set(backport) - _BACKPORT_KNOWN_KEYS
    if extra:
        # Warning-level, not silent-pass: format_text renders a rule's message only
        # when the rule FAILS, so returning True here would hide the finding entirely
        # from the default report.
        return False, (
            f"backport has unrecognised keys {sorted(extra)} -- a typo, or a manifest "
            f"written by a newer spec than this validator ships for"
        ), [".template-manifest.json"]
    return True, "backport sub-object schema valid", []


@rule("TM-BP2", "preferred_output_mode is enum value", severity="error")
def check_output_mode_enum(root: Path) -> tuple[bool, str, list[str]]:
    """Validate manifest backport.preferred_output_mode is one of:
    auto | direct-commit | pr-mode."""
    manifest = root / ".template-manifest.json"
    if not manifest.exists():
        return True, "no manifest", []
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return True, "manifest invalid", []

    component = (data.get("components") or {}).get("urds") or {}
    backport = component.get("backport") or {}
    mode = backport.get("preferred_output_mode")
    if mode is None:
        return True, "no preferred_output_mode set -- defaults to auto", []
    if mode not in _VALID_OUTPUT_MODES:
        return False, (
            f"preferred_output_mode={mode!r} is not in valid set: "
            f"{sorted(_VALID_OUTPUT_MODES)}"
        ), [".template-manifest.json"]
    return True, f"preferred_output_mode={mode!r} valid", []


@rule("TM-BP3", "Backport history status enums valid", severity="error")
def check_history_status_enum(root: Path) -> tuple[bool, str, list[str]]:
    """Validate every backport.history[].status is from the 7-state enum:
    proposed | approved | applied | pr_open | rejected | failed | cancelled.
    """
    manifest = root / ".template-manifest.json"
    if not manifest.exists():
        return True, "no manifest", []
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return True, "manifest invalid", []

    component = (data.get("components") or {}).get("urds") or {}
    backport = component.get("backport") or {}
    history = backport.get("history") or []

    bad = []
    for entry in history:
        status = entry.get("status")
        if status is not None and status not in _VALID_HISTORY_STATUSES:
            entry_id = entry.get("id", "(no-id)")
            bad.append(f"id={entry_id} status={status!r}")
    if bad:
        return False, (
            f"backport.history entries have invalid status: {bad}; "
            f"valid set: {sorted(_VALID_HISTORY_STATUSES)}"
        ), [".template-manifest.json"]
    return True, f"all {len(history)} history entries have valid status", []


@rule("AF1", "adopted_files entries have valid canonical_source", severity="warning")
def check_adopted_files_canonical(root: Path) -> tuple[bool, str, list[str]]:
    """Validate every adopted_files entry has a canonical_source field.
    Path resolution to actual existing file is left to the backport flow's
    runtime check (depends on whether claude-runtime/claude-mcp are deployed
    locally). Here we only validate schema presence.
    """
    manifest = root / ".template-manifest.json"
    if not manifest.exists():
        return True, "no manifest", []
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return True, "manifest invalid", []

    component = (data.get("components") or {}).get("urds") or {}
    adopted = component.get("adopted_files") or {}
    if not adopted:
        return True, "no adopted_files registered (empty or first-time)", []

    bad = []
    for path, entry in adopted.items():
        if not isinstance(entry, dict):
            bad.append(f"{path}: entry is not an object")
            continue
        if "canonical_source" not in entry:
            bad.append(f"{path}: missing canonical_source")
        elif not entry["canonical_source"]:
            bad.append(f"{path}: canonical_source is empty string")
    if bad:
        return False, (
            f"adopted_files entries with schema issues: {bad}"
        ), [".template-manifest.json"]
    return True, f"all {len(adopted)} adopted_files entries have canonical_source", []


# ==========================================================================
# Runner
# ==========================================================================


def run_all(adopter_root: Path, only_rule: str | None = None) -> ValidationReport:
    report = ValidationReport(schema_version=SCHEMA_VERSION,
                              adopter_root=str(adopter_root.resolve()))
    for rule_id, check in RULES.items():
        if only_rule and rule_id != only_rule:
            continue
        report.results.append(check(adopter_root))
    return report


def format_text(report: ValidationReport) -> str:
    lines = [f"URDS v{report.schema_version} compliance report -- {report.adopter_root}", ""]
    for r in report.results:
        if r.skipped:
            icon = "SKIP"
        else:
            icon = "OK " if r.passed else ("WARN" if r.severity == "warning" else "FAIL")
        lines.append(f"[{icon}] {r.rule_id} ({r.severity}): {r.rule_name}")
        if not r.passed:
            lines.append(f"       {r.message}")
            for p in r.offending_paths:
                lines.append(f"       - {p}")
    lines.append("")
    lines.append(f"Summary: passed={len(report.passed)}, warnings={len(report.warnings)}, "
                 f"errors={len(report.errors)}, skipped={len(report.skipped)}")
    return "\n".join(lines)


def format_json(report: ValidationReport) -> str:
    return json.dumps({
        "schema_version": report.schema_version,
        "adopter_root": report.adopter_root,
        "results": [asdict(r) for r in report.results],
        "summary": {
            "passed": len(report.passed),
            "warnings": len(report.warnings),
            "errors": len(report.errors),
            "skipped": len(report.skipped),
            "exit_code": report.exit_code(),
        },
    }, indent=2)


def _harden_stdio() -> None:
    """Stop a console codepage from turning a report into a traceback.

    Windows consoles default to a legacy codepage (cp1252 here), whose codec
    raises UnicodeEncodeError on any character it cannot map. This module's own
    output is ASCII by policy, but rule messages interpolate repo-derived data
    -- paths, adapter names, manifest values -- which can carry anything.

    Native encoding is deliberately preserved rather than forced to UTF-8:
    forcing it would emit UTF-8 bytes into a cp1252 console and render mojibake.
    Escaping the few unmappable characters keeps everything else exact, and a
    validator must never fail for a reason unrelated to compliance.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, OSError):
            pass  # redirected or replaced stream; nothing to harden


def main() -> int:
    _harden_stdio()

    ap = argparse.ArgumentParser(description="URDS v1.1 compliance validator")
    ap.add_argument("--root", default=".", help="adopter repo root (default: cwd)")
    ap.add_argument("--json", action="store_true", help="emit JSON report")
    ap.add_argument("--rule", help="run only this rule ID (e.g. S1, AM8, CD3-README)")
    ap.add_argument("--fix-safe", action="store_true",
                    help="apply safe auto-fixes (not implemented in v1.0 stub)")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"error: {root} is not a directory", file=sys.stderr)
        return 3

    # An unregistered id would run zero rules and report a clean pass over nothing.
    # Exact match only: 's1' is refused, and the listing names 'S1'.
    if args.rule is not None and args.rule not in RULES:
        print(f"error: unknown --rule {args.rule!r}; registered rule IDs: {', '.join(RULES)}",
              file=sys.stderr)
        return 3

    if args.fix_safe:
        print("warning: --fix-safe not implemented in v1.0 stub; proceeding read-only",
              file=sys.stderr)

    report = run_all(root, only_rule=args.rule)

    if args.json:
        print(format_json(report))
    else:
        print(format_text(report))

    return report.exit_code()


if __name__ == "__main__":
    sys.exit(main())
