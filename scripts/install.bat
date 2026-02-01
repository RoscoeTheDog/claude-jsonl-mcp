@echo off
REM Claude JSONL MCP - Windows Installation Script
REM One-command installation: Python check/install, package setup, service registration

echo [START] Claude JSONL MCP Installation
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

REM Step 2: Check if Python is installed
echo [INFO] Checking for Python installation...
where python >nul 2>&1
if %errorlevel% neq 0 (
    echo [WARN] Python not found. Installing Python 3.12 via winget...
    winget install Python.Python.3.12
    if %errorlevel% neq 0 (
        echo [ERROR] Failed to install Python. Please install Python manually from python.org
        pause
        exit /b 1
    )
    echo [OK] Python installed successfully
) else (
    echo [OK] Python is already installed
)
echo.

REM Step 3: Install claude-jsonl-mcp package
echo [INFO] Installing claude-jsonl-mcp package...
pip install claude-jsonl-mcp
if %errorlevel% neq 0 (
    echo [ERROR] Failed to install package
    pause
    exit /b 1
)
echo [OK] Package installed successfully
echo.

REM Step 4: Initialize configuration
echo [INFO] Initializing configuration...
claude-jsonl-mcp config init
if %errorlevel% neq 0 (
    echo [ERROR] Failed to initialize configuration
    pause
    exit /b 1
)
echo [OK] Configuration initialized
echo.

REM Step 5: Register Windows service
echo [INFO] Registering Windows service...
claude-jsonl-mcp bootstrap install
if %errorlevel% neq 0 (
    echo [ERROR] Failed to register service
    pause
    exit /b 1
)
echo [OK] Service registered successfully
echo.

REM Step 6: Start the daemon
echo [INFO] Starting daemon service...
claude-jsonl-mcp bootstrap start
if %errorlevel% neq 0 (
    echo [ERROR] Failed to start service
    pause
    exit /b 1
)
echo [OK] Service started successfully
echo.

echo [SUCCESS] Installation complete!
echo The claude-jsonl-mcp daemon is now running as a Windows service.
echo.
pause
