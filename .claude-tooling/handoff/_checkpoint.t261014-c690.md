# Checkpoint: t261014-c690

**Label**: adopt-urds-then-daemon
**Status**: CHECKPOINT (auto-authored 2026-10-14T05:46:21Z, stamp-then-ask before a ruling)
**Supersedes**: nothing — consumed by GET_HANDOFF only if newer than the last sNNN
**Resume cursor**: session c690cb85-bfa3-4866-9895-886dc40ee438 | jsonl offset 2894573 | 2026-10-14T05:46:21Z | shard HEAD 39d985d
**Skill Version**: context v2.146.0-alpha
**Objective**: Adopt daemon-service 8.0.0 (brownfield) into claude-jsonl-mcp on top of the merged urds adoption.

---

## Do Not

- Commit on `dev` or `git checkout` in the live checkout — because: the service runs from that checkout and ADOPT_DAEMON lands as a PR — until: the PR for `chore/upstream-daemon-service-8.0.0` merges
- Rewrite any planted snippet outside its `[TEMPLATE:*]` adopter regions — because: snippets stay byte-identical to canon (mcp:P10) — unless: the owner rules a recorded customization (e.g. env overrides in config/settings.py)

---

## Working Set

| Resource | Expected | Verify |
|----------|----------|--------|
| live checkout `C:/Users/Admin/Documents/GitHub/claude-jsonl-mcp` | on `dev` @ 8800293, clean except untracked `.claude-tooling/queue/findings.jsonl` | `git -C C:/Users/Admin/Documents/GitHub/claude-jsonl-mcp status --porcelain; git -C C:/Users/Admin/Documents/GitHub/claude-jsonl-mcp rev-parse --short HEAD` |
| adoption worktree `.claude/worktrees/upstream-daemon-service-8.0.0` | branch `chore/upstream-daemon-service-8.0.0`, snippets planted (WIP commit), legacy modules not yet rewired | `git -C C:/Users/Admin/Documents/GitHub/claude-jsonl-mcp/.claude/worktrees/upstream-daemon-service-8.0.0 log --oneline -2` |
| upstream snapshot | daemon-service 8.0.0 @ c034066 under the upstream cache `adopt-daemon-service` | `head -1 C:/Users/Admin/.claude/.session-state/upstream/918636fc144e6b14/upstream-tree/adopt-daemon-service/components/templates/daemon-service/VERSION` |
| GitHub settings | Actions disabled, delete_branch_on_merge on | `gh api repos/RoscoeTheDog/claude-jsonl-mcp/actions/permissions --jq .enabled` |

---

## Next Steps

- daemon-service 8.0.0 brownfield adoption [ruling] size:L — in flight; waits on the config-shape and env-override rulings, then: responsibility matrix -> rewire config.py/config/ collision, server.py -> domain tools module, cli/*, daemon/* -> lifecycle/*, scripts/installer.py -> installer/ package (BL-001) -> deps, audits, run_pytest -> manifest, pointers, profile -> PR

---

## Blocked

- Config shape: keep top-level `server` + `otel` sections vs template single app key + one-time config.json migration (ruling)
- Env overrides `CLAUDE_JSONL_MCP_<SECTION>__<FIELD>`: drop (snippet as shipped) vs keep (customized settings.py) (ruling)

---

## Decisions Made

- Values module: claude-jsonl-mcp / claude_jsonl_mcp / 8422 / `$LOCALAPPDATA/claude-jsonl-mcp/config/config.json` / SERVER_PACKAGE mcp / SERVER_MODULE server / python launcher row — read from the repo, no ruling needed
- Server variant: MCP-only `mcp/server.py` (matches current SSE behaviour)

---

## References

- source_session: c690cb85-bfa3-4866-9895-886dc40ee438
- thread: t261014-c690
- label: adopt-urds-then-daemon
- urds PR: https://github.com/RoscoeTheDog/claude-jsonl-mcp/pull/11 (merged 8800293)
