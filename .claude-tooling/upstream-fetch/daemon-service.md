<!-- [TEMPLATE:FILE id=01KX24S8G79WJ9FQWFAQARGJ91] -->
---
audience: agent
---

# UPSTREAM_FETCH — daemon-service Fetch Pointer

**Component**: daemon-service
**Role**: Adopter-side fetch pointer. Planted at `{adopter_root}/.claude-tooling/upstream-fetch/daemon-service.md` during daemon-service adoption (by `plant_pointers.py`). Fetches the fresh pull procedure from upstream on every invocation.
**Why remote**: Sync procedures evolve with the template. A local copy rots. Always fetch fresh.

---

## Agent Instructions

When the user asks to "fetch daemon updates", "sync daemon-service with upstream", "update from the daemon template", or "check daemon-service upstream", execute the following. Do NOT improvise or substitute a local copy.

### Step 1: Fetch the latest procedure

Retrieve `components/templates/daemon-service/resources/helpers/PULL_DAEMON_PROTOCOL.md` from upstream at `{REF}` (`REF` = the manifest's `components.daemon-service.fetch.ref`, else `main`) via the protocol's three-tier Retrieval Modes (BL-011) — try in order, fall through on failure:

0. `Bash("python ~/.claude/resources/claude-runtime/scripts/upstream_get.py components/templates/daemon-service/resources/helpers/PULL_DAEMON_PROTOCOL.md --component daemon-service --out ~/.claude/.session-state/upstream-get/PULL_DAEMON_PROTOCOL.md")` then `Read` that file, when `upstream_get.py` exists (it resolves `REF` itself, tries gh then a clone, and makes no raw call for a private upstream; exit 1 names every tier's failure)
1. `WebFetch(url="https://raw.githubusercontent.com/RoscoeTheDog/claude-code-tooling/{REF}/components/templates/daemon-service/resources/helpers/PULL_DAEMON_PROTOCOL.md", prompt="Return the full document verbatim.")` (fails with 404 when upstream is a PRIVATE repo — not an error; fall through)
2. `Bash("gh api repos/RoscoeTheDog/claude-code-tooling/contents/components/templates/daemon-service/resources/helpers/PULL_DAEMON_PROTOCOL.md?ref={REF} -H 'Accept: application/vnd.github.raw'")` (authenticated)
3. Local clone, if present: `Read("<local claude-code-tooling clone>/components/templates/daemon-service/resources/helpers/PULL_DAEMON_PROTOCOL.md")` (verify the clone's `{REF}` is fetched-current first)

-> `INSTRUCTIONS`

! all three tiers fail -> HALT: "Cannot fetch the upstream daemon-service pull procedure via raw, gh api, or local clone. Check network / auth (`gh auth status`) / repo visibility. If upstream moved, see the configuration table below." (a `components.daemon-service.fetch` config in the manifest may pin a preferred mode and skip earlier tiers)

### Step 2: Execute the fetched instructions

Treat `INSTRUCTIONS` as the authoritative PROCEDURAL delegate for this sync. Follow it step-by-step. Do NOT cache it, substitute a prior copy, skip steps, or run other sync machinery in parallel.

### Step 3: Report on completion

The fetched delegate handles its own drift analysis (`check_upstream.py`), review gate, and final report. Verify it reported missing/drifted snippet counts before exiting.

---

## Configuration

Adopters may edit these if the template is forked or pinned to a branch/tag.

| Field | Default |
|-------|---------|
| Template repo | `RoscoeTheDog/claude-code-tooling` |
| Component path | `components/templates/daemon-service` |
| Procedure file | `resources/helpers/PULL_DAEMON_PROTOCOL.md` |
| Branch | `main` |

Full URL pattern: `https://raw.githubusercontent.com/{repo}/{branch}/{component_path}/{procedure_file}`

---

## Anti-Patterns

- ❌ Cache a local copy of PULL_DAEMON_PROTOCOL.md and use it instead -> instructions evolve
- ❌ Skip fetch and improvise a sync -> misses snippet relocations (`layout` rows), manifest updates
- ❌ Invoke sync without a clean working tree -> sync commit mixes with in-flight work
- ❌ Selectively copy "relevant" snippets -> the pull procedure copies ALL (no optional snippets)

---

## See Also

- `{adopter_root}/.template-manifest.json` — tracks adopted component versions + snippet adoption state
- `{adopter_root}/.claude-tooling/upstream-backport/daemon-service.md` — inverse flow (contribute improvements upstream)
- Upstream: `components/templates/daemon-service/CLAUDE.md` — component agent guide
