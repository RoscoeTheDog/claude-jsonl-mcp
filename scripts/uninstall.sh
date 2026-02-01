#!/bin/bash
# Claude JSONL MCP - macOS/Linux Uninstallation Script
# Stops and removes the system service, optionally removes the package

set -e  # Exit on error

echo "[START] Claude JSONL MCP Uninstallation"
echo ""

# Step 1: Stop the service
echo "[INFO] Stopping daemon service..."
if claude-jsonl-mcp bootstrap stop 2>/dev/null || python3 -m claude_jsonl_mcp bootstrap stop 2>/dev/null; then
    echo "[OK] Service stopped successfully"
else
    echo "[WARN] Failed to stop service (may not be running)"
fi
echo ""

# Step 2: Uninstall the service
echo "[INFO] Uninstalling system service..."
if claude-jsonl-mcp bootstrap uninstall 2>/dev/null || python3 -m claude_jsonl_mcp bootstrap uninstall 2>/dev/null; then
    echo "[OK] Service uninstalled successfully"
else
    echo "[WARN] Failed to uninstall service (may already be removed)"
fi
echo ""

# Step 3: Optionally uninstall the package
echo "[INFO] Uninstalling claude-jsonl-mcp package..."
if pip3 uninstall -y claude-jsonl-mcp 2>/dev/null; then
    echo "[OK] Package uninstalled successfully"
else
    echo "[WARN] Failed to uninstall package"
fi
echo ""

echo "[SUCCESS] Uninstallation complete!"
echo "The claude-jsonl-mcp daemon has been removed from your system."
echo ""
