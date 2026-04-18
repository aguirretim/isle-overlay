@echo off
rem ============================================================
rem  build.bat  —  package Isle Overlay as a single .exe
rem
rem  Double-click to produce dist\isle-overlay.exe (~42 MB).
rem  First run downloads PyInstaller into the .venv (one-time,
rem  ~30 seconds). Uses the same venv run.bat created, so you
rem  need to have launched the overlay at least once first.
rem ============================================================

setlocal ENABLEDELAYEDEXPANSION
title Isle Overlay - Build EXE

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo.
    echo   ERROR: .venv not found. Run run.bat first to set up dependencies.
    echo.
    pause
    exit /b 1
)

echo.
echo   Installing/verifying PyInstaller...
.venv\Scripts\python -m pip install --quiet --disable-pip-version-check pyinstaller
if errorlevel 1 (
    echo   ERROR: PyInstaller install failed.
    pause
    exit /b 1
)

echo.
echo   Building isle-overlay.exe  (takes ~30-60 seconds)...
echo.
.venv\Scripts\python -m PyInstaller isle-overlay.spec --clean --noconfirm
if errorlevel 1 (
    echo.
    echo   Build FAILED. Scroll up for the PyInstaller error.
    pause
    exit /b 1
)

echo.
echo   ================================================================
echo   Build complete!
echo.
echo   Output:  dist\isle-overlay.exe
echo.
echo   Share that one file with friends — they can double-click to run.
echo   On first launch Windows Defender may flag it (false positive for
echo   PyInstaller bundles). Tell them to click "More info" -> "Run anyway".
echo   ================================================================
echo.
pause
