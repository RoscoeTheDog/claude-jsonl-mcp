@echo off
REM Test MCP server connectivity and status
REM Double-click this file or run from command prompt

setlocal EnableDelayedExpansion

echo ========================================
echo  claude-jsonl-mcp - Server Test
echo ========================================
echo.

REM Find Python in the installed venv
set "VENV_DIR=%LOCALAPPDATA%\claude-jsonl-mcp\venv"
set "PYTHON=%VENV_DIR%\Scripts\python.exe"

if not exist "%PYTHON%" (
    echo [ERROR] Python not found at: %PYTHON%
    echo.
    echo The MCP server does not appear to be installed.
    echo Please run setup.bat first.
    goto :end
)

REM Get the directory where this script is located
set "SCRIPT_DIR=%~dp0"
set "TEST_SCRIPT=%SCRIPT_DIR%test_server.py"

if not exist "%TEST_SCRIPT%" (
    echo [ERROR] Test script not found at: %TEST_SCRIPT%
    goto :end
)

echo Running server tests...
echo.

REM Use longer log-age default (30 min) for standalone test
REM Add --retries 3 default unless caller already specified --retries
echo %* | findstr /i "retries" >nul
if errorlevel 1 (
    "%PYTHON%" "%TEST_SCRIPT%" --retries 3 --log-age 30 %*
) else (
    "%PYTHON%" "%TEST_SCRIPT%" --log-age 30 %*
)

:end
echo.
echo ========================================
echo Press any key to close...
echo ========================================
pause >nul
