@echo off
rem ============================================================
rem  Isle Overlay - Windows launcher (colored, newb-friendly)
rem
rem  Double-click to set up + launch. First run installs Python
rem  deps into .venv and (optionally) fetches the Vulnona basemap.
rem  Hash-based dep marker auto-reinstalls when requirements.txt
rem  changes, so git pulls always install new packages.
rem
rem  ANSI colors via native Windows 10+ virtual terminal support.
rem  Strict ASCII only (no chcp 65001 - it breaks batch parsing).
rem ============================================================

setlocal ENABLEDELAYEDEXPANSION
title Isle Overlay - Setup + Launch

cd /d "%~dp0"

rem ---- Extract the ESC character via `prompt $E` trick --------
for /f %%a in ('echo prompt $E ^| cmd') do set "ESC=%%a"

rem ---- Color palette (16-color, max compatibility) ------------
set "C0=%ESC%[0m"
set "CDIM=%ESC%[2m"
set "CBOLD=%ESC%[1m"
set "CRESET=%ESC%[0m"

set "CRED=%ESC%[91m"
set "CGREEN=%ESC%[92m"
set "CYELLOW=%ESC%[93m"
set "CBLUE=%ESC%[94m"
set "CMAGENTA=%ESC%[95m"
set "CCYAN=%ESC%[96m"
set "CWHITE=%ESC%[97m"
set "CGRAY=%ESC%[90m"

set "CBGBLUE=%ESC%[44m"
set "CBGRED=%ESC%[41m"
set "CBGGREEN=%ESC%[42m"
set "CBGCYAN=%ESC%[46m"

rem ---- Composite status badges (uniform width) ----------------
set "TAG_OK=%ESC%[30;42m  OK   %ESC%[0m"
set "TAG_WARN=%ESC%[30;43m WARN  %ESC%[0m"
set "TAG_FAIL=%ESC%[97;41m FAIL  %ESC%[0m"
set "TAG_INFO=%ESC%[97;44m  ..   %ESC%[0m"
set "TAG_GO=%ESC%[30;42m  GO   %ESC%[0m"

call :Banner
echo.
echo   %CDIM%Setup runs in 5 quick steps. First launch takes 1-3 minutes,%CRESET%
echo   %CDIM%subsequent launches are instant.%CRESET%
echo.

rem ============================================================
rem  Step 1/5 - Locate Python
rem ============================================================
call :Step "1" "Locate a Python 3.11+ runtime"

set "PYEXE="
where py >nul 2>&1
if %ERRORLEVEL%==0 (
    py -3.11 -c "import sys; sys.exit(0 if sys.version_info>=(3,11) else 1)" >nul 2>&1
    if !ERRORLEVEL!==0 ( set "PYEXE=py -3.11" & goto :have_py )
    py -3 -c "import sys; sys.exit(0 if sys.version_info>=(3,11) else 1)" >nul 2>&1
    if !ERRORLEVEL!==0 ( set "PYEXE=py -3" & goto :have_py )
)
where python >nul 2>&1
if %ERRORLEVEL%==0 (
    python -c "import sys; sys.exit(0 if sys.version_info>=(3,11) else 1)" >nul 2>&1
    if !ERRORLEVEL!==0 ( set "PYEXE=python" & goto :have_py )
)

echo.
echo     %TAG_FAIL%  %CBOLD%Python 3.11 or newer was not found.%CRESET%
echo.
echo     %CBOLD%Fix it in 4 steps:%CRESET%
echo       %CCYAN%1.%CRESET%  Open  %CBLUE%https://www.python.org/downloads/windows/%CRESET%
echo       %CCYAN%2.%CRESET%  Download the latest Python 3.11+ installer
echo       %CCYAN%3.%CRESET%  During install, tick  %CBGGREEN%%CWHITE% Add python.exe to PATH %CRESET%  at the bottom
echo       %CCYAN%4.%CRESET%  Finish the installer, then double-click  %CYELLOW%run.bat%CRESET%  again
echo.
echo     %CDIM%One-time setup, takes about 3 minutes.%CRESET%
echo.
call :Fail
exit /b 1

:have_py
for /f "delims=" %%v in ('%PYEXE% -c "import sys; print(sys.version.split()[0])" 2^>nul') do set "PYVER=%%v"
echo     %TAG_OK%  Found  %CCYAN%%PYEXE%%CRESET%  %CGRAY%(Python %PYVER%)%CRESET%

