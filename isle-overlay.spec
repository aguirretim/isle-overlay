# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for isle-overlay.exe

Build with:
    pyinstaller isle-overlay.spec

Output:
    dist/isle-overlay.exe  (single-file, windowed, no console)

Notes:
    * The entire web/ folder (incl. vendor/leaflet.{js,css}, vendor/images/,
      assets/) is bundled as data and extracted at runtime to sys._MEIPASS.
      overlay_app._resolve_web_path() handles the frozen vs dev path
      resolution (PROJECT_PLAN.md OQ-4).
    * coord_parser is picked up automatically as a first-party module —
      listed explicitly in ``hiddenimports`` for paranoia.
    * config_default.json is bundled so the frozen app can find defaults
      when the user hasn't written a per-user config yet.
    * --windowed (console=False) so users don't see a terminal window.
    * Icon is applied only if web/assets/icon.ico exists (keeps the spec
      valid even before the user drops in their own icon).
"""

from __future__ import annotations

import os

from PyInstaller.utils.hooks import collect_submodules, collect_data_files

# --------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------- #

# SPECPATH is the absolute path to this .spec file's directory,
# provided by PyInstaller at spec evaluation time.
PROJECT_ROOT = SPECPATH  # noqa: F821  (SPECPATH injected by PyInstaller)

ENTRY_SCRIPT = os.path.join(PROJECT_ROOT, "overlay_app.py")

# --------------------------------------------------------------------- #
# Bundled data — (source_on_disk, dest_in_bundle)
# --------------------------------------------------------------------- #

datas = [
    (os.path.join(PROJECT_ROOT, "web"), "web"),
    (os.path.join(PROJECT_ROOT, "config_default.json"), "."),
]

# --------------------------------------------------------------------- #
# Optional icon — only if present
# --------------------------------------------------------------------- #

_icon_path = os.path.join(PROJECT_ROOT, "web", "assets", "icon.ico")
icon = _icon_path if os.path.isfile(_icon_path) else None

# --------------------------------------------------------------------- #
# Hidden imports — first-party modules + a few pywebview/platform ones
# --------------------------------------------------------------------- #

hiddenimports = [
    "coord_parser",
    "status_ocr",
    # pywebview Windows backend
    "webview.platforms.edgechromium",
    "webview.platforms.winforms",
    # keyboard lib's Windows backend
    "keyboard._winkeyboard",
]
# winsdk ships many runtime-loaded submodules (Windows.Media.Ocr,
# Windows.Graphics.Imaging, Windows.Storage.Streams, ...). Collect all
# so OCR doesn't fail at runtime with a missing submodule.
hiddenimports += collect_submodules("winsdk")
# paho-mqtt submodules for Group Sync (MQTT over WebSocket).
hiddenimports += collect_submodules("paho.mqtt")

# winsdk's compiled .pyd extension files aren't picked up by the hidden
# imports walker — add them explicitly as data so DLL loading works.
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
        # Drop heavy libs pywebview may pull transitively but we don't use.
        "tkinter",
        "PyQt5", "PyQt6", "PySide2", "PySide6",
        # We don't ship tests into the exe.
        "pytest",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="isle-overlay",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,        # --windowed: no terminal popup on launch
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon,
)
