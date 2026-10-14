<!-- [TEMPLATE:FILE id=01KR6NJHBPK689WYRBA3657Y80] -->
# claude-jsonl-mcp - Agent Contract

## Purpose

Agent contract for the claude-jsonl-mcp repo. Working agents read this to understand project conventions, automation entry points, and maintenance policies.

**Notation**: SNS (symbolic notation) + MED (mechanical execution discipline) + audience taxonomy per upstream `meta:notation-spec`. Full rules: `https://github.com/RoscoeTheDog/claude-code-tooling/blob/main/_meta/notation-spec/SSOT/spec.md` (sigils, content rules, MED, Flow Manifest) + `https://github.com/RoscoeTheDog/claude-code-tooling/blob/main/_meta/notation-spec/SSOT/audience-taxonomy.md` (AGENT/HUMAN/DUAL classification). Validator: `https://github.com/RoscoeTheDog/claude-code-tooling/blob/main/_meta/notation-spec/resources/scripts/validate_notation.py`.

**URDS**: URDS applied via `urds` v2.28.0 on 2026-10-14. URDS schema v1.1. See `.template-manifest.json`.

---

## Repo Structure

```
claude-jsonl-mcp/
├── README.md                    # End-user front door (≤1500 words)
├── DEVELOPER.md                 # Developer re-entry brief (ADR-index)
├── CLAUDE.md                    # This file (agent contract)
├── BACKLOG.md                   # Pending work register (YAML entries)
├── BACKLOG_ARCHIVE.md           # Completed / dropped BACKLOG entries
├── CHANGELOG.md                 # Keep a Changelog v1.1.0
├── SECURITY.md                  # Vulnerability reporting
├── CONTRIBUTING.md              # Contribution flow + conventional commits
├── LICENSE                      # MIT
├── VERSION                      # Root SemVer
├── .gitignore
├── .editorconfig
├── .template-manifest.json      # URDS / urds adoption state
├── pyproject.toml               # hatchling; version is dynamic (src/claude_jsonl_mcp/__version__.py)
├── uv.lock
├── .claude-tooling/
│   ├── upstream-fetch/
│   │   └── urds.md              # Sync pointer to upstream
│   ├── upstream-backport/
│   │   └── urds.md              # Backport pointer to upstream
│   └── handoff/INDEX.md         # Session handoffs
├── docs/                        # End-user + developer documentation
│   ├── index.md
│   ├── getting-started/
│   ├── configuration/
│   ├── architecture/
│   ├── guides/
│   ├── development/
│   ├── reference/
│   ├── adr/                     # Existing ADRs (adr-001 .. adr-013), pre-URDS naming
│   └── decisions/               # MADR template (0000-adr-template.md)
├── scripts/
│   ├── bump_version.sh          # Bump VERSION + primary manifest lockstep
│   ├── generate_changelog.sh    # Auto-CHANGELOG at git tag
│   ├── validate_urds.py         # URDS compliance check
│   └── installer/, uninstaller.py, build_installer.py, ...     # daemon-service installer family
├── src/claude_jsonl_mcp/        # FastMCP server, session reader, daemon, CLI
└── tests/                       # pytest suite
```

---

## Language Adapter(s) in Use

**Applied**: python
**Primary**: python
**Framework** (agent context only; no URDS scaffolding): FastMCP (`fastmcp>=2.14.4,<3` over `mcp>=1.26.0,<2`)

Adapter-specific conventions (manifest, testing, linting) — see `docs/development/setup.md` + `docs/development/testing.md`.

---

## Active Policies

### Inherits (via URDS v1.1)

AM1 (directory VERSION files) | AM2 (P10 explicit-staged commits) | AM3 (bidirectional refs) | AM4 (INDEX.md per resource dir) | AM5 (CLAUDE.md Content Policy: rules not receipts) | AM6 (SNS+MED for agent files) | AM7 (`.claude-tooling/` umbrella) | AM8 (upstream sync via `.claude-tooling/upstream-fetch/`) | AM9 (`[PLACEHOLDER]` substitution) | AM10 (two-track version awareness)

Full rules: `https://github.com/RoscoeTheDog/claude-code-tooling/blob/main/components/urds/resources/SSOT/urds.md`

### Project-specific overrides

- ADRs: the record lives in `docs/adr/adr-NNN-slug.md`, indexed by `docs/adr/README.md` → read and add there; `docs/decisions/` holds only the URDS MADR template
- Branching: work on `dev`; `main` = stable checkpoints only
- Version: `pyproject.toml` declares `dynamic = ["version"]` → the version string lives in `src/claude_jsonl_mcp/__version__.py`; keep it equal to root `VERSION`

---

## Package Dispatcher (monorepo only)

<!-- Populated ONLY if this repo is a monorepo with package-specific PACKAGE.md sidecars. -->

<!-- Example:
Sub-package conventions live in `PACKAGE.md` at the package root. When working inside a package, `Read()` the sidecar:

