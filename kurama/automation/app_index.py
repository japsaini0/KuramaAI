"""4-layer Windows application discovery, fuzzy resolution, and launching."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import winreg
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz, process


@dataclass
class AppEntry:
    """Indexed Windows application or shortcut."""

    name: str
    launch_target: str
    kind: str  # "exe" | "lnk" | "uwp" | "builtin" | "url"
    source: str  # "start_menu" | "registry" | "uwp" | "builtin"
    exe_name: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class WindowsAppIndex:
    """Discovers installed Windows desktop & Store apps and launches them reliably."""

    BUILTIN_APPS: list[AppEntry] = [
        AppEntry("Notepad", "notepad.exe", "builtin", "builtin", "notepad.exe"),
        AppEntry("Calculator", "calc.exe", "builtin", "builtin", "calc.exe"),
        AppEntry("Paint", "mspaint.exe", "builtin", "builtin", "mspaint.exe"),
        AppEntry("File Explorer", "explorer.exe", "builtin", "builtin", "explorer.exe"),
        AppEntry("Command Prompt", "cmd.exe", "builtin", "builtin", "cmd.exe"),
        AppEntry("PowerShell", "powershell.exe", "builtin", "builtin", "powershell.exe"),
        AppEntry("Task Manager", "taskmgr.exe", "builtin", "builtin", "taskmgr.exe"),
        AppEntry("Settings", "ms-settings:", "url", "builtin", ""),
        AppEntry("Control Panel", "control.exe", "builtin", "builtin", "control.exe"),
        AppEntry("Snipping Tool", "snippingtool.exe", "builtin", "builtin", "snippingtool.exe"),
    ]

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._apps: list[AppEntry] = []
        self._by_lower: dict[str, AppEntry] = {}

    @property
    def apps(self) -> list[AppEntry]:
        with self._lock:
            return list(self._apps)

    def refresh(self) -> list[AppEntry]:
        """Scan Start Menu shortcuts, Registry App Paths, UWP StartApps, and built-ins."""
        discovered: dict[str, AppEntry] = {}

        for entry in self.BUILTIN_APPS:
            discovered[entry.name.lower()] = entry

        for entry in self._scan_registry_app_paths():
            discovered.setdefault(entry.name.lower(), entry)

        for entry in self._scan_start_menu():
            # Prefer Start Menu names for readable human titles
            discovered[entry.name.lower()] = entry

        for entry in self._scan_uwp_apps():
            discovered.setdefault(entry.name.lower(), entry)

        apps_sorted = sorted(discovered.values(), key=lambda a: a.name.lower())
        with self._lock:
            self._apps = apps_sorted
            self._by_lower = {a.name.lower(): a for a in apps_sorted}
        return apps_sorted

    def resolve(self, query: str, aliases: dict[str, str] | None = None) -> tuple[AppEntry | None, float]:
        """Resolve an app query using aliases, exact match, or rapidfuzz similarity."""
        if not self._apps:
            self.refresh()

        raw = query.strip()
        if not raw:
            return None, 0.0

        normalized = raw.lower()
        if aliases and normalized in aliases:
            aliased = aliases[normalized].strip()
            if aliased.lower() in self._by_lower:
                return self._by_lower[aliased.lower()], 100.0
            normalized = aliased.lower()

        if normalized in self._by_lower:
            return self._by_lower[normalized], 100.0

        # Also check exe stem match (e.g. "winword" -> Word)
        for app in self._apps:
            if app.exe_name and Path(app.exe_name).stem.lower() == normalized:
                return app, 98.0

        choices = {i: app.name.lower() for i, app in enumerate(self._apps)}
        if not choices:
            return None, 0.0

        best = process.extractOne(normalized, choices, scorer=fuzz.WRatio)
        if best:
            _, score, idx = best
            if score >= 65:
                return self._apps[idx], float(score)

        # Fallback: direct executable in PATH
        which_path = shutil.which(raw) or shutil.which(f"{raw}.exe")
        if which_path:
            return (
                AppEntry(
                    name=Path(which_path).stem,
                    launch_target=which_path,
                    kind="exe",
                    source="path",
                    exe_name=Path(which_path).name,
                ),
                90.0,
            )

        return None, 0.0

    def launch(self, entry: AppEntry) -> dict[str, Any]:
        """Launch a resolved Windows AppEntry safely."""
        target = entry.launch_target
        if entry.kind == "uwp":
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{target}"], close_fds=True)
        elif entry.kind in ("lnk", "url"):
            os.startfile(target)  # type: ignore[attr-defined]
        else:
            try:
                os.startfile(target)  # type: ignore[attr-defined]
            except OSError:
                subprocess.Popen([target], close_fds=True)

        return {
            "ok": True,
            "app_name": entry.name,
            "kind": entry.kind,
            "launch_target": target,
            "message": f"Opening {entry.name}.",
        }

    def _scan_start_menu(self) -> list[AppEntry]:
        dirs = [
            Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.environ.get("AppData", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        ]
        entries: list[AppEntry] = []
        shell = None
        coinit = False
        try:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            coinit = True
            shell = win32com.client.Dispatch("WScript.Shell")
        except Exception:
            shell = None

        try:
            for base in dirs:
                if not base.exists():
                    continue
                for path in base.rglob("*"):
                    if not path.is_file():
                        continue
                    ext = path.suffix.lower()
                    if ext not in (".lnk", ".url"):
                        continue
                    name = path.stem
                    lower_name = name.lower()
                    if any(skip in lower_name for skip in ("uninstall", "readme", "help", "manual", "license")):
                        continue

                    exe_name = ""
                    if ext == ".lnk" and shell is not None:
                        try:
                            shortcut = shell.CreateShortcut(str(path))
                            target_path = str(shortcut.Targetpath or "").strip()
                            if target_path:
                                exe_name = Path(target_path).name
                        except Exception:
                            pass

                    entries.append(
                        AppEntry(
                            name=name,
                            launch_target=str(path),
                            kind="lnk" if ext == ".lnk" else "url",
                            source="start_menu",
                            exe_name=exe_name,
                        )
                    )
        finally:
            if coinit:
                try:
                    import pythoncom

                    pythoncom.CoUninitialize()
                except Exception:
                    pass

        return entries

    def _scan_registry_app_paths(self) -> list[AppEntry]:
        entries: list[AppEntry] = []
        subkey = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
        friendly_names = {
            "winword.exe": "Word",
            "excel.exe": "Excel",
            "powerpnt.exe": "PowerPoint",
            "outlook.exe": "Outlook",
            "chrome.exe": "Google Chrome",
            "msedge.exe": "Microsoft Edge",
            "firefox.exe": "Mozilla Firefox",
            "code.exe": "Visual Studio Code",
            "acrord32.exe": "Adobe Acrobat Reader",
        }
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(root, subkey) as key:
                    count = winreg.QueryInfoKey(key)[0]
                    for idx in range(count):
                        app_exe = winreg.EnumKey(key, idx)
                        try:
                            with winreg.OpenKey(key, app_exe) as app_key:
                                val, _ = winreg.QueryValueEx(app_key, "")
                                exe_path = str(val).strip().strip('"')
                                if exe_path and Path(exe_path).exists():
                                    display = friendly_names.get(app_exe.lower(), Path(app_exe).stem)
                                    entries.append(
                                        AppEntry(
                                            name=display,
                                            launch_target=exe_path,
                                            kind="exe",
                                            source="registry",
                                            exe_name=app_exe,
                                        )
                                    )
                        except OSError:
                            continue
            except OSError:
                continue
        return entries

    def _scan_uwp_apps(self) -> list[AppEntry]:
        entries: list[AppEntry] = []
        try:
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress",
                ],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                return entries
            raw = json.loads(proc.stdout)
            items = raw if isinstance(raw, list) else [raw]
            for item in items:
                name = str(item.get("Name") or "").strip()
                app_id = str(item.get("AppID") or "").strip()
                if not name or not app_id:
                    continue
                if any(skip in name.lower() for skip in ("uninstall", "help")):
                    continue
                entries.append(
                    AppEntry(
                        name=name,
                        launch_target=app_id,
                        kind="uwp",
                        source="uwp",
                        exe_name="",
                    )
                )
        except Exception:
            pass
        return entries
