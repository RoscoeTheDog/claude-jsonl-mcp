<!-- [TEMPLATE:FILE id=01KX24S8G692WG4CEMXAZTXNEH] -->
---
audience: agent
---

# UPSTREAM_BACKPORT — daemon-service Backport Pointer

**Component**: daemon-service
**Role**: Adopter-side backport pointer. Planted at `{adopter_root}/.claude-tooling/upstream-backport/daemon-service.md` during daemon-service adoption when backport is opted in (by `plant_pointers.py`). Fetches the fresh backport procedure from upstream on every invocation.
**Why remote**: Backport procedures evolve with the template. A local copy rots. Always fetch fresh.
**Pairs with**: `.claude-tooling/upstream-fetch/daemon-service.md` (inverse direction; pull updates from upstream).

---

## Agent Instructions

When the user asks to "backport daemon changes", "contribute daemon-service improvements upstream", "propagate upstream", or similar, execute the following. Do NOT improvise or substitute a local copy.

For ambiguous phrasings ("push to upstream", "send upstream", "open PR upstream"), confirm intent via `AskUserQuestion` BEFORE fetching: "Backport flow (push your daemon improvements to canonical upstream) or another action?"

### Step 1: Fetch the latest backport procedure

Retrieve `components/templates/daemon-service/resources/helpers/PUSH_DAEMON_PROTOCOL.md` from upstream at `{REF}` (`REF` = the manifest's `components.daemon-service.fetch.ref`, else `main`) via the three-tier Retrieval Modes (BL-011): (0) `Bash("python ~/.claude/resources/claude-runtime/scripts/upstream_get.py components/templates/daemon-service/resources/helpers/PUSH_DAEMON_PROTOCOL.md --component daemon-service --out ~/.claude/.session-state/upstream-get/PUSH_DAEMON_PROTOCOL.md")` then `Read` that file, when `upstream_get.py` exists (gh then a clone; no raw call for a private upstream) -> (1) raw.githubusercontent.com WebFetch (404 on a PRIVATE upstream = fall through, not an error) -> (2) `gh api repos/RoscoeTheDog/claude-code-tooling/contents/...?ref={REF} -H "Accept: application/vnd.github.raw"` -> (3) a fetched-current local clone. -> `INSTRUCTIONS`

! all three tiers fail -> HALT: "Cannot fetch the upstream daemon-service backport procedure via raw, gh api, or local clone. Check network / auth (`gh auth status`) / repo visibility. If upstream moved, see the configuration table below."

### Step 2: Execute the fetched instructions

Treat `INSTRUCTIONS` as the authoritative PROCEDURAL delegate for this backport. Follow it step-by-step. Do NOT cache it, substitute a prior copy, skip steps, or bypass the STEP 2.5 backport-etiquette gate or any user-review gate.

### Step 3: Report on completion

Verify the protocol's exit report names the output mode (`pr-mode-direct` / `pr-mode-fork` — `direct-commit` was retired in v2.24.0), the PR URL, and the manifest history entry. If any are missing, raise to the user.

---

## Configuration

Adopters may edit these if the template is forked or pinned to a branch/tag.

| Field | Default |
|-------|---------|
| Template repo | `RoscoeTheDog/claude-code-tooling` |
| Component path | `components/templates/daemon-service` |
| Procedure file | `resources/helpers/PUSH_DAEMON_PROTOCOL.md` |
| Branch | `main` |

Full URL pattern: `https://raw.githubusercontent.com/{repo}/{branch}/{component_path}/{procedure_file}`

---

## Anti-Patterns

- ❌ Cache a local copy of PUSH_DAEMON_PROTOCOL.md and use it instead -> instructions evolve
- ❌ Skip fetch and improvise a backport -> misses the backport-etiquette gate (STEP 2.5), canonical-source routing, classification logic
- ❌ Backport `urds`-owned regions through this pointer -> wrong destination (use the urds backport)
- ❌ Run backport without a clean working tree -> diff includes unstaged work; produces an incoherent upstream commit

---

## See Also

- `{adopter_root}/.claude-tooling/upstream-fetch/daemon-service.md` — inverse flow (pull updates from upstream)
- `{adopter_root}/.template-manifest.json` — adoption state, backport config, history
- Upstream: `components/templates/daemon-service/CLAUDE.md` — component agent guide
- Upstream: `_meta/backport-etiquette/SSOT/spec.md` — cross-boundary contribution discipline
