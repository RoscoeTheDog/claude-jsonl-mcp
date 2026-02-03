@echo off
setlocal enabledelayedexpansion

:: ============================================
::   Claude JSONL MCP Installer
:: ============================================
:: Substituted values: APP_NAME=Claude JSONL MCP, APPNAME=CLAUDE_JSONL_MCP, appname=claude-jsonl-mcp, PACKAGE_NAME=claude_jsonl_mcp, PORT=8422
::
:: This script:
::   1. Checks for admin (elevates if needed)
::   2. Locates the project source (relative to scripts/ or user-specified)
::   3. Sets up system-wide Python+uv (C:\ProgramData\Claude JSONL MCP\)
::   4. Creates per-user venv (%LOCALAPPDATA%\Claude JSONL MCP\venv\)
::   5. Installs package from local source via uv (fallback to pip)
::   6. Generates default config
::   7. Installs Windows Service
::   8. Starts daemon
::   9. Prints status and usage
::
:: Architecture:
::   SYSTEM-WIDE (shared, read-only after install):
::     C:\ProgramData\Claude JSONL MCP\python\    - Embedded Python 3.12
::     C:\ProgramData\Claude JSONL MCP\uv\        - uv package manager
::
::   PER-USER (each user's data):
::     %LOCALAPPDATA%\Claude JSONL MCP\venv\      - User virtual environment
::     %LOCALAPPDATA%\Claude JSONL MCP\config\    - User config
::     %LOCALAPPDATA%\Claude JSONL MCP\logs\      - User logs
::     %LOCALAPPDATA%\Claude JSONL MCP\data\      - User data

echo ============================================
echo   Claude JSONL MCP Installer
echo ============================================
echo.

:: Check for admin privileges
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting administrator privileges...
    powershell -Command "Start-Process '%~f0' -Verb RunAs"
    exit /b
)

echo [OK] Running with administrator privileges
echo.

:: ============================================
:: Locate Project Source
:: ============================================
:: The installer expects to be run from {project_root}/scripts/
:: It will look for pyproject.toml in the parent directory

set "SCRIPT_DIR=%~dp0"
:: Remove trailing backslash for proper path joining
if "!SCRIPT_DIR:~-1!"=="\" set "SCRIPT_DIR=!SCRIPT_DIR:~0,-1!"

:: Check parent directory (project root)
set "PROJECT_ROOT=!SCRIPT_DIR!\.."
pushd "!PROJECT_ROOT!" >nul
set "PROJECT_ROOT=!CD!"
popd >nul

echo Locating project source...

:: Check if pyproject.toml exists in project root
if exist "!PROJECT_ROOT!\pyproject.toml" (
    echo [OK] Found project at: !PROJECT_ROOT!
    set "SOURCE_PATH=!PROJECT_ROOT!"
) else (
    echo [!] Could not find pyproject.toml in !PROJECT_ROOT!
    echo.
    echo This installer expects to be located in {project_root}/scripts/
    echo.
    echo Options:
    echo   1. Enter custom path to project root
    echo   2. Exit and move installer to correct location
    echo.
    set /p CUSTOM_PATH="Enter project root path (or press Enter to exit): "
    if "!CUSTOM_PATH!"=="" (
        echo.
        echo Installation cancelled.
        pause
        exit /b 1
    )
    :: Validate custom path
    if exist "!CUSTOM_PATH!\pyproject.toml" (
        echo [OK] Found project at: !CUSTOM_PATH!
        set "SOURCE_PATH=!CUSTOM_PATH!"
    ) else (
        echo [ERROR] pyproject.toml not found at: !CUSTOM_PATH!
        echo Please ensure the path points to a valid Python project root.
        pause
        exit /b 1
    )
)
echo.

:: ============================================
:: System-Wide Locations
:: ============================================
set "SHARED_DIR=%PROGRAMDATA%\Claude JSONL MCP"
set "SHARED_PYTHON=%SHARED_DIR%\python"
set "SHARED_UV=%SHARED_DIR%\uv"
set "SHARED_UV_EXE=%SHARED_UV%\uv.exe"

:: Per-User Locations
set "USER_DIR=%LOCALAPPDATA%\Claude JSONL MCP"
set "USER_VENV=%USER_DIR%\venv"
set "CONFIG_DIR=%USER_DIR%\config"
set "LOGS_DIR=%USER_DIR%\logs"
set "DATA_DIR=%USER_DIR%\data"

