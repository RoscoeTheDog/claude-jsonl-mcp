# Checkpoint: t261014-c690

**Label**: drain-jsonl-issues
**Status**: CHECKPOINT (auto-authored 2026-10-14T22:28:39Z, refreshed from the shard at work_queue.py gate-pass db177f4c6279; a mechanical view -- the shard is the authority)
**Supersedes**: nothing — consumed by GET_HANDOFF only if newer than the last sNNN
**Resume cursor**: session 3e2a261f-ebfc-426f-8cfe-319505f6f1ba | jsonl offset 5203203 | 2026-10-14T22:28:39Z | shard HEAD e529c15da
**Objective**: adopt urds (DONE) + daemon-service 8.0.0 (PR #12, DONE: reconciled in validate) + max-agent drain of issues #5-#10

---

## Working Set

| Resource | Expected | Verify |
|----------|----------|--------|
| `claude-jsonl-mcp` | on `dev` at e529c15da | `git -C "C:/Users/Admin/Documents/GitHub/claude-jsonl-mcp" log --oneline -1` |
| thread shard `_thread.t261014-c690.md` | judgment as rendered here | read the shard |

---

## Read First

- The shard `_thread.t261014-c690.md`: this file was rendered from it mechanically, so anything said since lives there and in the transcript after the cursor.
- phase: wave 1 (#6 #8 #9 #10) + PR #12 + local gate on dev d7b0a1d; wave 2 (B-01M4XS33M05GWR6WN1JFDSB034: #5 #7) + DEVELOPER.md fix + uv.lock on dev 92f27f4; gate 4/4, 481 passed, gate-pass recorded
- remaining risk: deploy (non-editable reinstall from main + service restart) is the owner's procedure, only after main is promoted; DEVELOPER.md section 7 still says the install is editable (U3); uv.lock on dev is stale (finding f5865b9fc7f)

---

## Next Steps

1. promote dev -> main (batch B-01M4Y5KYA8S2DYNNQSN0T6REG0 gated at 622a39a, 517 passed); open: empty-query match_count row (uid:01M4Y6W1KGA2391R3J4W4K00PZ); daemon-service 8.1.0 pull; deploy held by owner

Parked:
- reinstall the service non-editable from main and restart it -- owner ruled Hold by question; decision closed, issue #13 closed

---

## References

- thread: t261014-c690
- label: drain-jsonl-issues
- source_session: 3e2a261f-ebfc-426f-8cfe-319505f6f1ba
