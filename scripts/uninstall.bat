@echo off
REM Claude JSONL MCP - Windows Uninstallation Script
REM Stops and removes the Windows service, optionally removes the package

echo [START] Claude JSONL MCP Uninstallation
echo.

REM Step 1: Check for administrator privileges
echo [INFO] Checking administrator privileges...
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo [WARN] Not running as administrator. Attempting to elevate...
    powershell -Command "Start-Process '%~f0' -Verb RunAs"
    exit /b
)
echo [OK] Running with administrator privileges
echo.

REM Step 2: Stop the service
echo [INFO] Stopping daemon service...
claude-jsonl-mcp bootstrap stop
if %errorlevel% neq 0 (
    echo [WARN] Failed to stop service (may not be running)
) else (
    echo [OK] Service stopped successfully
)
echo.

REM Step 3: Uninstall the service
echo [INFO] Uninstalling Windows service...
claude-jsonl-mcp bootstrap uninstall
if %errorlevel% neq 0 (
    echo [WARN] Failed to uninstall service (may already be removed)
) else (
    echo [OK] Service uninstalled successfully
)
echo.

REM Step 4: Optionally uninstall the package
echo [INFO] Uninstalling claude-jsonl-mcp package...
pip uninstall -y claude-jsonl-mcp
if %errorlevel% neq 0 (
    echo [WARN] Failed to uninstall package
) else (
    echo [OK] Package uninstalled successfully
)
echo.

echo [SUCCESS] Uninstallation complete!
echo The claude-jsonl-mcp daemon has been removed from your system.
echo.
pause
