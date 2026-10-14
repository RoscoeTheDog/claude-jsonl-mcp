#!/usr/bin/env bash
# [TEMPLATE:FILE id=01KR6N6EEE0VMZ7W4JC91ENYNA]
# Pre-commit hook: P13 static analysis gate (py_compile + ruff F-rules)
#
# Runs py_compile and ruff --select F on staged Python files ONLY.
# Blocks commit if syntax errors or undefined names (F821) are found.
#
# Install:
#   ln -sf ../../scripts/pre-commit-lint.sh .git/hooks/pre-commit
#   # or on Windows:
#   cp scripts/pre-commit-lint.sh .git/hooks/pre-commit
#
# Skip (emergency only):
#   git commit --no-verify
#
# Requires: ruff installed in the project venv (.venv/)

set -e

# Find staged .py files (excludes deleted files)
STAGED=$(git diff --cached --name-only --diff-filter=ACM -- '*.py')

if [ -z "$STAGED" ]; then
    exit 0
fi

# Detect venv python
if [ -f ".venv/Scripts/python.exe" ]; then
    PY=".venv/Scripts/python.exe"
elif [ -f ".venv/bin/python" ]; then
    PY=".venv/bin/python"
else
    PY="python"
fi

ERRORS=0

# Phase 1: py_compile (syntax check, stdlib-only)
echo "[pre-commit] Phase 1: py_compile on $(echo "$STAGED" | wc -w | tr -d ' ') staged .py files"
for f in $STAGED; do
    if ! "$PY" -m py_compile "$f" 2>&1; then
        ERRORS=$((ERRORS + 1))
    fi
done

if [ $ERRORS -gt 0 ]; then
    echo "[pre-commit] BLOCKED: $ERRORS syntax error(s). Fix before committing."
    exit 1
fi

# Phase 2: ruff F-rules (undefined names, unused imports, etc.)
if "$PY" -m ruff --version >/dev/null 2>&1; then
    echo "[pre-commit] Phase 2: ruff --select F on staged files"
    # Feed staged files directly to ruff
    if ! echo "$STAGED" | xargs "$PY" -m ruff check --select F 2>&1; then
        echo "[pre-commit] BLOCKED: ruff found issues. Fix before committing."
        exit 1
    fi
    echo "[pre-commit] ruff clean"
else
    echo "[pre-commit] WARNING: ruff not installed in venv, skipping Phase 2"
    echo "[pre-commit] Install with: $PY -m pip install ruff"
fi

echo "[pre-commit] All checks passed"
exit 0