:: Legacy location (for bundle mode compatibility)
set "INSTALL_DIR=%LOCALAPPDATA%\Programs\Claude JSONL MCP"

:: ============================================
:: Check for Bundle Mode
:: ============================================
:: Bundle mode: installer has python/ and uv/ subdirectories
if exist "%~dp0python\python.exe" (
    set "BUNDLE_MODE=1"
    echo [OK] Bundle mode detected
) else (
    set "BUNDLE_MODE=0"
    echo [OK] Standalone mode ^(will download dependencies^)
)
echo.

:: ============================================
:: Setup System-Wide Python (Bundle Mode)
:: ============================================
if "!BUNDLE_MODE!"=="1" (
    echo Setting up system-wide Python...

    :: Copy embedded Python to system location
    if not exist "!SHARED_PYTHON!\python.exe" (
        echo Copying Python to !SHARED_PYTHON!...
        if not exist "!SHARED_DIR!" mkdir "!SHARED_DIR!"
        xcopy /E /I /Y "%~dp0python" "!SHARED_PYTHON!" >nul
        if %errorlevel% neq 0 (
            echo [ERROR] Failed to copy Python
            pause
            exit /b 1
        )
    )
    echo [OK] System Python: !SHARED_PYTHON!\python.exe
    set "PYTHON_EXE=!SHARED_PYTHON!\python.exe"

    :: Copy uv to system location
    if exist "%~dp0uv\uv.exe" (
        if not exist "!SHARED_UV_EXE!" (
            echo Copying uv to !SHARED_UV!...
            if not exist "!SHARED_UV!" mkdir "!SHARED_UV!"
            xcopy /E /I /Y "%~dp0uv" "!SHARED_UV!" >nul
        )
        echo [OK] System uv: !SHARED_UV_EXE!
    )
    echo.
)

:: ============================================
:: Check/Install Python (Standalone Mode)
:: ============================================
if "!BUNDLE_MODE!"=="0" (
    echo Checking Python installation...

    :: Check system-wide location first
    if exist "!SHARED_PYTHON!\python.exe" (
        set "PYTHON_EXE=!SHARED_PYTHON!\python.exe"
        echo [OK] Using system Python: !PYTHON_EXE!
    ) else (
        :: Fall back to PATH
        where python >nul 2>&1
        if %errorlevel% neq 0 (
            echo [!] Python not found in PATH
            echo.
            echo Options:
            echo   1. Install Python via winget
            echo   2. Exit and install Python manually
            echo.
            set /p INSTALL_PYTHON="Install Python via winget? [Y/n]: "
            if /i "!INSTALL_PYTHON!"=="n" (
                echo.
                echo Please install Python from https://python.org and re-run this installer.
                pause
                exit /b 1
            )
            echo.
            echo Installing Python 3.12...
            winget install Python.Python.3.12 --silent
            if %errorlevel% neq 0 (
                echo [ERROR] Failed to install Python
                pause
                exit /b 1
            )
            :: Refresh PATH
            set "PATH=%LOCALAPPDATA%\Programs\Python\Python312;%LOCALAPPDATA%\Programs\Python\Python312\Scripts;%PATH%"
        )

        :: Verify Python works
        python --version >nul 2>&1
        if %errorlevel% neq 0 (
            echo [ERROR] Python not working. Please check installation.
            pause
            exit /b 1
        )

        for /f "tokens=*" %%v in ('python --version') do echo [OK] %%v
        set "PYTHON_EXE=python"
    )
    echo.
)

:: ============================================
:: Install uv Package Manager
:: ============================================
echo Checking uv package manager...

