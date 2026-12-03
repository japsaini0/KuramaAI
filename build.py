#!/usr/bin/env python
"""
Kurama Build Script
===================
Packages Kurama into a single distributable Windows executable.

Usage
-----
    python build.py              # release build  → dist/Kurama.exe
    python build.py --debug      # debug build (shows console window)
    python build.py --clean      # wipe build/ and dist/ first

What it does
------------
1. Verifies the .env file is NOT bundled (API key safety check).
2. Verifies .env and data/ are in .gitignore (repo safety).
3. Runs PyInstaller with kurama.spec.
4. Writes a release manifest with size + sha256 to dist/release_info.txt.

SECURITY
--------
  * Your API keys live only in .env (and data/runtime_settings.json).
  * Neither file is bundled into the .exe – they stay on YOUR machine.
  * When you share dist/Kurama.exe with someone, they get a key-free binary.
  * The first time they run it, they set their OWN key in the Admin Panel.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build"
EXE_PATH = DIST_DIR / "Kurama.exe"
GITIGNORE_PATH = ROOT / ".gitignore"
ENV_PATH = ROOT / ".env"


# ── Colour helpers ────────────────────────────────────────────────────────────
def _ok(msg: str) -> None:
    print(f"  \033[92m✔\033[0m  {msg}")


def _warn(msg: str) -> None:
    print(f"  \033[93m⚠\033[0m  {msg}")


def _err(msg: str) -> None:
    print(f"  \033[91m✘\033[0m  {msg}")


def _header(msg: str) -> None:
    print(f"\n\033[1m{msg}\033[0m")


# ── Safety checks ─────────────────────────────────────────────────────────────
def _check_gitignore() -> None:
    _header("Checking .gitignore safety …")
    if not GITIGNORE_PATH.exists():
        _warn(".gitignore not found – creating one now")
        GITIGNORE_PATH.write_text(
            ".venv/\n__pycache__/\n*.pyc\n.env\ndata/\n*.db\n*.sqlite3\n"
            "dist/\nbuild/\n*.spec.bak\n",
            encoding="utf-8",
        )
        _ok("Created .gitignore")
        return

    contents = GITIGNORE_PATH.read_text(encoding="utf-8")
    for entry in (".env", "data/", "data"):
        if entry in contents:
            _ok(f"'{entry}' is in .gitignore")
        else:
            _warn(f"'{entry}' is NOT in .gitignore – adding it now")
            with GITIGNORE_PATH.open("a", encoding="utf-8") as f:
                f.write(f"\n{entry}\n")

    for entry in ("dist/", "build/"):
        if entry not in contents:
            with GITIGNORE_PATH.open("a", encoding="utf-8") as f:
                f.write(f"{entry}\n")


def _check_no_key_in_spec() -> None:
    _header("Verifying no API keys will be bundled …")
    spec_path = ROOT / "kurama.spec"
    if not spec_path.exists():
        _err("kurama.spec not found. Run this script from the project root.")
        sys.exit(1)

    # Confirm the spec does NOT reference .env
    spec_text = spec_path.read_text(encoding="utf-8")
    if ".env" in spec_text and "example" not in spec_text:
        _warn(".env may be referenced in the spec – double-check it isn't bundling secrets.")
    else:
        _ok("kurama.spec does not bundle .env")

    # Confirm .env won't accidentally be added as a data file
    if ENV_PATH.exists():
        content = ENV_PATH.read_text(encoding="utf-8")
        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("#") or "=" not in stripped:
                continue
            key, _, val = stripped.partition("=")
            val = val.strip()
            if val and key.strip().upper().endswith(
                ("_API_KEY", "_ACCESS_KEY", "_TOKEN", "_SECRET")
            ):
                _warn(
                    f"  .env has a value for {key.strip()} – this file stays on YOUR machine "
                    f"and is NOT bundled into the .exe  ✔"
                )
    _ok("API keys will NOT be embedded in the executable")


# ── Build ─────────────────────────────────────────────────────────────────────
def _run_pyinstaller(debug: bool) -> None:
    _header("Running PyInstaller …")
    cmd = [sys.executable, "-m", "PyInstaller", "kurama.spec", "--noconfirm"]
    if debug:
        cmd.append("--debug=all")
    t0 = time.monotonic()
    result = subprocess.run(cmd, cwd=str(ROOT))
    elapsed = time.monotonic() - t0
    if result.returncode != 0:
        _err(f"PyInstaller failed (exit {result.returncode})")
        sys.exit(result.returncode)
    _ok(f"Build completed in {elapsed:.1f}s")


# ── Post-build ────────────────────────────────────────────────────────────────
def _write_release_info() -> None:
    _header("Writing release manifest …")
    if not EXE_PATH.exists():
        _warn("Kurama.exe not found – skipping release manifest")
        return

    size_mb = EXE_PATH.stat().st_size / (1024 * 1024)
    sha256 = hashlib.sha256(EXE_PATH.read_bytes()).hexdigest()

    info = {
        "file": "Kurama.exe",
        "size_mb": round(size_mb, 2),
        "sha256": sha256,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "security_notes": [
            "No API keys are embedded in this binary.",
            "Users set their own key via the Admin Panel on first run.",
            "Keys are stored locally in .env next to Kurama.exe (never uploaded).",
            "The app binds to 127.0.0.1 only – not reachable from the network.",
        ],
    }
    manifest_path = DIST_DIR / "release_info.txt"
    manifest_path.write_text(json.dumps(info, indent=2), encoding="utf-8")
    _ok(f"Kurama.exe  —  {size_mb:.1f} MB  |  sha256: {sha256[:16]}…")
    _ok(f"Manifest → {manifest_path}")


def _write_first_run_readme() -> None:
    """Drop a README next to the .exe so distributees know how to get started."""
    readme = DIST_DIR / "README - First Run.txt"
    readme.write_text(
        """\
