#!/bin/bash
# ============================================
#   Claude JSONL MCP Setup
# ============================================
# Unified installer/uninstaller script
# Calls installer.py which presents an interactive menu
# (menu loops until Quit; each action returns to it)

# Launcher version (this .sh only; installer.py and the package
# render their own versions in the menu banner)
SETUP_LAUNCHER_VERSION="1.1.0"
echo "============================================"
echo "  Claude JSONL MCP Setup launcher v${SETUP_LAUNCHER_VERSION}"
echo "============================================"

# Find Python
PYTHON_EXE=""
command -v python3 &>/dev/null && PYTHON_EXE="python3"
command -v python &>/dev/null && PYTHON_EXE="${PYTHON_EXE:-python}"

if [[ -z "$PYTHON_EXE" ]]; then
    echo "[ERROR] Python not found in PATH"
    echo "Please install Python 3.10+ first"
    read -rp "Press Enter to exit..."
    exit 1
fi

# Show Python version
PY_VERSION=$("$PYTHON_EXE" --version 2>&1)
echo "Found $PY_VERSION"

# Run Python installer (no args = interactive mode)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
"$PYTHON_EXE" "$SCRIPT_DIR/installer.py" "$@"
exit $?
