# Checkpoint: t261014-c690

**Label**: adopt-urds-then-daemon
**Status**: CHECKPOINT (auto-authored 2026-10-14T17:55:39Z, refreshed from the shard at work_queue.py done uid:01M4WEEN4R4MBR8QBQZ2FXF8ME; a mechanical view -- the shard is the authority)
**Supersedes**: nothing — consumed by GET_HANDOFF only if newer than the last sNNN
**Resume cursor**: session 3e2a261f-ebfc-426f-8cfe-319505f6f1ba | jsonl offset 3024709 | 2026-10-14T17:55:39Z | shard HEAD d7b0a1df6
**Objective**: adopt urds (DONE: PR #11 merged as 8800293) then /upstream:ADOPT_DAEMON brownfield, daemon-service 8.0.0 @ upstream main c034066

---

## Working Set

| Resource | Expected | Verify |
|----------|----------|--------|
| `claude-jsonl-mcp` | on `dev` at d7b0a1df6 | `git -C "C:/Users/Admin/Documents/GitHub/claude-jsonl-mcp" log --oneline -1` |
| thread shard `_thread.t261014-c690.md` | judgment as rendered here | read the shard |

---

## Read First

- The shard `_thread.t261014-c690.md`: this file was rendered from it mechanically, so anything said since lives there and in the transcript after the cursor.
- phase: rewire done -- server.py->tools.py on mcp/server.py regions, config->app_settings (server+otel kept, sse migration in setup), CLI moved to infrastructure/cli, legacy flat modules + daemon/ + scripts/installer.py removed; suite 385 passed 0 failed; check_upstream 68 present 5 rendered 0 missing
- remaining risk: large core rewire of a running service (server.py 2383L -> domain tools module, cli, daemon/* -> lifecycle/*); full test suite must pass before PR; uncommitted .claude-tooling/queue/findings.jsonl in live checkout

---

## Next Steps

1. daemon-service 8.0.0 brownfield adoption [ruling] size:L (in flight) <- waits on urds 2.28.0 adoption

---

## Blocked

backport opt-in + adoption-profile overrides (asked)

---

## References

- thread: t261014-c690
- label: adopt-urds-then-daemon
- source_session: 3e2a261f-ebfc-426f-8cfe-319505f6f1ba