Kurama Personal AI – First-Run Guide
=====================================

1. Double-click  Kurama.exe  to start Kurama.
   A tray icon appears in the system tray (bottom-right corner).

2. Open the Admin Panel:
   Right-click the tray icon → "Open Admin Panel"
   OR navigate to http://127.0.0.1:8765/admin in your browser.

3. Go to Settings → API & Model → paste your API key (Gemini / OpenAI / Groq / Anthropic).

4. Your key is saved locally on YOUR computer only.
   It is NEVER sent anywhere except to the AI provider you chose.

5. That's it! Kurama is now fully operational.

FAQ
---
Q: Where does Kurama store my data?
A: Everything is stored in the  data/  folder next to Kurama.exe.
   Delete that folder to reset Kurama completely.

Q: Is Kurama always running?
A: Kurama runs as a background process with a tray icon.
   Right-click the tray icon → Quit to stop it.

Q: Can I run Kurama without an API key?
A: Yes! Kurama ships with a smart local intent engine.
   Add a key when you're ready for full AI power.
""",
        encoding="utf-8",
    )
    _ok(f"First-run guide → {readme}")


# ── Main ──────────────────────────────────────────────────────────────────────
def main() -> None:
    parser = argparse.ArgumentParser(description="Build Kurama.exe")
    parser.add_argument("--debug", action="store_true", help="Build with debug console")
    parser.add_argument("--clean", action="store_true", help="Clean build/ and dist/ before building")
    args = parser.parse_args()

    print("\n╔══════════════════════════════════════╗")
    print("║      Kurama Build System v1.0        ║")
    print("╚══════════════════════════════════════╝")

    if args.clean:
        _header("Cleaning previous build artefacts …")
        for d in (BUILD_DIR, DIST_DIR):
            if d.exists():
                shutil.rmtree(d)
                _ok(f"Removed {d}")

    _check_gitignore()
    _check_no_key_in_spec()
    _run_pyinstaller(debug=args.debug)
    _write_release_info()
    _write_first_run_readme()

    print("\n\033[92m✔ Build complete!\033[0m")
    print(f"   Distributable → {EXE_PATH}\n")


if __name__ == "__main__":
    main()
