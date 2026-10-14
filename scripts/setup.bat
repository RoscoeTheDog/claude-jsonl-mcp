@echo off
setlocal enabledelayedexpansion

:: ============================================
::   claude-jsonl-mcp Setup
:: ============================================
:: Shared setup launcher -- ONE realization for every interpreted language
:: adapter. Invokes the installer menu, which loops until Quit; each action
:: returns to it.
::
:: This file is language-agnostic. The placeholders below are the only
:: adapter-bound surface; everything else -- elevation, working-directory
:: repair, argument pass-through, exit-code propagation -- is OS-bound and
:: identical for every adapter. See the adapter wiring table in the component
:: CLAUDE.md for each adapter's values.
::
:: Placeholders:
::   claude-jsonl-mcp             Lowercase-hyphenated app name (e.g. my-mcp-server)
::   Python         Human name of the runtime, for error text (e.g. Python)
::   python3 python   Executables to probe, in PREFERENCE ORDER (first match wins)
::   https://python.org  Where to obtain the runtime when it is absent
::   --version          Argument that prints the runtime version (e.g. --version)
::   -m installer           Payload invocation, appended after the runtime exe
::
:: NOT elevation-parameterized on purpose: elevation is a Windows concern, not
:: an adapter concern, so it is hard-coded here and absent from setup.sh -- the
:: POSIX half has never elevated. Compiled adapters do not use this launcher at
:: all (they request privilege through an embedded manifest); their adoption
:: profile excludes this concept.

:: Launcher version (this file only; the installer payload and the package
:: being installed render their own versions in the menu banner)
set "SETUP_LAUNCHER_VERSION=2.0.1"
echo ============================================
echo   claude-jsonl-mcp Setup launcher v%SETUP_LAUNCHER_VERSION%
echo ============================================

:: Check admin privileges.
:: This MUST precede the `cd` below and must not be reordered: Start-Process
:: launches the elevated process with its working directory set to System32,
:: so the cd repairs the CWD *after* re-entry, never before it.
::
:: The inner branch of the elevation block is not cosmetic. Forwarding %*
:: unconditionally breaks the commonest path of all -- no arguments, i.e.
:: double-clicking -- because -ArgumentList rejects an empty string ("The
:: argument is null or empty"). Not forwarding at all silently drops the
:: requested action: `setup.bat install` run unelevated re-launches into the
:: interactive menu instead. -NoProfile keeps a user's PowerShell profile out
:: of the elevation path. The test is %~1, not %*: a quoted argument inside the
:: comparison (`setup.bat "a b"`) is a batch syntax error that aborts the
:: launcher before it can elevate. The first argument with its quotes stripped
:: is empty exactly when %* is, and parses for every argument shape.
::
:: These comments stay OUTSIDE every parenthesised block. Inside a block cmd
:: does not read `::` as a comment: a `)` in one closes the block early and the
:: whole file fails to parse ("... was unexpected at this time.", exit 255).
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting administrator privileges...
    if "%~1"=="" (
        powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    ) else (
        powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '%*' -Verb RunAs"
    )
    exit /b
)

:: Find the runtime. First match wins, so python3 python is ordered by
:: preference. (The python-only reference used two unconditional `where` calls,
:: which made the LAST match win by accident; ordering is explicit here.)
set "RUNTIME_EXE="
for %%c in (python3 python) do (
    if not defined RUNTIME_EXE (
        where %%c >nul 2>&1 && set "RUNTIME_EXE=%%c"
    )
)

if not defined RUNTIME_EXE (
    echo [ERROR] Python not found in PATH
    echo Please install Python from https://python.org
    echo.
    echo ========================================
    echo Press any key to close...
    echo ========================================
    pause >nul
    exit /b 1
)

:: Show the runtime version. The whole line is echoed rather than a parsed
:: token: runtimes disagree on format (`Python 3.11.0` vs `v22.1.0`), and the
:: reference's token-2 parse silently assumed Python's. This matches setup.sh.
for /f "tokens=*" %%v in ('"!RUNTIME_EXE!" --version 2^>^&1') do set "RUNTIME_VERSION=%%v"
echo Found !RUNTIME_VERSION!

:: cd to this script's directory so the payload resolves its siblings.
cd /d "%~dp0"
"!RUNTIME_EXE!" -m installer %*
exit /b %errorlevel%
