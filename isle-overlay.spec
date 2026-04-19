# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for isle-overlay.exe  (onedir build)

Build with:
    build.bat
or manually:
    pyinstaller isle-overlay.spec --clean --noconfirm

Output:
    dist/isle-overlay/isle-overlay.exe  (windowed, no console)
    dist/isle-overlay/_internal/        (bundled Python runtime + deps + web assets)

Why onedir (not onefile):
    onefile bundles everything into one self-extracting .exe that writes to
    %TEMP% on each launch. That self-extract pattern is a common AV
    false-positive heuristic — Windows Defender and some third-party AV
    occasionally flag legitimate PyInstaller onefile builds. onedir ships
    as a normal folder of DLLs next to the .exe, which looks like every
    other Windows app on disk and slips past those heuristics. Trade-off:
    the unpacked folder is ~60 MB vs the onefile's 42 MB, but the ZIP
    distributed to end-users is similar (~35-40 MB) thanks to compression.

Notes:
    * The entire web/ folder (incl. vendor/leaflet.{js,css}, vendor/images/,
      assets/) is bundled as data under _internal/ and resolved at runtime
      via sys._MEIPASS. overlay_app._resolve_web_path() handles the frozen
      vs dev path resolution.
    * coord_parser + status_ocr are explicit hiddenimports (plus pywebview
      backends, winsdk submodules, paho.mqtt submodules).
    * Icon is applied only if web/assets/icon.ico exists.
    * Version info (FileDescription / CompanyName / ProductVersion) is
      embedded in the exe so right-click -> Properties -> Details shows
      real metadata instead of blank fields, and SmartScreen's "More info"
      dialog has a description to display.
"""

from __future__ import annotations

import os

from PyInstaller.utils.hooks import collect_submodules, collect_data_files

# --------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------- #

PROJECT_ROOT = SPECPATH  # noqa: F821  (injected by PyInstaller)
ENTRY_SCRIPT = os.path.join(PROJECT_ROOT, "overlay_app.py")

# --------------------------------------------------------------------- #
# Version metadata — shown in Properties > Details and SmartScreen
# "More info" dialog. Bump APP_VERSION before cutting a Release.
# --------------------------------------------------------------------- #

APP_VERSION = "1.0.10"
APP_COMPANY = "Isle Overlay Project"
APP_PRODUCT = "Isle Overlay"
APP_DESCRIPTION = "The Isle: Evrima - EAC-safe desktop map overlay"
APP_COPYRIGHT = "MIT License - github.com/aguirretim/isle-overlay"

# Split "1.0.0" -> (1, 0, 0, 0) for the Win32 VERSIONINFO struct.
_parts = [int(p) for p in APP_VERSION.split(".")] + [0, 0, 0, 0]
_ver_tuple = tuple(_parts[:4])

# --------------------------------------------------------------------- #
# Bundled data
# --------------------------------------------------------------------- #

datas = [
    (os.path.join(PROJECT_ROOT, "web"), "web"),
    (os.path.join(PROJECT_ROOT, "config_default.json"), "."),
]

# --------------------------------------------------------------------- #
# Optional icon
# --------------------------------------------------------------------- #

_icon_path = os.path.join(PROJECT_ROOT, "web", "assets", "icon.ico")
icon = _icon_path if os.path.isfile(_icon_path) else None

# --------------------------------------------------------------------- #
# Hidden imports
# --------------------------------------------------------------------- #

hiddenimports = [
    "coord_parser",
    "status_ocr",
    "prereq_check",
    # pywebview Windows backend
    "webview.platforms.edgechromium",
    "webview.platforms.winforms",
    # keyboard lib's Windows backend
    "keyboard._winkeyboard",
]
hiddenimports += collect_submodules("winsdk")
hiddenimports += collect_submodules("paho.mqtt")

# winsdk's compiled .pyd extensions for DLL loading
datas += collect_data_files("winsdk")


# ===================================================================== #
# PyInstaller graph
# ===================================================================== #

a = Analysis(  # noqa: F821
    [ENTRY_SCRIPT],
    pathex=[PROJECT_ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "PyQt5", "PyQt6", "PySide2", "PySide6",
        "pytest",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)  # noqa: F821


# --------------------------------------------------------------------- #
# Windows VERSIONINFO resource — embedded in the exe via PEP reserved
# pyinstaller.versionfile.VSVersionInfo. We build the struct inline so
# no extra .txt side-file is needed.
# --------------------------------------------------------------------- #

from PyInstaller.utils.win32.versioninfo import (
    VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable, StringStruct,
    VarFileInfo, VarStruct,
)

version_info = VSVersionInfo(
    ffi=FixedFileInfo(
        filevers=_ver_tuple,
        prodvers=_ver_tuple,
        mask=0x3f,
        flags=0x0,
        OS=0x40004,          # Windows NT
        fileType=0x1,        # Application
        subtype=0x0,
        date=(0, 0),
    ),
    kids=[
        StringFileInfo([
            StringTable("040904B0", [
                StringStruct("CompanyName", APP_COMPANY),
                StringStruct("FileDescription", APP_DESCRIPTION),
                StringStruct("FileVersion", APP_VERSION),
                StringStruct("InternalName", "isle-overlay"),
                StringStruct("LegalCopyright", APP_COPYRIGHT),
                StringStruct("OriginalFilename", "isle-overlay.exe"),
                StringStruct("ProductName", APP_PRODUCT),
                StringStruct("ProductVersion", APP_VERSION),
            ]),
        ]),
        VarFileInfo([VarStruct("Translation", [0x0409, 0x04B0])]),
    ],
)


# --------------------------------------------------------------------- #
# Onedir build: EXE contains only the bootloader + scripts; all .pyd,
# DLL, and data files go next to the exe under _internal/ via COLLECT.
# --------------------------------------------------------------------- #

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,   # key flag that makes this onedir (vs onefile)
    name="isle-overlay",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,               # UPX makes AV false-positives WORSE; leave off
    console=False,           # --windowed: no terminal popup
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon,
    version=version_info,    # Windows VERSIONINFO resource
)

coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="isle-overlay",
)
