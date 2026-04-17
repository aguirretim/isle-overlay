@echo off
rem ============================================================
rem  Isle Overlay — Windows one-click launcher
rem
rem  First run:  creates .venv, installs deps, starts the app.
rem  Subsequent runs:  reuses .venv, skips pip (marker file gate).
rem
rem  Requirements:  Python 3.11+ on PATH (py launcher preferred).
rem ============================================================

setlocal ENABLEDELAYEDEXPANSION

cd /d "%~dp0"

rem --- 1. Locate a suitable Python interpreter --------------------
set "PYEXE="
where py >nul 2>&1
if %ERRORLEVEL%==0 (
    py -3.11 -c "import sys; sys.exit(0 if sys.version_info>=(3,11) else 1)" >nul 2>&1
    if !ERRORLEVEL!==0 (
        set "PYEXE=py -3.11"
        goto :have_py
    )
    py -3 -c "import sys; sys.exit(0 if sys.version_info>=(3,11) else 1)" >nul 2>&1
    if !ERRORLEVEL!==0 (
        set "PYEXE=py -3"
        goto :have_py
    )
)
where python >nul 2>&1
if %ERRORLEVEL%==0 (
    python -c "import sys; sys.exit(0 if sys.version_info>=(3,11) else 1)" >nul 2>&1
    if !ERRORLEVEL!==0 (
        set "PYEXE=python"
        goto :have_py
    )
)

echo.
echo [ERROR] Python 3.11 or newer was not found on this system.
echo.
echo Please install Python from https://www.python.org/downloads/windows/
echo During install, tick "Add Python to PATH".
echo Then double-click run.bat again.
echo.
pause
exit /b 1

:have_py
echo [isle-overlay] Python found: %PYEXE%

rem --- 2. Create virtualenv if missing ----------------------------
if not exist ".venv\Scripts\activate.bat" (
    echo [isle-overlay] Creating virtual environment in .venv ...
    %PYEXE% -m venv ".venv"
    if errorlevel 1 (
        echo [ERROR] venv creation failed.
        pause
        exit /b 1
    )
)

rem --- 3. Activate venv -------------------------------------------
call ".venv\Scripts\activate.bat"
if errorlevel 1 (
    echo [ERROR] venv activation failed.
    pause
    exit /b 1
)

rem --- 4. Install deps on first run only --------------------------
if not exist ".venv\installed.marker" (
    echo [isle-overlay] First run — installing dependencies ...
    python -m pip install --upgrade pip
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] pip install failed. See messages above.
        pause
        exit /b 1
    )
    echo installed > ".venv\installed.marker"
)

rem --- 5. Launch the app ------------------------------------------
echo [isle-overlay] Launching overlay ...
python overlay_app.py
set "EXITCODE=%ERRORLEVEL%"

endlocal & exit /b %EXITCODE%