rem ============================================================
rem  Step 2/5 - Virtual environment
rem ============================================================
call :Step "2" "Prepare the virtual environment (.venv)"

if not exist ".venv\Scripts\activate.bat" (
    echo     %TAG_INFO%  Creating .venv  %CGRAY%^(first-time setup, ~20 seconds^)%CRESET%
    %PYEXE% -m venv ".venv"
    if errorlevel 1 (
        echo     %TAG_FAIL%  venv creation failed.
        call :Fail
        exit /b 1
    )
    echo     %TAG_OK%  .venv created
) else (
    echo     %TAG_OK%  .venv already exists
)

call ".venv\Scripts\activate.bat"
if errorlevel 1 (
    echo     %TAG_FAIL%  venv activation failed.
    echo          %CDIM%Try deleting the .venv folder and running again.%CRESET%
    call :Fail
    exit /b 1
)

rem ============================================================
rem  Step 3/5 - Dependencies (hash-gated install)
rem ============================================================
call :Step "3" "Install/verify Python dependencies"

set "REQ_HASH="
for /f "skip=1 tokens=* delims=" %%h in ('certutil -hashfile requirements.txt MD5 ^| findstr /v ":"') do (
    if not defined REQ_HASH set "REQ_HASH=%%h"
)
set "REQ_HASH=%REQ_HASH: =%"

set "NEED_INSTALL=1"
if exist ".venv\installed.marker" (
    for /f "usebackq delims=" %%l in (".venv\installed.marker") do set "OLD_HASH=%%l"
    if "!OLD_HASH!"=="!REQ_HASH!" set "NEED_INSTALL=0"
)

if "%NEED_INSTALL%"=="1" (
    echo     %TAG_INFO%  Installing packages   %CCYAN%pywebview, keyboard, Pillow, winsdk%CRESET%, ...
    echo          %CDIM%1-3 minutes on first run, much faster after.%CRESET%
    python -m pip install --upgrade pip --quiet --disable-pip-version-check
    python -m pip install -r requirements.txt --disable-pip-version-check
    if errorlevel 1 (
        echo     %TAG_FAIL%  Some packages failed to install.
        echo          %CBOLD%Common fixes:%CRESET%
        echo            %CGRAY%-%CRESET%  Check internet connection
        echo            %CGRAY%-%CRESET%  Run as administrator if you see "access denied"
        echo            %CGRAY%-%CRESET%  Disable VPN/proxy temporarily
        call :Fail
        exit /b 1
    )
    > ".venv\installed.marker" echo !REQ_HASH!
    echo     %TAG_OK%  All packages installed
) else (
    echo     %TAG_OK%  Dependencies up to date  %CGRAY%^(hash match^)%CRESET%
)

rem ============================================================
rem  Step 4/5 - Windows OCR check
rem ============================================================
call :Step "4" "Verify Windows OCR (auto-capture on Tab)"

python -c "from winsdk.windows.media.ocr import OcrEngine; e = OcrEngine.try_create_from_user_profile_languages(); import sys; sys.exit(0 if e else 1)" >nul 2>&1
if errorlevel 1 (
    echo     %TAG_WARN%  Windows OCR engine missing or no language pack installed.
    echo          The overlay still runs, but %CYELLOW%Auto-capture on Tab%CRESET% is disabled.
    echo.
    echo          %CBOLD%To enable later:%CRESET%
    echo            %CCYAN%Settings%CRESET% -^> %CCYAN%Apps%CRESET% -^> %CCYAN%Optional features%CRESET% -^> %CCYAN%Add a feature%CRESET%
    echo            -^>  search %CYELLOW%"OCR"%CRESET%
    echo            -^>  install %CYELLOW%"English ^(United States^) - Optical character recognition"%CRESET%
    echo.
    echo          %CDIM%Skipping. The app will launch normally.%CRESET%
) else (
    echo     %TAG_OK%  Windows OCR engine ready
)

rem ============================================================
rem  Step 5/5 - Basemap (first-run prompt)
rem ============================================================
call :Step "5" "Verify basemap image"

if exist "web\assets\gateway.webp" (
    echo     %TAG_OK%  Basemap present  %CGRAY%web\assets\gateway.webp%CRESET%
    goto :launch
)
if exist "web\assets\gateway.png" (
    echo     %TAG_OK%  Basemap present  %CGRAY%web\assets\gateway.png%CRESET%
    goto :launch
)

