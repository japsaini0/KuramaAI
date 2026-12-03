# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for Kurama Personal AI
# Build with:  python build.py
# Output:      dist/Kurama.exe  (single-file, no install needed)
#
# SECURITY NOTE
# =============
# The final .exe does NOT embed any API keys.  When a user first runs it,
# Kurama starts with local-fallback mode.  They set their own key through the
# Admin Panel UI (/admin).  The key is stored in:
#   %APPDATA%\Kurama\data\kurama.db  and  .env  (next to the .exe)
# and is NEVER bundled into or shipped with the executable.

import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH)  # noqa: F821  (SPECPATH is injected by PyInstaller)

# ── Collect data files ────────────────────────────────────────────────────────
datas = [
    # Frontend UI (served by FastAPI as static files)
    (str(ROOT / "frontend"), "frontend"),
    # Assets (banner image etc.)
    (str(ROOT / "assets"), "assets"),
    # Config template (no secrets)
    (str(ROOT / ".env.example"), "."),
]

# pydantic-settings needs its own metadata at runtime
datas += collect_data_files("pydantic_settings")
datas += collect_data_files("pydantic")

# ── Hidden imports that PyInstaller static analysis misses ───────────────────
hiddenimports = [
    # FastAPI / Starlette internals
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    # pydantic v2 compiled core
    "pydantic.v1",
    "pydantic_core",
    # dotenv
    "dotenv",
    # Windows automation
    "win32api",
    "win32con",
    "win32gui",
    "pycaw.pycaw",
    "comtypes",
    "comtypes.client",
    # voice / STT
    "faster_whisper",
    "sounddevice",
    "numpy",
    # TTS
    "edge_tts",
    "pyttsx3",
    "pyttsx3.drivers",
    "pyttsx3.drivers.sapi5",
    # tray & quickbox overlay
    "pystray",
    "PIL",
    "PIL.Image",
    "PIL.ImageDraw",
    "PIL.ImageTk",
    "tkinter",
    # rapidfuzz
    "rapidfuzz",
    # kurama submodules
    *collect_submodules("kurama"),
]

# ── Analysis ──────────────────────────────────────────────────────────────────
a = Analysis(
    [str(ROOT / "run_kurama.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Strip things we never use to keep the bundle smaller
        "matplotlib",
        "scipy",
        "pandas",
        "IPython",
        "jupyter",
        "notebook",
        "pytest",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=None,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=None)  # noqa: F821

# ── Single-file EXE (--onefile) ───────────────────────────────────────────────
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="Kurama",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,          # compress with UPX if installed; safe to leave True
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,     # GUI app: no console window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # Icon – place kurama.ico next to this spec to embed it
    icon=str(ROOT / "assets" / "kurama.ico") if (ROOT / "assets" / "kurama.ico").exists() else None,
    version=str(ROOT / "build_version.txt") if (ROOT / "build_version.txt").exists() else None,
)
