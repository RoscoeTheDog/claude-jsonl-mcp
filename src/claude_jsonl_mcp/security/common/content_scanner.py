# [TEMPLATE:FILE id=01KR6N6ET69V8X7GCF4JNMT0VC]
# [TEMPLATE:REDIRECT id=content_scanner v=1]
# CANONICAL: components/runtime/resources/claude-runtime/scripts/content_scanner.py
# REASON: Cross-cutting utility; canonical home is claude-runtime/scripts/.
#         Used by daemon-service template adopters AND by urds's
#         backport flow privacy gate. Centralized to prevent fork drift.
# WHEN-COPYING:
#   1. Resolve canonical path via claude-runtime install location.
#      Typical deployed path: ~/.claude/resources/claude-runtime/scripts/content_scanner.py
#      Local-clone path:      <claude-code-tooling>/components/runtime/resources/claude-runtime/scripts/content_scanner.py
#   2. Copy from CANONICAL, not from this shim. Apply standard placeholder
#      substitution if any (none currently -- content_scanner is stdlib-only).
#      STDLIB-ONLY IS A REQUIREMENT: the backport privacy gate runs the scanner
#      with the SYSTEM interpreter from the adopter root, no venv, before any
#      install step (PUSH_DAEMON_PROTOCOL STEP 2.5). An unsatisfiable import
#      there is caught as SCANNER_NOT_DEPLOYED and the gate downgrades to
#      "manual review required" -- a disabled gate, not a crash. Do not add a
#      dependency to your copy either.
#   3. Record canonical_source in .template-manifest.json adopted_files entry:
#        "src/PACKAGE_NAME/security/content_scanner.py": {
#          "canonical_source": "components/runtime/resources/claude-runtime/scripts/content_scanner.py",
#          "discovered_via": "claude-mcp/daemon-service",
#          "adopted_at": "<UTC ISO timestamp>"
#        }
# UPSTREAM-FETCH SEMANTICS:
#   - This shim is stable. Edits to canonical content (claude-runtime side)
#     do NOT modify this shim. check_upstream.py compares shim-to-shim.
#   - Adopters' content_scanner.py copies update via fetch sync from canonical;
#     daemon-service's role here is discovery + redirect, not distribution.
#   - Bump v= ONLY when CANONICAL path moves (breaking change for adopters
#     with cached canonical paths in their manifests).
# UPSTREAM-BACKPORT SEMANTICS:
#   - Adopter improvements to content_scanner.py backport to CANONICAL,
#     not to this shim. async-crud-mcp's fixes target
#     components/runtime/resources/claude-runtime/scripts/content_scanner.py.
# [TEMPLATE:END id=content_scanner]
