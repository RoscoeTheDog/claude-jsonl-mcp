<!-- [TEMPLATE:FILE id=01KR6NJHC3N0NFQTP6X5VCD7KC] -->
---
audience: agent
---

# UPSTREAM_BACKPORT — urds Backport Pointer

**Component**: urds
**Role**: Adopter-side backport pointer. Planted at `{adopter_root}/.claude-tooling/upstream-backport/urds.md` during initial adoption (or on opt-in later). Fetches fresh backport procedure from upstream on every invocation.
**Why remote**: Backport procedures evolve with the template. A local copy rots. Always fetch fresh.
**Pairs with**: `.claude-tooling/upstream-fetch/urds.md` (inverse direction; pull updates from upstream)

---

## Agent Instructions

When the user asks to "backport upstream", "backport [these] changes", "contribute upstream", "propagate upstream", or similar, execute the following steps. Do NOT improvise or substitute a local copy.

For ambiguous phrasings ("push to upstream", "send upstream", "share upstream", "open PR upstream"), confirm intent via `AskUserQuestion` BEFORE fetching the procedure: "Backport flow (push your domain's improvements to canonical upstream) or another action?"

For "create a PR upstream for ..." no mode hint is needed: every backport opens a PR (`direct-commit` retired, urds filesystem track v2.13.0). For "commit ... directly upstream", say so plainly before fetching -- the request names a route that no longer exists, and the backport will open a PR instead. There is no `--force-output-mode` flag to pass; the protocol has never accepted one.

### Step 1: Fetch the latest backport procedure

Retrieve `components/urds/resources/helpers/PUSH_URDS_PROTOCOL.md` from upstream at `{REF}` (`REF` = the manifest's `components.urds.fetch.ref`, else `main`) via the three-tier Retrieval Modes (BL-011): (0) `Bash("python ~/.claude/resources/claude-runtime/scripts/upstream_get.py components/urds/resources/helpers/PUSH_URDS_PROTOCOL.md --component urds --out ~/.claude/.session-state/upstream-get/PUSH_URDS_PROTOCOL.md")` then `Read` that file, when `upstream_get.py` exists (gh then a clone; no raw call for a private upstream) -> (1) raw.githubusercontent.com WebFetch (404 on a PRIVATE upstream = fall through, not an error) -> (2) `gh api repos/RoscoeTheDog/claude-code-tooling/contents/...?ref={REF} -H "Accept: application/vnd.github.raw"` -> (3) a fetched-current local clone. -> `INSTRUCTIONS`

! all three tiers fail -> HALT: "Cannot fetch the upstream urds backport procedure via raw, gh api, or local clone. Check network / auth (`gh auth status`) / repo visibility. If upstream moved, see the configuration table below."

### Step 2: Execute the fetched instructions

Treat `INSTRUCTIONS` as the authoritative PROCEDURAL delegate for this backport. Follow it step-by-step. Do NOT:

- Cache the fetched content for future sessions
- Substitute a local or prior copy
- Skip steps
- Bypass any user-review gate (STEP 5 in the protocol is mandatory)
- Bypass the privacy gate (STEP 3.4 hard-blocks on credential matches)

### Step 3: Report to user on completion

After the protocol's user-review gate (STEP 5), apply step (STEP 6), and final report (STEP 9), verify the protocol's exit reporting mentions:

- Output mode used (pr-mode-direct / pr-mode-fork)
- PR URL (there is no commit SHA at PUSH time; `PULL_URDS` stamps `upstream_sha` once upstream merges)
- Manifest history entry id
- Auto-archived BACKLOG entry count (if any)

If any of these are missing from the protocol's report, raise to the user.

---

## Configuration

Adopters may edit these if the template is forked or pinned to a specific branch/tag.

| Field | Default |
|-------|---------|
| Template repo | `RoscoeTheDog/claude-code-tooling` |
| Component path | `urds` |
| Procedure file | `resources/helpers/PUSH_URDS_PROTOCOL.md` |
| Branch | `main` |

Full URL pattern: `https://raw.githubusercontent.com/{repo}/{branch}/{component_path}/{procedure_file}`

If your manifest has `backport.upstream_repo` overriding the default, the WebFetch URL is adjusted accordingly. (The protocol reads this on STEP 2 — no client-side substitution needed here.)

---

## Trigger Phrases

**Primary** (auto-execute the flow):
- "backport upstream" / "backport to upstream"
- "backport these changes"
- "contribute upstream" / "contribute to upstream"
- "propagate upstream"

**Secondary** (disambiguate via `AskUserQuestion` before fetching):
- "push to upstream" — could be `git push`; ask first
- "send upstream" / "share upstream"
- "open PR upstream" — ask if backport flow or specific change

**Mode-specific** (both now reach the same place):
- "create a PR upstream for [change]" -> the ordinary flow; pr-mode is the only mode
- "commit [change] directly upstream" -> tell the user the mode was retired (v2.13.0) and that a PR will be opened; do not look for another way to honour it

**File-level discovery**:
- User reads `.claude-tooling/upstream-backport/urds.md` (this file) directly -> implicit invocation
- User opens `BACKLOG.md` and asks "let's address BL-NNN that suggests upstreaming X" -> agent surfaces "this looks like a backport candidate; invoke flow?"

---

## Anti-Patterns

- ❌ Cache a local copy of PUSH_URDS_PROTOCOL.md and use it instead -> instructions evolve
- ❌ Skip fetch and improvise a backport -> misses privacy gate, classification logic, manifest provenance
- ❌ Override the privacy gate via `AskUserQuestion` during the flow -> hard-block exists for a reason; auditable override requires manifest edit only
- ❌ Auto-merge PRs created by backport flow -> defeats human-review gate even for ADMIN
- ❌ Run backport while the fetch flow is in progress concurrently -> manifest race; serialize sync operations
- ❌ Skip post-apply manifest update -> backport "succeeds" but provenance is lost
- ❌ Run backport without a clean working tree -> diff includes unstaged work; produces incoherent upstream commit

---

## See Also

- `{adopter_root}/.claude-tooling/upstream-fetch/urds.md` — inverse flow (pull updates from upstream)
- `{adopter_root}/.template-manifest.json` — adoption state, backport config, history
- Upstream: `components/urds/CLAUDE.md` — component agent guide
- Upstream: `components/urds/resources/SSOT/urds.md` — full URDS schema (Rule BP1+ for backport rules)
