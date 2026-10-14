# Checkpoint: t261014-c690

**Label**: drain-jsonl-issues
**Status**: CHECKPOINT (auto-authored 2026-10-14T22:03:52Z, refreshed from the shard at work_queue.py gate-pass 622a39aaf337; a mechanical view -- the shard is the authority)
**Supersedes**: nothing — consumed by GET_HANDOFF only if newer than the last sNNN
**Resume cursor**: session 3e2a261f-ebfc-426f-8cfe-319505f6f1ba | jsonl offset 4713634 | 2026-10-14T22:03:52Z | shard HEAD 76b39d4e1
**Objective**: adopt urds (DONE) + daemon-service 8.0.0 (PR #12, DONE: reconciled in validate) + max-agent drain of issues #5-#10

---

## Working Set

| Resource | Expected | Verify |
|----------|----------|--------|
| `claude-jsonl-mcp` | on `dev` at 76b39d4e1 | `git -C "C:/Users/Admin/Documents/GitHub/claude-jsonl-mcp" log --oneline -1` |
| thread shard `_thread.t261014-c690.md` | judgment as rendered here | read the shard |

---

## Read First

- The shard `_thread.t261014-c690.md`: this file was rendered from it mechanically, so anything said since lives there and in the transcript after the cursor.
- phase: wave 1 (#6 #8 #9 #10) + PR #12 + local gate on dev d7b0a1d; wave 2 (B-01M4XS33M05GWR6WN1JFDSB034: #5 #7) + DEVELOPER.md fix + uv.lock on dev 92f27f4; gate 4/4, 481 passed, gate-pass recorded
- remaining risk: deploy (non-editable reinstall from main + service restart) is the owner's procedure, only after main is promoted; DEVELOPER.md section 7 still says the install is editable (U3); uv.lock on dev is stale (finding f5865b9fc7f)

---

## Next Steps

1. drain the open rows: #7 tool-call filters (uid:01M4XSW0486X04WPK0W5F55JRS), first_prompt kind alignment (uid:01M4XSK5X0EQMMS9ZP45HEJB25); pull daemon-service 8.1.0 (/upstream:FETCH_DAEMON then PULL_DAEMON)

Parked:
- reinstall the service non-editable from main c55e88d and restart it -- owner ruled Hold by question (service stays on v0.4.1 until the owner picks a moment; decision closed, issue #13 closed)

---

## References

- thread: t261014-c690
- label: drain-jsonl-issues
- source_session: 3e2a261f-ebfc-426f-8cfe-319505f6f1ba
