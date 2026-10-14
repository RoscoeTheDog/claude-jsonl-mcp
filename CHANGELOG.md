<!-- [TEMPLATE:FILE id=01KR6NJHDMN0TJFE24Z9JDZTTE] -->
# Changelog

All notable changes to claude-jsonl-mcp will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

**Generation**: entries are auto-generated at `git tag` time by `scripts/generate_changelog.sh` from conventional commits. See [CONTRIBUTING.md](CONTRIBUTING.md) for the commit-type-to-section mapping.

**History before this file**: releases up to v0.4.1 predate the changelog and were never tagged; see `git log` and [DEVELOPER.md](DEVELOPER.md#6-recent-changes-of-note).

## [Unreleased]

<!-- Future entries accumulate here; generate_changelog.sh promotes them to a versioned section at tag time. -->

### Added

- URDS repo scaffolding via urds v2.28.0 (URDS v1.1): CLAUDE.md, DEVELOPER.md, LICENSE, docs/ tree, tier-B docs, `scripts/validate_urds.py`, upstream sync pointers.
- Attachment records (hook results, system and token reminders, queued commands) are a message type, `attachment`. They are searchable through their text fields and rendered in the text tier, and every row carries `attachment_type`. `message_types` accepts `"attachment"` and `"attachment:<type>"` (#6).
- `search_session` reports `scanned_bytes`, `total_bytes` and `complete` on every page, and says "no matches" only after a complete scan. A new `count_only=true` mode returns `total_matches` and `by_type` with no content, bounded by `max_seconds` and resumable by cursor (#8).
- `list_sessions` takes optional `cwd`, `since`, `until` and `first_prompt` filters, ANDed. `first_prompt` matches the first prompt the human actually typed. Filtered rows add only locators: `cwd`, first and last timestamps, and `first_prompt_cursor` (#9).
- New `session_timeline` tool: a session's compactions (trigger, pre- and post-token counts), `/clear` and resumes in one small page, each with the record's offset. Per-turn token usage is opt-in with `include_usage=true` and paged (#10).
- `get_user_prompts` returns messages the owner typed mid-turn (stored as `queued_command` attachments), in file order with `source: "mid-turn"`. Every prompt carries a `kind` (`human`, `slash_command`, `harness_notification`, `queued`), and `kinds=[...]` is an opt-in filter. The text tier renders a mid-turn message as the owner's words (#5).
- New `search_sessions` tool: one call searches the sessions `list_sessions` selects, with the same filters and order and the same match rule as `search_session`. Matches are grouped by session with `match_cursor` locators, and `count_only=true` gives per-session counts. Every page reports walk coverage and stops at `limit`, `max_response_bytes`, `max_scan_bytes` or `max_seconds`, with a cursor that resumes mid-session (#7).
- `search_session` and `search_sessions` filter tool calls by structure: `tool_name`, `tool_input` (Bash `command`, Edit/Write/Read `file_path`, or the input as JSON) and `outcome`. Each hit is one call, the `tool_use` paired with its `tool_result`, and carries `outcome` (`ok`, `error`, `rejected`, `interrupted`, `pending`, `unknown`), `result_cursor` and `duration_s`. `count_only` takes `group_by=tool_name|outcome|session`. With no tool-call filter both tools behave as before (#7).
- A local gate, `.github/run_workflow_local.py` over `.github/workflows/local-gate.yml`, since GitHub Actions is off. It runs the URDS validator, compiles `src`, holds a ruff F ceiling, and runs the test suite with the per-user directories isolated from the deployed service.

### Changed

- `message_types=["unknown"]` no longer returns attachment records, which are now their own type (#6).
- `get_user_prompts` returns mid-turn `queued_command` messages by default, and every row gains `kind` (#5).
- `list_sessions(first_prompt=)` matches the first prompt `get_user_prompts` labels `human`, so a typed skill command's `<command-message>` echo no longer counts as the first prompt. A session that opens with `/context:GET_HANDOFF` now matches on the first text typed after it (#9).
- `search_session`'s `query` defaults to `""`, so a tool-call filter can be used alone (#7).
- `uv.lock` refreshed: it was missing PR #12's dependencies and the dev extras, so every `uv sync` rewrote it.

### Deprecated

### Removed

### Fixed

- `tests/test_cli.py::test_config_validate_with_valid_config` validated the live service config instead of its fixture.
- An empty-query search hit (a type-only search, or a tool-call filter used alone) reported `match_count` as the length of the record's text plus one; it now carries no `match_count`, since an empty query matches no text.
- DEVELOPER.md said the deployed service runs the repo checkout; it runs a non-editable install, and the section now gives the deployment rules.

### Security
