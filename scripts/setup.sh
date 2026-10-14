#!/bin/bash
# [TEMPLATE:FILE id=01M2P022ABQP88845BCN30A1Q9]
# ============================================
#   claude-jsonl-mcp Setup
# ============================================
# Shared setup launcher -- ONE realization for every interpreted language
# adapter. Invokes the installer menu, which loops until Quit; each action
# returns to it.
#
# This file is language-agnostic. The placeholders below are the only
# adapter-bound surface; everything else -- working-directory repair, argument
# pass-through, exit-code propagation -- is OS-bound and identical for every
# adapter. See the adapter wiring table in the component CLAUDE.md for each
# adapter's values.
#
# Placeholders:
#   claude-jsonl-mcp             Lowercase-hyphenated app name (e.g. my-mcp-server)
#   Python         Human name of the runtime, for error text (e.g. Python)
#   python3 python   Executables to probe, in PREFERENCE ORDER (first match wins)
#   https://python.org  Where to obtain the runtime when it is absent
#   --version          Argument that prints the runtime version (e.g. --version)
#   -m installer           Payload invocation, appended after the runtime exe
#
# NO PRIVILEGE ESCALATION HERE, deliberately. The python reference's setup.sh
# has never elevated, and that is not an oversight: on POSIX the service
# installers request privilege themselves at the point they need it. Elevation
# is a Windows-only step in this concept's contract, so it lives in setup.bat
# alone -- the contract is OS-asymmetric, not uniform.

# Launcher version (this file only; the installer payload and the package
# being installed render their own versions in the menu banner)
SETUP_LAUNCHER_VERSION="2.0.0"
echo "============================================"
echo "  claude-jsonl-mcp Setup launcher v${SETUP_LAUNCHER_VERSION}"
echo "============================================"

# Find the runtime. First match wins, so python3 python is ordered by
# preference.
RUNTIME_EXE=""
for candidate in python3 python; do
    if command -v "$candidate" &>/dev/null; then
        RUNTIME_EXE="$candidate"
        break
    fi
done

if [[ -z "$RUNTIME_EXE" ]]; then
    echo "[ERROR] Python not found in PATH"
    echo "Please install Python from https://python.org"
    read -rp "Press Enter to exit..."
    exit 1
fi

# Show the runtime version (whole line -- runtimes disagree on format)
RUNTIME_VERSION=$("$RUNTIME_EXE" --version 2>&1)
echo "Found $RUNTIME_VERSION"

# cd to this script's directory so the payload resolves its siblings.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"
# -m installer is deliberately unquoted: it may expand to several words
# (e.g. `-m installer`), and word-splitting is the intent here.
"$RUNTIME_EXE" -m installer "$@"
exit $?
