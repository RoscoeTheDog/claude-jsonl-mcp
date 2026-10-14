# Checkpoint: t261014-c690

**Label**: drain-jsonl-issues
**Status**: CHECKPOINT (auto-authored 2026-10-14T18:17:31Z, refreshed from the shard at work_queue.py gate-pass 92f27f46e858; a mechanical view -- the shard is the authority)
**Supersedes**: nothing — consumed by GET_HANDOFF only if newer than the last sNNN
**Resume cursor**: session 3e2a261f-ebfc-426f-8cfe-319505f6f1ba | jsonl offset 3774191 | 2026-10-14T18:17:31Z | shard HEAD e99234dab
**Objective**: adopt urds (DONE) + daemon-service 8.0.0 (PR #12, DONE: reconciled in validate) + max-agent drain of issues #5-#10

---

## Working Set

| Resource | Expected | Verify |
|----------|----------|--------|
| `claude-jsonl-mcp` | on `dev` at e99234dab | `git -C "C:/Users/Admin/Documents/GitHub/claude-jsonl-mcp" log --oneline -1` |
| thread shard `_thread.t261014-c690.md` | judgment as rendered here | read the shard |

---

## Read First

- The shard `_thread.t261014-c690.md`: this file was rendered from it mechanically, so anything said since lives there and in the transcript after the cursor.
- phase: wave 1 (B-01M4XQN3CBWCX7DM6998GF6APB: #6 #8 #9 #10) + PR #12 + local gate landed on dev d7b0a1d via validate; gate 4/4, 443 passed, gate-pass recorded
- remaining risk: deploy (non-editable reinstall from main + service restart) is the owner's procedure, only after main is promoted; DEVELOPER.md section 7 still says the install is editable (U3); uv.lock on dev is stale (finding f5865b9fc7f)

---

## Next Steps

1. correct DEVELOPER.md 'deployed service runs the repo source' to the non-editable deploy rule [auto] size:S <- waits on daemon-service 8.0.0 brownfield adoption, PR #12
2. issues #5 (uid:01M4WEEK68S6KA0SVJRAWAP3PA) and #7 (uid:01M4WEEQ380Z9NRSVQ940CN2K7) [auto] size:M <- waits on issues #6 #8 #9 #10 via batch B-01M4XQN3CBWCX7DM6998GF6APB
3. promote dev -> main after the gate, per promote.md [auto] size:S <- waits on issues #5 (uid:01M4WEEK68S6KA0SVJRAWAP3PA) and #7 (uid:01M4WEEQ380Z9NRSVQ940CN2K7)

---

## References

- thread: t261014-c690
- label: drain-jsonl-issues
- source_session: 3e2a261f-ebfc-426f-8cfe-319505f6f1ba
