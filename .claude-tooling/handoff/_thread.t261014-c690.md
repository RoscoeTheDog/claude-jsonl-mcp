# Thread: t261014-c690 (live)

**Label**: adopt-urds-then-daemon | **Born**: 2026-10-14T05:31:30+00:00 | **Bound session**: c690cb85 | **Judgment updated**: 2026-10-14T07:00:09Z

## Judgment (agent-maintained)

task: adopt urds (DONE: PR #11 merged as 8800293) then /upstream:ADOPT_DAEMON brownfield, daemon-service 8.0.0 @ upstream main c034066
phase: rewire done -- server.py->tools.py on mcp/server.py regions, config->app_settings (server+otel kept, sse migration in setup), CLI moved to infrastructure/cli, legacy flat modules + daemon/ + scripts/installer.py removed; suite 385 passed 0 failed; check_upstream 68 present 5 rendered 0 missing
next action: compose manifest daemon-service entry, plant_pointers, adoption-profile.yaml, conflict report, docs (README/CLAUDE/BACKLOG BL-001), commit, PR
blocker: backport opt-in + adoption-profile overrides (asked)
remaining risk: large core rewire of a running service (server.py 2383L -> domain tools module, cli, daemon/* -> lifecycle/*); full test suite must pass before PR; uncommitted .claude-tooling/queue/findings.jsonl in live checkout

## Units

- [x] U1-adopt-urds  urds 2.28.0 adoption [auto] [gov] size:M verify:validate_urds.py expect:16/0/0 -- done 2026-10-14 (PR #11 -> 8800293)
- [>] U2-adopt-daemon  daemon-service 8.0.0 brownfield adoption [ruling] [adopt] size:L verify:run_pytest tests/ + check_upstream --language python expect:all pass, present>=71 <- after U1

## Commits (hook-maintained -- do not hand-edit)
- 2026-10-13T22:31:29-07:00 chore/upstream-urds-2.28.0@475155f chore(urds): migrate to URDS-schema v1.1 / urds filesystem-track v2.28.0 [42 files] [occ=245868] [s=c690cb85]
- 2026-10-13T22:46:06-07:00 chore/upstream-daemon-service-8.0.0@39d985d wip(daemon-service): plant 8.0.0 snippets at mirrored paths [87 files] [occ=395944] [s=c690cb85]
- 2026-10-13T22:46:54-07:00 chore/upstream-daemon-service-8.0.0@7f6c5e6 docs(handoff): auto-checkpoint t261014-c690 [2 files] [occ=426482] [s=c690cb85]
- 2026-10-13T23:04:40-07:00 chore/upstream-daemon-service-8.0.0@3ab4b42 wip(daemon-service): migration log + owner rulings [2 files] [occ=433992] [s=c690cb85]
- 2026-10-13T23:58:54-07:00 chore/upstream-daemon-service-8.0.0@1583255 wip(daemon-service): rewire legacy modules onto the 8.0.0 snippets [54 files] [occ=613022] [s=c690cb85]
- 2026-10-14T00:00:00-07:00 chore/upstream-daemon-service-8.0.0@ac35637 fix(tests): restore LF endings in files rewritten on Windows [15 files] [occ=620317] [s=c690cb85]

## Asks (hook-maintained -- do not hand-edit)

- ledger opened 2026-10-14T05:31:30+00:00
- 2026-10-14T06:03:55Z asked: Config shape | Env vars [s=c690cb85]
- 2026-10-14T06:33:52Z asked: Transport [s=c690cb85]
- 2026-10-14T07:08:21Z asked: Backport | Profile [s=c690cb85]
