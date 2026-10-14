<!-- [TEMPLATE:FILE id=01KR6NJHC0CYR4EVGYYTZ63B5K] -->
# claude-jsonl-mcp - Developer Re-entry Brief

A returning-developer brief. Captures the mental model, architecture at a glance, and active design decisions — context that is not in the code but is needed to reason about it. Read this before digging into source after time away.

**Audience**: developers (human readers) returning after days, weeks, or months away. Also useful for onboarding a new maintainer.

**Word cap** (URDS advisory): ≤5000 words. Validator warns if exceeded; use judgment. If sections bloat, consider migrating content to `docs/architecture/` or splitting into multiple ADRs under `docs/adr/`.

---

## 1. Overview

claude-jsonl-mcp is an MCP server that lets agents query Claude Code's session JSONL transcripts (`~/.claude/projects/<encoded-cwd>/<session-id>.jsonl`) and detect whether a session is live. It runs on Windows as a pywin32 service (`claude-jsonl-mcp-daemon`) serving SSE on port 8422, and is consumed by Claude Code sessions that need to inspect their own or other sessions' history — dispatch validation, waiting on a background agent, session archaeology.

## 2. Mental Model

<!-- The abstractions, their relationships, their invariants. -->

### Core abstractions

- **Session file**: one JSONL per session; each line is a record whose content lives at `data["message"]["content"]` (not `data["content"]`).
- **Liveness status**: `active | thinking | tool_running | streaming | retrying | idle | unknown`, resolved by three layers — JSONL heuristics (`activity_tracker.py`), heartbeat hook sidecar (`heartbeat.py`), OTel enrichment (`otel_receiver.py`). See [README.md](README.md#session-status-values).
- **Response tiers + budget**: tools take a `detail` level (ADR-010) and a `format="text"` tier with a per-page byte budget and `stop_reason` (ADR-013), so a caller cannot pull a whole JSONL by accident.
- <TODO: further abstractions>

### Invariants

- <TODO: what must always be true>

## 3. Architecture at a Glance

<!-- Full detail lives in docs/architecture/; this is the overview. -->

### MCP server

**Responsibility**: FastMCP tool surface over session files.
**Source**: `src/claude_jsonl_mcp/tools.py` (registered on the daemon-service snippet `mcp/server.py`), `session_reader.py`, `pagination.py`
**Public interface**: tools `list_sessions`, `query_session`, `search_session`, `get_session_summary`, `get_user_prompts`, `get_session_status`, `get_last_tool_call`, `validate_dispatch`, `wait_for_activity_tool`

### Daemon / Windows service

**Responsibility**: single service, per-user workers, WTS session detection, perpetual backoff, dynamic port fallback (ADR-001, -005, -006, -007, -008).
**Source**: `src/claude_jsonl_mcp/lifecycle/` (daemon-service snippets)
**Public interface**: the `claude-jsonl-mcp-daemon` service; config at `~/.claude-jsonl-mcp/config.json`

### CLI + installer

**Responsibility**: `claude-jsonl-mcp` CLI (hooks, config, daemon, setup) and the stdlib-only installer family.
**Source**: `src/claude_jsonl_mcp/infrastructure/cli/` (snippet app + domain command modules), `scripts/installer/`, `scripts/uninstaller.py`, `scripts/build_installer.py`
**Public interface**: `claude-jsonl-mcp hooks install|uninstall|status`, installer menu

## 4. Key Entry Points

- `src/claude_jsonl_mcp/tools.py` — every MCP tool; start here
- `src/claude_jsonl_mcp/session_reader.py` — JSONL parsing helpers (`get_message_content`, `decode_project_path`)
- `src/claude_jsonl_mcp/app_settings.py` — domain config (`server`, `otel`) layered on the settings snippet
- `src/claude_jsonl_mcp/infrastructure/cli/__init__.py` — CLI entry (`claude_jsonl_mcp.infrastructure.cli:app`)

## 5. Active Design Decisions

<!-- Open trade-offs; things still being decided. Link to BACKLOG entries for deferred work. -->

### Installer package split

**Status**: deferred
**Related**: [BL-001](BACKLOG.md)

### v1.0 breaking-window wishlist

**Status**: deferred
**Related**: [BL-004](BACKLOG.md)

## 6. Recent Changes of Note

- **2026-08-31** — v0.4.1: `mcp<2` + `fastmcp<3` ceilings; single version source in `__version__.py`.
- **2026-08-31** — v0.4.0: text tier + anti-full-log guardrails. See [ADR-013](docs/adr/adr-013-text-tier-response-budget.md).
- **2026-04-18** — v0.3.0: pagination polish. See [docs/pagination.md](docs/pagination.md).
- **2026-04-17** — v0.2.0: cursor pagination envelope across all session-read tools.

## 7. Known Sharp Edges

### `decode_project_path` is lossy

Claude Code encodes the project directory by replacing separators with `-`, so a hyphen in a real directory name (`claude-jsonl-mcp`) decodes as a separator. `list_sessions` returns `encoded_dir` alongside the decoded path; trust that.

### The deployed service does not run the repo source

The `claude-jsonl-mcp-daemon` service runs a non-editable install in `%LOCALAPPDATA%\claude-jsonl-mcp\venv`, so editing the checkout changes nothing that is running. Other Claude Code sessions depend on that service, so while developing:

- Develop and test in the repo's own environment (`uv sync --extra dev` creates `.venv`). Never install into the service venv, run the installer, or restart the service.
- Never point an editable install at the working checkout, and never use a git worktree as a service source.
- To exercise the tools end to end, use FastMCP's in-memory client against the module's `mcp` object. A second server instance writes the same logs and port-status files the service uses.

Deploy only after a change has passed the local gate (`.github/run_workflow_local.py`) and been promoted to `main`: do a normal (non-editable) reinstall from `main`, restart the service (admin: `sc stop` / `sc start claude-jsonl-mcp-daemon`), then run `/mcp` in each Claude Code session to reconnect. While the server is down, `python ~/.claude/resources/claude-runtime/scripts/transcript_query.py` reads transcripts without it.

### Timezone-aware timestamps

JSONL timestamps are timezone-aware; always compare against `datetime.now(timezone.utc)`, never naive `datetime.now()`.

## 8. See Also

- **Full architecture**: [docs/architecture/overview.md](docs/architecture/overview.md)
- **All decisions**: [docs/adr/](docs/adr/)
- **Pending work**: [BACKLOG.md](BACKLOG.md)
- **How to contribute**: [CONTRIBUTING.md](CONTRIBUTING.md)
- **Agent contract**: [CLAUDE.md](CLAUDE.md) (for AI-agent-driven workflows)
- **README**: [README.md](README.md) (end-user front door)

---

**Last substantive update**: 2026-10-14
**Next review**: <YYYY-MM-DD — suggest quarterly>
**Maintained by**: @RoscoeTheDog
