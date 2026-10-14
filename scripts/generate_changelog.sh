#!/usr/bin/env bash
# [TEMPLATE:FILE id=01KR6NJHC8CWN3XQPC7NMRJNSE]
#
# generate_changelog.sh — Populate CHANGELOG.md from conventional commits at release time.
#
# Usage:
#   ./scripts/generate_changelog.sh <new_version>
#
# Behavior:
# - Finds commits since last git tag (or from start of history if no tags)
# - Parses conventional-commit prefixes: feat, fix, breaking, perf
# - Skips: docs, chore, refactor, test, build, ci (kept in git log only)
# - Updates CHANGELOG.md:
#     * [Unreleased] -> [<new_version>] - <date>
#     * Groups entries under Added / Changed / Fixed (per Keep a Changelog v1.1.0)
#     * Prepends a new empty [Unreleased] section at top
#
# Intended invocation: run before `git tag` to populate the entry.
# URDS v1.1 Rule Q6: agents do NOT auto-append during routine commits; this is tag-time only.

set -euo pipefail

CHANGELOG_PATH="CHANGELOG.md"

if [[ ! -f "$CHANGELOG_PATH" ]]; then
    echo "error: $CHANGELOG_PATH not found. Run in repo root where CHANGELOG.md lives." >&2
    exit 1
fi

if [[ $# -ne 1 ]]; then
    echo "usage: $0 <new_version>" >&2
    echo "  e.g. $0 1.2.0" >&2
    exit 1
fi

NEW_VERSION="$1"
DATE=$(date -u +%Y-%m-%d)

# Find last tag; if none, use root commit.
LAST_TAG=$(git describe --tags --abbrev=0 2>/dev/null || echo "")

if [[ -n "$LAST_TAG" ]]; then
    RANGE="${LAST_TAG}..HEAD"
else
    RANGE="HEAD"
fi

# Collect commits.
COMMITS=$(git log --pretty=format:'%s|%h' "$RANGE" 2>/dev/null || true)

if [[ -z "$COMMITS" ]]; then
    echo "no commits found in range $RANGE; nothing to add."
    exit 0
fi

ADDED=""
CHANGED=""
FIXED=""
SECURITY=""
DEPRECATED=""
REMOVED=""

while IFS='|' read -r SUBJECT SHA; do
    [[ -z "$SUBJECT" ]] && continue
    case "$SUBJECT" in
        feat:*|feat\(*\):*)     ADDED="${ADDED}- ${SUBJECT#*: } (\`${SHA}\`)
"  ;;
        fix:*|fix\(*\):*)       FIXED="${FIXED}- ${SUBJECT#*: } (\`${SHA}\`)
"  ;;
        perf:*|perf\(*\):*)     CHANGED="${CHANGED}- perf: ${SUBJECT#*: } (\`${SHA}\`)
"  ;;
        breaking:*|breaking\(*\):*)  CHANGED="${CHANGED}- **BREAKING**: ${SUBJECT#*: } (\`${SHA}\`)
"  ;;
        security:*|security\(*\):*)  SECURITY="${SECURITY}- ${SUBJECT#*: } (\`${SHA}\`)
"  ;;
        deprecate:*|deprecate\(*\):*)  DEPRECATED="${DEPRECATED}- ${SUBJECT#*: } (\`${SHA}\`)
"  ;;
        remove:*|remove\(*\):*)        REMOVED="${REMOVED}- ${SUBJECT#*: } (\`${SHA}\`)
"  ;;
        # docs/chore/refactor/test/build/ci: skip
    esac
done <<<"$COMMITS"

ENTRY="## [${NEW_VERSION}] - ${DATE}
"
[[ -n "$ADDED" ]]      && ENTRY="${ENTRY}
### Added
${ADDED}"
[[ -n "$CHANGED" ]]    && ENTRY="${ENTRY}
### Changed
${CHANGED}"
[[ -n "$DEPRECATED" ]] && ENTRY="${ENTRY}
### Deprecated
${DEPRECATED}"
[[ -n "$REMOVED" ]]    && ENTRY="${ENTRY}
### Removed
${REMOVED}"
[[ -n "$FIXED" ]]      && ENTRY="${ENTRY}
### Fixed
${FIXED}"
[[ -n "$SECURITY" ]]   && ENTRY="${ENTRY}
### Security
${SECURITY}"

# Insert new entry: replace [Unreleased] with the new version's entry, then prepend fresh [Unreleased]
python3 - "$CHANGELOG_PATH" <<PY
import sys
path = sys.argv[1]
new_entry = """$ENTRY"""

with open(path) as f:
    content = f.read()

unreleased_marker = "## [Unreleased]"
if unreleased_marker not in content:
    print("error: [Unreleased] section not found in CHANGELOG.md", file=sys.stderr)
    sys.exit(1)

# Replace the existing Unreleased header with a new one that retains a fresh empty Unreleased + the new versioned entry
replacement = f"{unreleased_marker}\n\n{new_entry}"
content = content.replace(unreleased_marker, replacement, 1)

with open(path, 'w') as f:
    f.write(content)

print(f"CHANGELOG.md updated with [${'$NEW_VERSION'}] entry.")
PY

echo ""
echo "CHANGELOG.md updated. Review with:"
echo "  git diff CHANGELOG.md"
echo ""
echo "Then stage, commit, and tag:"
echo "  git add CHANGELOG.md"
echo "  git commit -m 'chore(release): CHANGELOG for v${NEW_VERSION}'"
echo "  git tag v${NEW_VERSION}"
echo "  git push && git push --tags"
