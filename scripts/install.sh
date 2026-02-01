#!/bin/bash
# Claude JSONL MCP - macOS/Linux Installation Script
# One-command installation: Python check, package setup, service registration

set -e  # Exit on error

echo "[START] Claude JSONL MCP Installation"
echo ""

# Step 1: Check if Python 3 is installed
echo "[INFO] Checking for Python 3 installation..."
if ! command -v python3 &> /dev/null; then
    echo "[ERROR] Python 3 not found. Please install Python 3 manually:"
    echo "  - macOS: brew install python3"
    echo "  - Ubuntu/Debian: sudo apt-get install python3 python3-pip"
    echo "  - Fedora/RHEL: sudo dnf install python3 python3-pip"
    exit 1
fi
echo "[OK] Python 3 is installed"
echo ""

# Step 2: Install claude-jsonl-mcp package
echo "[INFO] Installing claude-jsonl-mcp package..."
pip3 install --user claude-jsonl-mcp
echo "[OK] Package installed successfully"
echo ""

# Step 3: Initialize configuration
echo "[INFO] Initializing configuration..."
claude-jsonl-mcp config init || python3 -m claude_jsonl_mcp config init
echo "[OK] Configuration initialized"
echo ""

# Step 4: Register system service
echo "[INFO] Registering system service..."
claude-jsonl-mcp bootstrap install || python3 -m claude_jsonl_mcp bootstrap install
echo "[OK] Service registered successfully"
echo ""

# Step 5: Start the daemon
echo "[INFO] Starting daemon service..."
claude-jsonl-mcp bootstrap start || python3 -m claude_jsonl_mcp bootstrap start
echo "[OK] Service started successfully"
echo ""

echo "[SUCCESS] Installation complete!"
echo "The claude-jsonl-mcp daemon is now running as a system service."
echo ""
