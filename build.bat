@echo off
rem ============================================================
rem  build.bat  —  package Isle Overlay as a distributable folder + zip
rem
rem  Double-click to produce:
rem    dist\isle-overlay\           (onedir folder, ~60 MB)
rem      isle-overlay.exe              <- the launcher
rem      _internal\                    <- bundled Python + deps + web assets
rem    dist\isle-overlay-v<X.Y.Z>.zip  (~35-40 MB, ship this to friends)
rem
rem  First run downloads PyInstaller into the .venv (one-time, ~30 sec).
rem  Uses the same venv run.bat created, so you need to have launched
rem  the overlay at least once first.
rem
rem  Why a folder + zip and not a single .exe:  the single-file build
rem  self-extracts to %TEMP% each launch, which trips Windows Defender
rem  heuristics. A folder looks like every other normal Windows app.
rem ============================================================

setlocal ENABLEDELAYEDEXPANSION
title Isle Overlay - Build distributable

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

rem ---- Read APP_VERSION from isle-overlay.spec so the zip name tracks it.
set "APP_VERSION=0.0.0"
for /f "tokens=3 delims= " %%v in ('findstr /b "APP_VERSION = " isle-overlay.spec') do (
    set "APP_VERSION=%%~v"
)
set "APP_VERSION=%APP_VERSION:"=%"

echo.
echo   Building isle-overlay v%APP_VERSION%  (takes ~30-60 seconds)...
echo.
.venv\Scripts\python -m PyInstaller isle-overlay.spec --clean --noconfirm
if errorlevel 1 (
    echo.
    echo   Build FAILED. Scroll up for the PyInstaller error.
    pause
    exit /b 1
)

if not exist "dist\isle-overlay\isle-overlay.exe" (
    echo.
    echo   ERROR: expected dist\isle-overlay\isle-overlay.exe after build.
    pause
    exit /b 1
)

echo.
echo   Zipping the distributable folder...
set "ZIPFILE=dist\isle-overlay-v%APP_VERSION%.zip"
if exist "%ZIPFILE%" del "%ZIPFILE%"
powershell -NoProfile -Command ^
    "Compress-Archive -Path 'dist\isle-overlay' -DestinationPath '%ZIPFILE%' -CompressionLevel Optimal -Force"
if errorlevel 1 (
    echo   ERROR: zip creation failed.
    pause
    exit /b 1
)

rem ---- SHA256 for the release notes.
set "SHA="
for /f "tokens=* delims=" %%h in ('powershell -NoProfile -Command "(Get-FileHash -Algorithm SHA256 -Path '%ZIPFILE%').Hash"') do (
    set "SHA=%%h"
)

echo.
echo   ================================================================
echo   Build complete!
echo.
echo   Folder:  dist\isle-overlay\              ^(for local testing^)
echo   ZIP:     %ZIPFILE%  ^(for sharing^)
echo   SHA256:  !SHA!
echo.
echo   Share the ZIP with friends. Friendlier than a bare .exe because
echo   they unzip it first, then see a normal folder with the .exe inside.
echo.
echo   On first launch SmartScreen may warn - tell them:
echo     Click ^"More info^" -^> ^"Run anyway^"
echo   The warning is a one-time prompt for any unsigned app.
echo   ================================================================
echo.
pause
