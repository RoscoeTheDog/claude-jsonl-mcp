<!-- [ADOPTER:OWN id=01M4WDZZW5Q8MVP44PFF7VX92D anchored_to=01KR6NJHDKXAA2G3WTGG9HRGDX] -->
# claude-jsonl-mcp - Backlog

Active pending-work register. Tracks work that is pending, blocked, or
deferred so it is not lost between version releases. Items seeded from the
2026-08-31 v0.4.x design review + incident (sessions cf5b34a4 / the v0.4.0
reinstall crash-loop); review this file before cutting the next release.

**Archival**: items with `status: completed` or `status: dropped` move to
[BACKLOG_ARCHIVE.md](BACKLOG_ARCHIVE.md) after 30 days (URDS Rule BL1).

**Schema**: YAML frontmatter per entry, separated by `---`. Fields:
- `id` (required, unique, monotonic, never reused, format: `BL-NNN` zero-padded to 3 digits)
- `title` (required, short)
- `status` (required): `pending | in-progress | blocked | deferred | completed | dropped`
- `priority` (required): `critical | high | medium | low`
- `created` (required, `YYYY-MM-DD`)
- `updated` (required, `YYYY-MM-DD`)
- `blocked_by` (optional): `infrastructure | external-dependency | decision-pending | none` — or free-form string
- `unblock_when` (optional, free-form): what needs to be true to unblock
- `related` (optional, list): `[BL-004, PR-123, docs/adr/adr-013-text-tier-response-budget.md]`
- `owner` (optional): `@handle` or `unassigned`

Body structure per entry: `## Context` / `## Current state` / `## Proposed approach` / `## Notes` (include the sections that apply).

---

---
id: BL-001
title: Migrate scripts to the daemon-service installer package split (PULL template v2.12.0)
status: completed
priority: medium
created: 2026-08-31
updated: 2026-10-14
blocked_by: none
related: [scripts/installer.py, scripts/build_installer.py, scripts/setup.bat, scripts/setup.sh]
owner: unassigned
---

## Context

This repo carries the PRE-SPLIT flat `scripts/installer.py` (locally patched
to installer v1.1.0: menu loop + version banners + SystemExit/EOF fixes).
Upstream daemon-service moved to a package split at v1.46.0
(`scripts/installer/` with `__init__.py`, `_core.py`, `_steps.py`,
`_service_tools.py`, `_log_viewer.py`, `domain.py`) and shipped the version-
banner pattern upstream as template v2.12.0 (which was itself backported
FROM this repo's v1.1.0 work). `scripts/build_installer.py` here is the
pre-split variant with dead `install.bat`/`uninstall.bat` references —
stale, not superfluous; do NOT delete it (it is an adopted template
snippet; the portable-zip distribution path is intentional upstream and
was repaired there in v2.12.0).

## Proposed approach

Run the daemon-service brownfield migration (`helpers/migrate-brownfield.md`
in the upstream template) or at minimum re-copy the `scripts/` snippet
family from template >= v2.12.0: `installer/` package (keep local behavior
in `domain.py`), `setup.bat`, `setup.sh`, `build_installer.py`,
`uninstaller.py`. Verify the local v1.1.0 behaviors survive (menu loop,
dual version banner, `--version`, EOF-safe pauses — all present upstream
at v2.12.0). This also retires the flat-installer anti-pattern rows the
upstream CLAUDE.md now carries.

## Outcome

Done by the daemon-service 8.0.0 adoption (2026-10-14): the `scripts/installer/`
package is planted from canon (local v1.1.0 behaviours -- menu loop, dual version
banner, `--version`, EOF-safe pauses -- are all present there), the flat
`scripts/installer.py` is removed, and `setup.bat` / `setup.sh` invoke `-m installer`.

---

---
id: BL-002
title: session_monitor.py re-parses the whole file every poll cycle
status: pending
priority: low
created: 2026-08-31
updated: 2026-08-31
blocked_by: none
related: [src/claude_jsonl_mcp/session_monitor.py, BL-001]
owner: unassigned
---

## Context

`SessionMonitor._count_messages()` calls `parse_jsonl_file()` (full-file
parse) on every poll iteration, and `_get_last_tool()` parses again on
completion. Same defect class as the `validate_dispatch` 4-parses-per-poll
issue fixed in v0.4.0 (single-pass), and the same growth profile: cost per
poll scales with session size on a file being polled BECAUSE it is growing.

## Proposed approach

Size-based delta detection (stat() per poll, parse only past the last-seen
offset via `pagination.read_page(cursor=...)`) — the v0.4.0 `since_cursor`
path in `wait_for_activity_tool` already does exactly this; fold the legacy
message-count path onto the same mechanism.

---

---
id: BL-003
title: Clean up 12 pre-existing ruff F-rule violations
status: pending
priority: low
created: 2026-08-31
updated: 2026-08-31
blocked_by: none
related: [src/claude_jsonl_mcp/cli/hooks.py, src/claude_jsonl_mcp/daemon/__init__.py, src/claude_jsonl_mcp/daemon/dispatcher.py, src/claude_jsonl_mcp/otel_receiver.py]
owner: unassigned
---

## Context

`ruff check src/claude_jsonl_mcp/ --select F` reports 12 legacy hits
(F401 unused imports incl. `SessionState` in server.py and the
availability-probe imports in `daemon/__init__.py` / `otel_receiver.py`;
F541 placeholder-less f-strings; F841 unused locals). Left untouched during
the v0.4.x work per scope discipline. Note: the availability-probe F401s
(`grpc`, the win32 service imports) are load-bearing try/except feature
detection — convert to `importlib.util.find_spec` or `# noqa: F401` with a
comment rather than deleting.

## Proposed approach

One small PR: `ruff check --select F --fix` for the safe ones, manual
treatment for the probe imports, then keep the tree F-clean (a
pre-commit-lint gate exists in the daemon-service template's script
family — adopting it rides along with BL-001).

---

---
id: BL-004
title: v1.0 breaking-window wishlist — unify verbosity vocabulary, rename wait_for_activity_tool
status: deferred
priority: low
created: 2026-08-31
updated: 2026-08-31
blocked_by: decision-pending
unblock_when: a deliberate breaking-release window (v1.0) is opened
related: [docs/adr/adr-010-tiered-response-verbosity.md, docs/adr/adr-013-text-tier-response-budget.md]
owner: unassigned
---

## Context

Two cosmetic-but-breaking items consciously declined during v0.4.x:

1. Two verbosity vocabularies coexist: `detail: status|standard|full`
   (ADR-010; get_session_status / validate_dispatch / get_session_summary
   via `include`) vs `format: summary|text|full|compact` (query/search).
   One mental model would halve agent guessing, but unification renames a
   shipped parameter. Mitigation already in place: each read tool's
   docstring first line names its ladder.
2. `wait_for_activity_tool` carries a `_tool` suffix wart; renaming a live
   MCP tool breaks callers for zero functional gain.

## Proposed approach

Bundle both into the next deliberate breaking release, with old names
accepted-and-deprecated for one release if feasible. Do NOT do either as a
standalone change.
