#!/usr/bin/env bash
# [TEMPLATE:FILE id=01KR6NJHC7RD30QMFP4WGWBWSK]
#
# bump_version.sh — Bump root VERSION + primary language manifest in lockstep.
#
# Usage: ./scripts/bump_version.sh <major|minor|patch|X.Y.Z>
#
# Behavior:
# - Reads current version from ./VERSION
# - Computes new version per argument (bump type or explicit version)
# - Writes new version to ./VERSION
# - Detects primary language adapter from .template-manifest.json (first in adapters list)
# - Updates the primary manifest's version field accordingly
# - Leaves you with staged changes; you review and commit
#
# URDS v1.1 Rule Q5: root VERSION is canonical; validate_urds.py enforces match.

set -euo pipefail

MANIFEST_PATH=".template-manifest.json"
VERSION_FILE="VERSION"

if [[ ! -f "$VERSION_FILE" ]]; then
    echo "error: $VERSION_FILE not found. Are you at the repo root?" >&2
    exit 1
fi

CURRENT=$(tr -d '[:space:]' < "$VERSION_FILE")

if [[ $# -ne 1 ]]; then
    echo "usage: $0 <major|minor|patch|X.Y.Z>" >&2
    echo "current version: $CURRENT" >&2
    exit 1
fi

ARG="$1"

# Parse current SemVer
IFS='.' read -r MAJOR MINOR PATCH <<<"$CURRENT"

case "$ARG" in
    major)  NEW="$((MAJOR + 1)).0.0" ;;
    minor)  NEW="${MAJOR}.$((MINOR + 1)).0" ;;
    patch)  NEW="${MAJOR}.${MINOR}.$((PATCH + 1))" ;;
    [0-9]*.[0-9]*.[0-9]*)  NEW="$ARG" ;;
    *)  echo "error: argument must be 'major', 'minor', 'patch', or explicit X.Y.Z" >&2; exit 1 ;;
esac

echo "bump: $CURRENT -> $NEW"
echo "$NEW" > "$VERSION_FILE"

# Update primary language manifest if manifest exists
if [[ -f "$MANIFEST_PATH" ]]; then
    PRIMARY_ADAPTER=$(python3 -c "import json; m=json.load(open('$MANIFEST_PATH')); print(m['components']['claude-scaffold']['adapters'][0])" 2>/dev/null || echo "")

    case "$PRIMARY_ADAPTER" in
        python)
            # pyproject.toml
            if [[ -f "pyproject.toml" ]]; then
                # Match version = "X.Y.Z" in [project] or [tool.poetry]
                # Use Python to avoid sed TOML quirks
                python3 -c "
import re, sys
p = open('pyproject.toml').read()
p = re.sub(r'^version\s*=\s*\"[^\"]+\"', 'version = \"$NEW\"', p, count=1, flags=re.MULTILINE)
open('pyproject.toml', 'w').write(p)
"
                echo "  updated pyproject.toml"
            fi
            ;;
        javascript|typescript)
            if [[ -f "package.json" ]]; then
                python3 -c "
import json
p = json.load(open('package.json'))
p['version'] = '$NEW'
open('package.json', 'w').write(json.dumps(p, indent=2) + '\n')
"
                echo "  updated package.json"
            fi
            ;;
        rust)
            if [[ -f "Cargo.toml" ]]; then
                python3 -c "
import re
p = open('Cargo.toml').read()
p = re.sub(r'^version\s*=\s*\"[^\"]+\"', 'version = \"$NEW\"', p, count=1, flags=re.MULTILINE)
open('Cargo.toml', 'w').write(p)
"
                echo "  updated Cargo.toml"
            fi
            ;;
        go)
            # Go modules don't have a version field; version is the git tag.
            echo "  go: version tracked via git tags; no manifest update"
            ;;
        ruby)
            if [[ -f "lib/${PACKAGE_NAME:-}/version.rb" ]]; then
                python3 -c "
import re, os
f = 'lib/${PACKAGE_NAME:-}/version.rb'
p = open(f).read()
p = re.sub(r'VERSION\s*=\s*[\"\\']([^\"\\']+)[\"\\']', f'VERSION = \"$NEW\"', p)
open(f, 'w').write(p)
"
                echo "  updated version.rb"
            fi
            ;;
        php)
            if [[ -f "composer.json" ]]; then
                python3 -c "
import json
p = json.load(open('composer.json'))
p['version'] = '$NEW'
open('composer.json', 'w').write(json.dumps(p, indent=4) + '\n')
"
                echo "  updated composer.json"
            fi
            ;;
        c|cpp|java|csharp)
            # These adapters use CMake / Gradle / Maven / .csproj which vary widely.
            # bump_version.sh does NOT auto-update these; user handles manually.
            echo "  $PRIMARY_ADAPTER: auto-update not supported (CMake/Gradle/Maven/csproj vary); update manually"
            ;;
        *)
            echo "  warning: unknown primary adapter '$PRIMARY_ADAPTER'; only VERSION updated"
            ;;
    esac
fi

# Stage changes for user review
git add "$VERSION_FILE" 2>/dev/null || true
[[ -f pyproject.toml ]] && git add pyproject.toml 2>/dev/null || true
[[ -f package.json ]] && git add package.json 2>/dev/null || true
[[ -f Cargo.toml ]] && git add Cargo.toml 2>/dev/null || true
[[ -f composer.json ]] && git add composer.json 2>/dev/null || true

echo ""
echo "Staged for commit. Review with:"
echo "  git diff --cached"
echo ""
echo "Commit when ready:"
echo "  git commit -m 'chore(release): bump version to $NEW'"
