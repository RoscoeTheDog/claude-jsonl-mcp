# Thread: t261014-c690 (live)

**Label**: drain-jsonl-issues | **Born**: 2026-10-14T05:31:30+00:00 | **Bound session**: 3e2a261f | **Judgment updated**: 2026-10-15T03:34:40Z

## Judgment (agent-maintained)

task: adopt urds + daemon-service 8.0.0 (PR #12) + drain every open jsonl-mcp issue through validate -> dev -> main (owner ruling 2026-10-14)
phase: ALL DONE and on main e8b8945 (gate 4/4, 523 passed at that SHA): issues #5-#10 closed, local gate added, DEVELOPER.md deploy rules, uv.lock refreshed; validate == dev == main == e8b8945
next action: pull daemon-service 8.0.0 -> 8.2.1 (/upstream:FETCH_DAEMON, then PULL_DAEMON; reconcile through validate + gate), then urds 2.28.0 -> 2.29.0
blocker: none
remaining risk: deployed service still runs v0.4.1 (SSE); the deploy needs the owner's admin shell and a config migration (transport sse -> streamable-http) and every session must /mcp after; 3 empty worktree dirs under .claude/worktrees (drain-4W4K00PZ, drain-RAWAP3PA, release-B-01M4XS33M05GWR6WN1JFDSB034) held open by this session's process

## Units

- [x] U1-adopt-urds  urds 2.28.0 adoption [auto] [gov] size:M verify:validate_urds.py expect:16/0/0 -- done 2026-10-14 (PR #11 -> 8800293)
- [x] U2-adopt-daemon  daemon-service 8.0.0 brownfield adoption, PR #12 [external] [adopt] size:L -- done 2026-10-14 (reconciled into validate f8d102b, on dev d7b0a1d; owner ruled the validate path 2026-10-14) <- after U1
- [x] U3-fix-deploy-doc  correct DEVELOPER.md 'deployed service runs the repo source' to the non-editable deploy rule [auto] [adopt] size:S verify:contains:DEVELOPER.md:The install is editable expect:nonzero <- after U2 -- done 2026-10-14 (release/B-01M4XS33M05GWR6WN1JFDSB034, dev 92f27f4)
- [x] U4-drain-wave-1  issues #6 #8 #9 #10 via batch B-01M4XQN3CBWCX7DM6998GF6APB [auto] [adopt] size:L -- done 2026-10-14 (dev d7b0a1d)
- [x] U5-drain-wave-2  issues #5 (uid:01M4WEEK68S6KA0SVJRAWAP3PA) and #7 (uid:01M4WEEQ380Z9NRSVQ940CN2K7) [auto] [adopt] size:M <- after U4 -- done 2026-10-14 (dev 92f27f4)
- [x] U6-promote-main  promote dev -> main after the gate, per promote.md [auto] [adopt] size:S <- after U5 -- done 2026-10-14 (main c55e88d, backup d7ff854, gate 4/4 481 passed at that SHA, far side verified)

- [x] U7-deploy-main  reinstall the service non-editable from main and restart it [external] [adopt] size:S raised:01M4XTCDJZA9PNF8VXE56X6SDH gate:external(owner: needs an admin shell for the installer and sc stop/start; lift: the owner picks a moment, per the Hold ruling 2026-10-14) <- after U6 -- parked 2026-10-14: owner ruled Hold by question; decision closed, issue #13 closed; Hold lifted by the owner 2026-10-14 ("I'm ready to do #2"), main checkout switched to main for it -- done 2026-10-15: owner reinstalled from main e8b8945; deployed tools.py/session_reader.py/app_settings.py hashes equal main; config migrated to streamable-http, client entry http /mcp; E2E over the live MCP passed for every new tool and filter
- [x] U8-drain-wave-3  first_prompt kind alignment + #7 tool-call filters via batch B-01M4Y5KYA8S2DYNNQSN0T6REG0 [auto] [adopt] size:M -- done 2026-10-14 (dev 622a39a)
- [x] U9-empty-query-count  empty-query match_count fix via batch B-01M4Y85KTTRY83K0CH6FD0Q41F [auto] [adopt] size:S -- done 2026-10-14 (dev db177f4)
- [ ] U10-pull-daemon-8-2  pull daemon-service 8.0.0 -> 8.2.1 (two minor releases) and reconcile through validate [auto] [adopt] size:M

## Commits (hook-maintained -- do not hand-edit)
- 2026-10-13T22:31:29-07:00 chore/upstream-urds-2.28.0@475155f chore(urds): migrate to URDS-schema v1.1 / urds filesystem-track v2.28.0 [42 files] [occ=245868] [s=c690cb85]
- 2026-10-13T22:46:06-07:00 chore/upstream-daemon-service-8.0.0@39d985d wip(daemon-service): plant 8.0.0 snippets at mirrored paths [87 files] [occ=395944] [s=c690cb85]
- 2026-10-13T22:46:54-07:00 chore/upstream-daemon-service-8.0.0@7f6c5e6 docs(handoff): auto-checkpoint t261014-c690 [2 files] [occ=426482] [s=c690cb85]
- 2026-10-13T23:04:40-07:00 chore/upstream-daemon-service-8.0.0@3ab4b42 wip(daemon-service): migration log + owner rulings [2 files] [occ=433992] [s=c690cb85]
- 2026-10-13T23:58:54-07:00 chore/upstream-daemon-service-8.0.0@1583255 wip(daemon-service): rewire legacy modules onto the 8.0.0 snippets [54 files] [occ=613022] [s=c690cb85]
- 2026-10-14T00:00:00-07:00 chore/upstream-daemon-service-8.0.0@ac35637 fix(tests): restore LF endings in files rewritten on Windows [15 files] [occ=620317] [s=c690cb85]
- 2026-10-14T10:57:41-07:00 dev@b81e6f6 chore(queue): close drain batch B-01M4XQN3CBWCX7DM6998GF6APB (wave 1) [10 files] [occ=408629] [s=3e2a261f]
- 2026-10-14T11:18:26-07:00 dev@c55e88d chore(queue): close drain batch B-01M4XS33M05GWR6WN1JFDSB034 (wave 2) [8 files] [occ=473331] [s=3e2a261f]
- 2026-10-14T11:22:12-07:00 dev@128e4f2 chore(queue): record the main promote and raise the deploy [3 files] [occ=488203] [s=3e2a261f]
- 2026-10-14T12:38:51-07:00 dev@37e69cf chore(queue): record the Hold ruling on the deploy [2 files] [occ=496175] [s=3e2a261f]
- 2026-10-14T14:37:57-07:00 dev@5ca3193 chore(queue): owner directs the drain of the two open rows [2 files] [occ=511598] [s=3e2a261f]
- 2026-10-14T15:04:25-07:00 dev@f2e06eb chore(queue): close drain batch B-01M4Y5KYA8S2DYNNQSN0T6REG0 [7 files] [occ=549764] [s=3e2a261f]
- 2026-10-14T15:19:56-07:00 dev@e529c15 chore(handoff): the deploy unit waits on the owner, not an agent [1 files] [occ=558043] [s=3e2a261f]
- 2026-10-14T15:29:00-07:00 dev@e8b8945 chore(queue): close drain batch B-01M4Y85KTTRY83K0CH6FD0Q41F [5 files] [occ=588072] [s=3e2a261f]
- 2026-10-14T16:44:14-07:00 dev@1c57b2a docs(handoff): auto-checkpoint t261014-c690 [2 files] [occ=632586] [s=3e2a261f]
- 2026-10-14T20:24:25-07:00 dev@943f867 chore(handoff): owner lifts the deploy hold; deploy unit in flight [1 files] [occ=122721] [s=3e2a261f]

## Asks (hook-maintained -- do not hand-edit)

- ledger opened 2026-10-14T05:31:30+00:00
- 2026-10-14T06:03:55Z asked: Config shape | Env vars [s=c690cb85]
- 2026-10-14T06:33:52Z asked: Transport [s=c690cb85]
- 2026-10-14T07:08:21Z asked: Backport | Profile [s=c690cb85]
- 2026-10-14T19:38:08Z asked: Deploy [s=3e2a261f]
