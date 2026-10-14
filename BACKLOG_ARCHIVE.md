<!-- [TEMPLATE:FILE id=01KR6NJHDMQ021EPDBX6X5KQMA] -->
# claude-jsonl-mcp - Backlog Archive

Append-only archive of `completed` and `dropped` BACKLOG entries, moved 30 days after status change (URDS Rule BL1).

**Rules**:
- Same schema as [BACKLOG.md](BACKLOG.md). Entries retain original `id` (monotonic across active + archive).
- Never delete archived entries — they're the historical record of what shipped vs. was abandoned.
- Never revive a `dropped` entry; create a new entry with a fresh id that references the dropped one in its `related` field.

---

<!-- Archive entries go here, oldest-first. When moving an entry: copy as-is from BACKLOG.md, update status to 'completed' or 'dropped' (if not already), add a 'completed: YYYY-MM-DD' or 'dropped: YYYY-MM-DD' line in frontmatter noting the event date. -->

<!-- Example skeleton (delete before first real archive):

---
id: BL-000
title: Example archived entry (delete)
status: completed
priority: low
created: [YYYY-MM-DD]
updated: [YYYY-MM-DD]
completed: [YYYY-MM-DD]
blocked_by: none
related: []
owner: @example
---

## Context

(Original context preserved from active backlog.)

## Outcome

(What ended up happening. For 'completed': what shipped. For 'dropped': why abandoned.)

-->
