#!/usr/bin/env bash
# Test MCP server connectivity and status
# Run this script or double-click in a file manager (if supported)

set -e

echo "========================================"
echo " claude-jsonl-mcp - Server Test"
echo "========================================"
echo

# Determine install location based on OS
if [[ "$OSTYPE" == "msys"* ]] || [[ "$OSTYPE" == "cygwin"* ]] || [[ "$OSTYPE" == "win32"* ]]; then
    # Windows (Git Bash, MSYS2, Cygwin)
    VENV_DIR="$LOCALAPPDATA/claude-jsonl-mcp/venv"
    PYTHON="$VENV_DIR/Scripts/python.exe"
elif [[ "$OSTYPE" == "darwin"* ]]; then
    # macOS
    VENV_DIR="$HOME/Library/Application Support/claude-jsonl-mcp/venv"
    PYTHON="$VENV_DIR/bin/python"
else
    # Linux
    VENV_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/claude-jsonl-mcp/venv"
    PYTHON="$VENV_DIR/bin/python"
fi

if [[ ! -f "$PYTHON" ]]; then
    echo "[ERROR] Python not found at: $PYTHON"
    echo
    echo "The MCP server does not appear to be installed."
    echo "Please run setup.sh first."
    exit 1
fi

# Get the directory where this script is located
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TEST_SCRIPT="$SCRIPT_DIR/test_server.py"

if [[ ! -f "$TEST_SCRIPT" ]]; then
    echo "[ERROR] Test script not found at: $TEST_SCRIPT"
    exit 1
fi

echo "Running server tests..."
echo

# Use longer log-age default (30 min) for standalone test
# Add --retries 3 default unless caller already specified --retries
if echo "$@" | grep -q "\-\-retries"; then
    "$PYTHON" "$TEST_SCRIPT" --log-age 30 "$@"
else
    "$PYTHON" "$TEST_SCRIPT" --retries 3 --log-age 30 "$@"
fi
EXIT_CODE=$?

echo
echo "========================================"
read -rp "Press Enter to close..."
exit $EXIT_CODE