| Package | Sidecar | Adapter |
|---------|---------|---------|
| `packages/core/` | `packages/core/PACKAGE.md` | [LANG] |
| `packages/cli/` | `packages/cli/PACKAGE.md` | [LANG] |
-->

---

## Agent Workflows

### URDS maintenance

**Trigger**: new file added / file removed / directory structure changed

**Flow**:
- Update affected files in same commit (P10)
- Bump directory `VERSION` per URDS Rule V1 if scaffolding policy changed
- Run `python scripts/validate_urds.py --json` -> expect EXIT 0
- Conventional commit: `feat(urds): ...` | `fix(urds): ...` | `docs(urds): ...`

### Upstream fetch (pull updates from canonical)

**Trigger**: user says "fetch from upstream" | "sync with upstream" | "update from template" | "pull scaffold changes"

**Flow**:
- `Read(".claude-tooling/upstream-fetch/urds.md")` -> pointer
- Pointer instructs `WebFetch` of `PULL_URDS_PROTOCOL.md`
- Execute fetched procedure verbatim

### Upstream backport (push my improvements to canonical)

**Trigger** (primary, auto-execute):
- "backport upstream" | "backport [these] changes"
- "contribute upstream" | "contribute to upstream"
- "propagate upstream"

**Trigger** (secondary, disambiguate via AskUserQuestion first):
- "push to upstream" -> may mean `git push`; ask
- "send upstream" | "share upstream" | "open PR upstream"

**Trigger** (mode-specific -- both reach the same flow):
- "create a PR upstream for [change]" -> the ordinary flow; pr-mode is the only mode
- "commit [change] directly upstream" -> `direct-commit` was retired (urds filesystem track v2.13.0); say so, then run the ordinary flow, which opens a PR

**Flow**:
- ? `.claude-tooling/upstream-backport/urds.md` exists -> proceed
- ? else -> backport not enabled at adoption; ask user to opt in (`Read($URDS/resources/helpers/init-greenfield.md)` STEP 6.2-6.5 to retro-add) OR HALT
- `Read(".claude-tooling/upstream-backport/urds.md")` -> pointer
- Pointer instructs `WebFetch` of `PUSH_URDS_PROTOCOL.md`
- Execute fetched procedure verbatim
- Procedure handles: preconditions, output mode resolution (`pr-mode-direct` vs `pr-mode-fork`, from your permission on upstream), pending-PR coordination, privacy gate via content_scanner CLI, diff classification, user review, apply, commit message with provenance trailer, manifest history update, auto-archive of auto-generated BACKLOG entries

**Pre-flight discipline**:
- Clean working tree (backport diffs against last commit)
- gh CLI installed + authenticated to upstream (both are HALTs -- every mode opens a PR, so there is no gh-less path)
- BACKLOG check: address auto_generated entries from post-commit hook before invoking — they pre-classify candidates

### Add an ADR

**Trigger**: user says "write an ADR for X" | agent surfaces a non-trivial decision during planning

**Flow** (this repo keeps its ADRs in `docs/adr/`; see Project-specific overrides):
- `Read("docs/adr/README.md")` -> format + last number; `Read("docs/decisions/0000-adr-template.md")` for MADR section guidance
- Determine next number: `Bash("ls docs/adr/ | sed -n 's/^adr-\\([0-9]*\\)-.*/\\1/p' | sort -n | tail -1")` + 1 -> `NEXT_N` (3 digits)
- `Write("docs/adr/adr-{NEXT_N}-<slug>.md", <filled template>)` + add its row to the `docs/adr/README.md` summary table
- Reference the ADR from `DEVELOPER.md` "Recent changes of note" or "Active design decisions"

### Add a BACKLOG entry

**Trigger**: deferred work surfaces | blocker identified | design question needs later resolution

**Flow**:
- `Read("BACKLOG.md")` -> find last `id: BL-NNN` -> `NEXT_ID = BL-{NNN+1}`
- Append new entry with YAML frontmatter per URDS Rule BL1-BL3
- Status starts at `pending` | `blocked` | `deferred` (never jumps to in-progress at creation)

---

## Automation Entry Points

| Script / target | Purpose | Trigger |
|-----------------|---------|---------|
| `scripts/bump_version.sh <level>` | Bump `VERSION` + primary manifest lockstep | Before release |
| `scripts/generate_changelog.sh <version>` | Populate CHANGELOG from conventional commits | Before `git tag` |
| `scripts/validate_urds.py` | Machine-check URDS compliance | Pre-commit, pre-sync, after init |
| `python ~/.claude/resources/claude-runtime/scripts/run_pytest.py --timeout=30 tests/` | Run tests | Per [docs/development/testing.md](docs/development/testing.md) |
| `.venv/Scripts/python -m ruff check src/claude_jsonl_mcp/ --select F` | Lint | Per [docs/development/setup.md](docs/development/setup.md) |
| `python scripts/build_installer.py` | Build portable Windows installer | Per [docs/development/building.md](docs/development/building.md) |