:: Check if uv exists
set "UV_EXE="
if exist "!SHARED_UV_EXE!" (
    set "UV_EXE=!SHARED_UV_EXE!"
    echo [OK] Using system uv: !UV_EXE!
) else (
    :: Try to find uv in PATH
    where uv >nul 2>&1
    if %errorlevel% equ 0 (
        for /f "tokens=*" %%p in ('where uv') do set "UV_EXE=%%p"
        echo [OK] Using uv from PATH: !UV_EXE!
    ) else (
        :: Download uv
        echo Installing uv to !SHARED_UV!...
        if not exist "!SHARED_UV!" mkdir "!SHARED_UV!"

        :: Download uv using PowerShell
        powershell -Command "$ErrorActionPreference='Stop'; try { Invoke-WebRequest -Uri 'https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip' -OutFile '%TEMP%\uv.zip'; Expand-Archive -Path '%TEMP%\uv.zip' -DestinationPath '!SHARED_UV!' -Force; Remove-Item '%TEMP%\uv.zip' -Force } catch { exit 1 }"

        if exist "!SHARED_UV_EXE!" (
            set "UV_EXE=!SHARED_UV_EXE!"
            echo [OK] uv installed: !UV_EXE!
        ) else (
            echo [WARN] uv installation failed, falling back to pip
            set "UV_EXE="
        )
    )
)
echo.

:: ============================================
:: Create Per-User Directories
:: ============================================
echo Creating user directories...
if not exist "!USER_DIR!" mkdir "!USER_DIR!"
if not exist "!CONFIG_DIR!" mkdir "!CONFIG_DIR!"
if not exist "!LOGS_DIR!" mkdir "!LOGS_DIR!"
if not exist "!DATA_DIR!" mkdir "!DATA_DIR!"
echo [OK] Directories created
echo.

:: ============================================
:: Create Per-User Virtual Environment
:: ============================================
echo Setting up user virtual environment...

if not exist "!USER_VENV!\Scripts\python.exe" (
    if defined UV_EXE (
        echo Creating venv with uv...
        "!UV_EXE!" venv "!USER_VENV!" --python "!PYTHON_EXE!" --quiet
        if %errorlevel% neq 0 (
            echo [WARN] uv venv failed, trying Python venv...
            "!PYTHON_EXE!" -m venv "!USER_VENV!"
        )
    ) else (
        echo Creating venv with Python...
        "!PYTHON_EXE!" -m venv "!USER_VENV!"
    )

    if %errorlevel% neq 0 (
        echo [ERROR] Failed to create virtual environment
        pause
        exit /b 1
    )
    echo [OK] Virtual environment created
) else (
    echo [OK] Virtual environment already exists
)

set "USER_PYTHON=!USER_VENV!\Scripts\python.exe"
echo.

:: ============================================
:: Install Package from Local Source
:: ============================================
echo Installing Claude JSONL MCP from local source...
echo   Source: !SOURCE_PATH!

if defined UV_EXE (
    :: Install with uv (10-100x faster) in editable mode
    "!UV_EXE!" pip install -e "!SOURCE_PATH!" --quiet --python "!USER_PYTHON!"
    if %errorlevel% neq 0 (
        echo [WARN] uv install failed, trying pip...
        "!USER_PYTHON!" -m pip install --upgrade pip --quiet
        "!USER_PYTHON!" -m pip install -e "!SOURCE_PATH!" --quiet
    )
) else (
    :: Fallback to pip in editable mode
    "!USER_PYTHON!" -m pip install --upgrade pip --quiet
    "!USER_PYTHON!" -m pip install -e "!SOURCE_PATH!" --quiet
)

if %errorlevel% neq 0 (
    echo [ERROR] Failed to install claude_jsonl_mcp from !SOURCE_PATH!
    echo.
    echo Please ensure:
    echo   - pyproject.toml exists and is valid
    echo   - The project has a valid src/ layout
    pause
    exit /b 1
)
echo [OK] Package installed (editable mode)
echo.

:: ============================================
:: Ensure pywin32 for Windows Service
:: ============================================
echo Ensuring pywin32 for Windows Service...

if defined UV_EXE (
    "!UV_EXE!" pip install "pywin32>=306" --quiet --python "!USER_PYTHON!"
) else (
    "!USER_PYTHON!" -m pip install "pywin32>=306" --quiet
)

:: Run pywin32 post-install script
"!USER_PYTHON!" -m pywin32_postinstall -install -quiet >nul 2>&1
echo [OK] pywin32 configured
echo.

