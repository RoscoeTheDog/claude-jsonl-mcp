---
id: "14"
title: "Create installation scripts"
type: feature
status: queued
depends_on: ["13"]
acceptance_criteria:
  - "AC-14.1: scripts/install.bat created for Windows"
  - "AC-14.2: scripts/install.sh created for macOS/Linux"
  - "AC-14.3: scripts/uninstall.bat created for Windows"
  - "AC-14.4: install.bat checks for admin privileges"
  - "AC-14.5: install.bat installs Python via winget if missing"
  - "AC-14.6: Scripts pip install the package"
  - "AC-14.7: Scripts run config init and bootstrap install"
  - "AC-14.8: Scripts start the daemon service"
---

## Description

Create one-command installation scripts for all platforms. These scripts handle Python installation, package installation, config generation, and service registration.

## Implementation Notes

**scripts/install.bat:**
```batch
@echo off
setlocal

:: Check admin
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting admin privileges...
    powershell -Command "Start-Process '%~f0' -Verb RunAs"
    exit /b
)

:: Check Python
where python >nul 2>&1
if %errorlevel% neq 0 (
    echo Installing Python via winget...
    winget install Python.Python.3.12
)

:: Install package
pip install claude-jsonl-mcp

:: Initialize config
claude-jsonl-mcp config init

:: Install and start service
claude-jsonl-mcp bootstrap install
claude-jsonl-mcp bootstrap start

echo Installation complete!
pause
```

**scripts/install.sh:**
```bash
#!/bin/bash
set -e

# Check Python
if ! command -v python3 &> /dev/null; then
    echo "Python 3 required. Install via your package manager."
    exit 1
fi

# Install package
pip3 install --user claude-jsonl-mcp

# Initialize config
claude-jsonl-mcp config init

# Install and start service
claude-jsonl-mcp bootstrap install
claude-jsonl-mcp bootstrap start

echo "Installation complete!"
```

## Verification

```bash
# Windows (admin PowerShell)
.\scripts\install.bat

# macOS/Linux
chmod +x scripts/install.sh
./scripts/install.sh
```