---

## File Ownership (upstream vs yours)

Files carrying `[TEMPLATE:FILE ... owner=X]` in their first line are **upstream-owned**.
`.template-manifest.json` `adopted_files` is the authoritative list.

| Class | Files | On sync |
|---|---|---|
| **Content — yours** | `CLAUDE.md`, `README.md`, `DEVELOPER.md`, `BACKLOG.md`, `docs/*` | Sync PROMPTS before touching |
| **Tooling — upstream's** | `scripts/validate_urds.py`, `scripts/*.sh` | Sync OVERWRITES; fix upstream and backport |

Filling in a content file is expected — that is what the template is for. Editing a
tooling file is not: the change is lost at the next sync, and the bug you fixed stays
broken for every other adopter.

- ❌ patch `scripts/validate_urds.py` locally | ✅ backport the fix upstream, then sync
- ❌ assume an unedited-looking file is upstream's | ✅ check the `[TEMPLATE:FILE]` marker

**You do not need to record your edits.** Sync detects divergence against the content each
file was planted from, so content you have changed is flagged for review, not overwritten,
whether or not it appears in `customized_files`.

---

## Sync Protocol Pointer

Upstream sync: see `.claude-tooling/upstream-fetch/` — one pointer per adopted upstream component. Currently adopted: `urds`, `daemon-service`.

---

## Deliberate Deviations

<!-- AM11 (urds fs v2.17.0; runtime P-INTENT): every deviation from a default that an agent could "fix" -- a disabled service, absent CI, a suppression flag, a pinned-back version, an unmerged branch kept on purpose -- with the reason and who decided. An agent that finds no row here MUST ask before recommending a revert. Populate, or write exactly `(none declared)`. -->

| Deviation | Why (decided by, when) | Do not |
|---|---|---|
| `pyproject.toml` has no static `version =`; hatch reads `src/claude_jsonl_mcp/__version__.py` (so URDS Q5 reports "not compared") | the static field drifted to 0.3.0 while the package was 0.4.0 and produced mislabeled dists -- owner, v0.4.1 (commit 5a58ed2, comment in `pyproject.toml`) | re-add a static `version =`; let a version bumper write one |
| Domain config keeps two top-level keys, `server` and `otel` (template: one app key); `otel` lives on `app_settings.AppSettings` | existing config.json files keep their shape -- owner ruling, 2026-10-14 (daemon-service 8.0.0 adoption) | nest them under one key without a config.json migration |
| Top-level `quick-install` and `uninstall` CLI commands kept (template exposes service verbs only under `bootstrap`) | pre-8.0.0 CLI surface for existing users -- adoption default, 2026-10-14; not owner-ruled, revisit freely | treat as template-mandated |

---

## Intent

<!-- runtime RK-990 (discovery pass): the FIRST line is `settled: <PRD path>` when the product vision is decided up front (its hard rules become ruled `binds:` checks; new rulings are appended to that PRD's page), or `exploratory` when the project is shaped as it goes (the PRD is compiled from rulings by `living_prd.py` into `.claude-tooling/prd/living.md`). Absent = exploratory. -->

exploratory

---

## Anti-Patterns (inherits URDS + adds project-specific)

- ❌ `git add .` | ✅ P10 explicit-staged commits
- ❌ Skip URDS validator | ✅ Run `validate_urds.py` before commits touching scaffolding
- ❌ Rename files without updating DEVELOPER.md / docs/ cross-refs | ✅ AM3 bidirectional refs enforced
- ❌ Write prose in this file | ✅ SNS + MED only (AM6); prose goes in DEVELOPER.md or README.md
- ❌ Cache local copies of upstream sync procedure | ✅ WebFetch on every invocation (AM8)
- ❌ Edit an `owner=`-marked tooling file locally | ✅ backport upstream (see File Ownership)

<!-- Adopter: add project-specific anti-patterns below -->

- ❌ bare `pytest` (Windows teardown hang) | ✅ `run_pytest.py --timeout=30 tests/` wrapper
- ❌ widen the `mcp` / `fastmcp` ceilings in `pyproject.toml` | ✅ keep `mcp<2`, `fastmcp<3` (mcp 2.x renamed `McpError`; see the comment there)

---

## Related Documents

- [README.md](README.md) — end-user front door
- [DEVELOPER.md](DEVELOPER.md) — developer re-entry brief + ADR index
- [BACKLOG.md](BACKLOG.md) — pending work
- [docs/index.md](docs/index.md) — full documentation
- [docs/adr/](docs/adr/) — existing ADRs (adr-001 .. adr-013)
- [docs/decisions/](docs/decisions/) — MADR template for new ADRs
- [.template-manifest.json](.template-manifest.json) — URDS adoption state

---

**Status**: Active | **Schema**: URDS v1.1 | **URDS version**: see `.template-manifest.json`