echo     %TAG_INFO%  No basemap found yet.
echo          The overlay works without one  %CGRAY%(POIs on a dark background)%CRESET%,
echo          but is much more useful  %CBOLD%WITH%CRESET%  the map image.
echo.
set /p "GRAB=          %CCYAN%Download the Vulnona basemap now?%CRESET%  %CBOLD%[Y/n]%CRESET%  "
if /i "!GRAB!"=="n" (
    echo     %TAG_OK%  Skipping. You can fetch it later with:
    echo            %CCYAN%python scripts\fetch_vulnona_basemap.py%CRESET%
) else (
    echo     %TAG_INFO%  Fetching basemap from vulnona.com  %CGRAY%^(approx 4 MB^)%CRESET%...
    python scripts\fetch_vulnona_basemap.py
    if errorlevel 1 (
        echo     %TAG_WARN%  Basemap fetch failed. Retry later with:
        echo            %CCYAN%python scripts\fetch_vulnona_basemap.py%CRESET%
    ) else (
        echo     %TAG_OK%  Basemap downloaded
    )
)

:launch

rem ============================================================
rem  Launch
rem ============================================================
echo.
echo   %CGREEN%+----------------------------------------------------------------+%CRESET%
echo   %CGREEN%^|%CRESET%   %TAG_GO%   %CBOLD%All checks passed. Launching Isle Overlay...%CRESET%      %CGREEN%^|%CRESET%
echo   %CGREEN%+----------------------------------------------------------------+%CRESET%
echo.
echo   %CBOLD%%CCYAN%[ Quick tips ]%CRESET%
echo     %CGREEN%*%CRESET%  In-game: press  %CYELLOW%Tab%CRESET%, click the  %CCYAN%Lat/Long%CRESET%  text to copy coords
echo                %CGRAY%(or enable "Auto-capture on Tab" in Menu/Display)%CRESET%
echo     %CGREEN%*%CRESET%  Overlay: %CYELLOW%Ctrl+Alt+M%CRESET% shows/hides, %CYELLOW%Ctrl+Alt+R%CRESET% recenters
echo     %CGREEN%*%CRESET%  Pin a spot: %CYELLOW%Shift+Click%CRESET% on the map
echo     %CGREEN%*%CRESET%  Run The Isle in %CBOLD%Borderless Windowed%CRESET% so the overlay floats over it
echo.
echo   %CDIM%Debug log:%CRESET%   %CGRAY%%CD%\debug.log%CRESET%
echo   %CDIM%GitHub:%CRESET%      %CBLUE%https://github.com/aguirretim/isle-overlay%CRESET%
echo.

python overlay_app.py
set "EXITCODE=%ERRORLEVEL%"

if %EXITCODE% neq 0 (
    echo.
    echo     %TAG_FAIL%  The overlay exited with code  %CYELLOW%%EXITCODE%%CRESET%
    echo          %CDIM%See debug.log for details.%CRESET%
    call :Fail
    exit /b %EXITCODE%
)

endlocal & exit /b 0

rem ============================================================
rem  :Banner - printed once at the top
rem ============================================================
:Banner
echo.
echo   %CCYAN%+================================================================+%CRESET%
echo   %CCYAN%^|%CRESET%                                                                %CCYAN%^|%CRESET%
echo   %CCYAN%^|%CRESET%               %CBOLD%%CGREEN%I S L E   O V E R L A Y%CRESET%   %CDIM%v1.0%CRESET%                  %CCYAN%^|%CRESET%
echo   %CCYAN%^|%CRESET%                                                                %CCYAN%^|%CRESET%
echo   %CCYAN%^|%CRESET%       %CWHITE%EAC-safe desktop overlay for The Isle: Evrima%CRESET%            %CCYAN%^|%CRESET%
echo   %CCYAN%^|%CRESET%       %CGRAY%Live tracking  -  ~950 POIs  -  OCR auto-capture%CRESET%        %CCYAN%^|%CRESET%
echo   %CCYAN%^|%CRESET%                                                                %CCYAN%^|%CRESET%
echo   %CCYAN%+================================================================+%CRESET%
exit /b 0

rem ============================================================
rem  :Step "N" "title" - section header
rem ============================================================
:Step
echo.
echo   %CBGCYAN%%ESC%[30m Step %~1/5 %CRESET%  %CBOLD%%~2%CRESET%
exit /b 0

rem ============================================================
rem  :Fail - pause on error so the window doesn't flash-close
rem ============================================================
:Fail
echo.
echo     %CDIM%Press any key to close this window...%CRESET%
pause >nul
exit /b 0
