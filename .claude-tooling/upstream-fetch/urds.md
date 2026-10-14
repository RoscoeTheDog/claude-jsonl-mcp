<!-- [TEMPLATE:FILE id=01KR6NJHC477PQHAE5RGN8YQ5D] -->
---
audience: agent
---

# UPSTREAM_FETCH — urds Fetch Pointer

**Component**: urds
**Role**: Adopter-side fetch pointer. Planted at `{adopter_root}/.claude-tooling/upstream-fetch/urds.md` during initial adoption. Fetches fresh procedure from upstream on every invocation.
**Why remote**: Fetch procedures evolve with the template. A local copy rots. Always fetch fresh.

---

## Agent Instructions

When the user asks to "fetch from upstream", "sync with upstream", "update from template", "pull scaffold changes", or similar, execute the following steps. Do NOT improvise or substitute a local copy.

### Step 1: Fetch the latest procedure

Retrieve `components/urds/resources/helpers/PULL_URDS_PROTOCOL.md` from upstream at `{REF}` (`REF` = the manifest's `components.urds.fetch.ref`, else `main`) via the three-tier Retrieval Modes (BL-011) — try in order, fall through on failure:

0. `Bash("python ~/.claude/resources/claude-runtime/scripts/upstream_get.py components/urds/resources/helpers/PULL_URDS_PROTOCOL.md --component urds --out ~/.claude/.session-state/upstream-get/PULL_URDS_PROTOCOL.md")` then `Read` that file, when `upstream_get.py` exists (it resolves `REF` itself, tries gh then a clone, and makes no raw call for a private upstream; exit 1 names every tier's failure)
1. `WebFetch(url="https://raw.githubusercontent.com/RoscoeTheDog/claude-code-tooling/{REF}/components/urds/resources/helpers/PULL_URDS_PROTOCOL.md", prompt="Return the full document verbatim.")` (fails with 404 when upstream is a PRIVATE repo — not an error; fall through)
2. `Bash("gh api repos/RoscoeTheDog/claude-code-tooling/contents/components/urds/resources/helpers/PULL_URDS_PROTOCOL.md?ref={REF} -H 'Accept: application/vnd.github.raw'")` (authenticated)
3. Local clone, if present: `Read("<local claude-code-tooling clone>/components/urds/resources/helpers/PULL_URDS_PROTOCOL.md")` (verify the clone's `{REF}` is fetched-current first)

-> `INSTRUCTIONS`

! all three tiers fail -> HALT: "Cannot fetch the upstream urds pull procedure via raw, gh api, or local clone. Check network / auth (`gh auth status`) / repo visibility. If upstream moved, see the configuration table below." (a `components.urds.fetch` config in the manifest may pin a preferred mode and skip earlier tiers)

### Step 2: Execute the fetched instructions

Treat `INSTRUCTIONS` as the authoritative PROCEDURAL delegate for this sync. Follow it step-by-step. Do NOT:

- Cache the fetched content for future sessions
- Substitute a local or prior copy
- Skip steps
- Invoke other sync machinery in parallel

### Step 3: Report to user on completion

After the delegate's user-review gate and validation steps, the delegate handles final reporting. Verify the delegate ran STEP 9 (final report) before exiting.

---

## Configuration

Adopters may edit these if the template is forked or pinned to a specific branch/tag.

| Field | Default |
|-------|---------|
| Template repo | `RoscoeTheDog/claude-code-tooling` |
| Component path | `urds` |
| Procedure file | `resources/helpers/PULL_URDS_PROTOCOL.md` |
| Branch | `main` |

Full URL pattern: `https://raw.githubusercontent.com/{repo}/{branch}/{component_path}/{procedure_file}`

---

## Anti-Patterns

- ❌ Cache a local copy of PULL_URDS_PROTOCOL.md and use it instead -> instructions evolve
- ❌ Skip fetch and improvise a sync -> misses schema changes, deprecation migrations, manifest updates
- ❌ Invoke sync without a clean working tree -> sync commit mixes with in-flight work
- ❌ Auto-approve customized-file overwrites -> adopter loses intentional divergences
- ❌ Skip post-sync validation (`validate_urds.py`) -> leaves URDS non-compliance

---

## See Also

- `{adopter_root}/.template-manifest.json` — tracks adopted component versions per track
- `{adopter_root}/scripts/validate_urds.py` — adopter's copy of URDS validator (run post-sync)
- Upstream: `components/urds/CLAUDE.md` — component agent guide (for debugging sync issues)
