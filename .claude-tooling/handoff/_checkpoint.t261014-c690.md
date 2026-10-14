# Checkpoint: t261014-c690

**Label**: drain-jsonl-issues
**Status**: CHECKPOINT (auto-authored 2026-10-14T23:43:39Z, deadman fire; session idle)
**Supersedes**: nothing — consumed by GET_HANDOFF only if newer than the last sNNN
**Resume cursor**: session 3e2a261f-ebfc-426f-8cfe-319505f6f1ba | jsonl offset 5404186 | 2026-10-14T23:43:39Z | shard HEAD e8b8945
**Skill Version**: context v2.146.1-alpha
**Objective**: adopt urds + daemon-service 8.0.0 (PR #12) + drain every open claude-jsonl-mcp issue through validate -> dev -> main

---

## Do Not

- Install into `%LOCALAPPDATA%\claude-jsonl-mcp\venv`, run the installer, or stop/start/restart `claude-jsonl-mcp-daemon` while developing — because: other live sessions depend on the deployed service (owner ruling 2026-10-14) — until: a change is gated and promoted to main AND the owner, who holds the admin shell, chooses to deploy
- Land any branch straight on `dev` — because: owner ruled branches reconcile in `validate`, gate there, fast-forward `dev`, then promote `main` — unless: the commit is queue/register bookkeeping on `dev` itself

---

## Working Set

| Resource | Expected | Verify |
|----------|----------|--------|
| `claude-jsonl-mcp` main checkout | on `dev` at e8b8945, only `.claude-tooling/drain/` untracked plus this shard | `git -C "C:/Users/Admin/Documents/GitHub/claude-jsonl-mcp" status --porcelain; git -C "C:/Users/Admin/Documents/GitHub/claude-jsonl-mcp" log --oneline -1` |
| `validate` worktree `.claude/worktrees/validate` | branch `validate` at e8b8945, clean; origin/validate e8b8945 | `git -C "C:/Users/Admin/Documents/GitHub/claude-jsonl-mcp/.claude/worktrees/validate" status --porcelain; git -C "C:/Users/Admin/Documents/GitHub/claude-jsonl-mcp" rev-parse --short origin/validate` |
| `origin/main` | e8b8945 (promoted, gate 4/4, 523 passed at that SHA) | `git -C "C:/Users/Admin/Documents/GitHub/claude-jsonl-mcp" ls-remote origin refs/heads/main` |
| deployed service venv | claude_jsonl_mcp 0.4.1, non-editable (deploy on Hold) | `ls "$LOCALAPPDATA/claude-jsonl-mcp/venv/Lib/site-packages" \| grep -i claude_jsonl_mcp` |
| leftover empty dirs | `.claude/worktrees/drain-4W4K00PZ`, `drain-RAWAP3PA`, `release-B-01M4XS33M05GWR6WN1JFDSB034` exist, no git state (held open by this session's process) | `ls -d "C:/Users/Admin/Documents/GitHub/claude-jsonl-mcp/.claude/worktrees"/*/` |

---

## Read First

- The shard `_thread.t261014-c690.md` — authoritative judgment and units; this file is a view of it.
- `.claude-tooling/BACKLOG.md` — the runtime work register (created this session; every drained row is ticked there).

---

## Next Steps

1. Pull daemon-service 8.0.0 -> 8.2.0 (two minor releases) and reconcile through validate [auto] size:M — `/upstream:FETCH_DAEMON` previews, `/upstream:PULL_DAEMON` applies

Waiting on others:
- Reinstall the service non-editable from main and restart it [external] — waits on the owner's admin shell, at a moment the owner picks (Hold ruling 2026-10-14; decision closed, issue #13 closed)

---

## Decisions Made

- Branches reconcile in `validate` -> gate -> `dev` -> promote `main` (owner, 2026-10-14)
- PR #12 keeps daemon-service's installer; deploys stay a non-editable reinstall from promoted main; service tree not adopted (owner, 2026-10-14)
- Deploy held (owner, by question 2026-10-14); a deploy unit is EXTERNAL, owner-only (owner correction 2026-10-14)

---

## References

- thread: t261014-c690
- label: drain-jsonl-issues
- source_session: 3e2a261f-ebfc-426f-8cfe-319505f6f1ba
- memory: feedback_deployment.md (deployment rules), feedback_branching.md (validate integration path)
- upstream issue: https://github.com/RoscoeTheDog/claude-code-tooling/issues/523 (affected_run src-layout selection)