:: ============================================
:: Copy Files (Bundle Mode Only)
:: ============================================
if "!BUNDLE_MODE!"=="1" (
    echo Copying program files...
    if not exist "!INSTALL_DIR!" mkdir "!INSTALL_DIR!"
    xcopy /E /I /Y "%~dp0bin" "!INSTALL_DIR!\bin" >nul 2>&1
    copy /Y "%~dp0VERSION" "!INSTALL_DIR!\VERSION" >nul 2>&1
    echo [OK] Files copied to !INSTALL_DIR!
    echo.
)

:: ============================================
:: Generate Configuration
:: ============================================
echo Generating configuration...

set "CONFIG_FILE=!CONFIG_DIR!\config.json"
if not exist "!CONFIG_FILE!" (
    "!USER_PYTHON!" -m claude_jsonl_mcp config init --no-interactive
    if %errorlevel% neq 0 (
        echo [WARN] Config generation failed, using defaults
    ) else (
        echo [OK] Configuration created
    )
) else (
    echo [OK] Configuration already exists: !CONFIG_FILE!
)
echo.

:: ============================================
:: Install Windows Service
:: ============================================
echo Installing Windows Service...

:: Check if service already exists, uninstall first if so
"!USER_PYTHON!" -m claude_jsonl_mcp bootstrap status >nul 2>&1
if %errorlevel% equ 0 (
    echo [OK] Service already installed, updating...
    "!USER_PYTHON!" -m claude_jsonl_mcp bootstrap stop >nul 2>&1
    "!USER_PYTHON!" -m claude_jsonl_mcp bootstrap uninstall >nul 2>&1
    timeout /t 2 /nobreak >nul
)

"!USER_PYTHON!" -m claude_jsonl_mcp bootstrap install
if %errorlevel% neq 0 (
    echo [ERROR] Service installation failed
    echo.
    echo Try running manually:
    echo   "!USER_PYTHON!" -m claude_jsonl_mcp bootstrap install
    pause
    exit /b 1
)
echo [OK] Service installed
echo.

:: ============================================
:: Start Service
:: ============================================
echo Starting service...

"!USER_PYTHON!" -m claude_jsonl_mcp bootstrap start
if %errorlevel% neq 0 (
    echo [WARN] Service start failed
) else (
    echo [OK] Service started
)
echo.

:: ============================================
:: Enable Daemon
:: ============================================
echo Enabling MCP daemon...

"!USER_PYTHON!" -m claude_jsonl_mcp daemon start
if %errorlevel% neq 0 (
    echo [WARN] Daemon enable failed
) else (
    echo [OK] Daemon enabled
)
echo.

:: ============================================
:: Create System-Wide Version File
:: ============================================
if "!BUNDLE_MODE!"=="1" (
    if exist "%~dp0VERSION" (
        copy /Y "%~dp0VERSION" "!SHARED_DIR!\VERSION" >nul 2>&1
    )
)

:: ============================================
:: Configure Claude Code CLI
:: ============================================
echo Configuring Claude Code CLI...

"!USER_PYTHON!" "!SOURCE_PATH!\scripts\configure_claude_code.py" --venv "!USER_VENV!"
if %errorlevel% neq 0 (
    echo [WARN] Claude Code CLI configuration failed
    echo        Run manually: python scripts\configure_claude_code.py --venv "!USER_VENV!"
) else (
    echo [OK] Claude Code CLI configured
)
echo.

:: ============================================
:: Installation Complete
:: ============================================
echo ============================================
echo   Installation Complete!
echo ============================================
echo.
echo Locations:
echo   Source:        !SOURCE_PATH! (editable install)
echo   Shared Python: !SHARED_PYTHON!
echo   Shared uv:     !SHARED_UV!
echo   User Venv:     !USER_VENV!
echo   Config:        !CONFIG_FILE!
echo   Logs:          !LOGS_DIR!
echo.
echo Commands:
echo   claude-jsonl-mcp daemon status    - Check status
echo   claude-jsonl-mcp daemon logs -f   - View logs
echo   claude-jsonl-mcp daemon stop      - Stop daemon
echo   claude-jsonl-mcp daemon start     - Start daemon
echo.
echo Claude Code CLI:
echo   MCP server has been configured in ~/.claude.json
echo   Restart Claude Code to activate.
echo.
echo Manual configuration (if needed):
echo   python scripts\configure_claude_code.py --show    - Show config
echo   python scripts\configure_claude_code.py --remove  - Remove config
echo.
pause
