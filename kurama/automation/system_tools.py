"""Concrete Windows system automation tool implementations for Kurama."""

from __future__ import annotations

import ctypes
import os
import platform
import subprocess
import time
import urllib.parse
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any

import psutil

from kurama.config import DATA_DIR
from kurama.memory import KuramaMemory

from .app_index import WindowsAppIndex

SCREENSHOTS_DIR = DATA_DIR / "screenshots"
SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)


class SystemTools:
    """Executes Windows desktop, OS, media, file, and window actions."""

    def __init__(self, app_index: WindowsAppIndex, memory: KuramaMemory) -> None:
        self.app_index = app_index
        self.memory = memory

    def open_app(self, name: str) -> dict[str, Any]:
        aliases = self.memory.get_aliases()
        entry, score = self.app_index.resolve(name, aliases=aliases)
        if not entry:
            return {
                "ok": False,
                "error": f"Could not find an installed app matching '{name}'. Try re-indexing apps or adding an alias.",
            }
        result = self.app_index.launch(entry)
        result["match_score"] = round(score, 1)
        return result

    def close_app(self, name: str) -> dict[str, Any]:
        query = name.strip().lower()
        aliases = self.memory.get_aliases()
        if query in aliases:
            query = aliases[query].lower()

        # Common friendly name -> process name hints
        hints = {
            "chrome": "chrome.exe",
            "google chrome": "chrome.exe",
            "word": "winword.exe",
            "microsoft word": "winword.exe",
            "excel": "excel.exe",
            "powerpoint": "powerpnt.exe",
            "notepad": "notepad.exe",
            "calculator": "calculatorapp.exe",
            "vs code": "code.exe",
            "visual studio code": "code.exe",
            "edge": "msedge.exe",
        }
        target_proc = hints.get(query, query if query.endswith(".exe") else f"{query}.exe")
        terminated = 0

        for proc in psutil.process_iter(["pid", "name"]):
            try:
                pname = (proc.info.get("name") or "").lower()
                if pname == target_proc or query in pname:
                    proc.terminate()
                    terminated += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        if terminated == 0:
            return {"ok": False, "error": f"No running process matched '{name}'."}
        return {"ok": True, "terminated_count": terminated, "message": f"Closed {name} ({terminated} process(es))."}

    def list_windows(self) -> dict[str, Any]:
        try:
            import pygetwindow as gw

            titles = [w.title.strip() for w in gw.getAllWindows() if w.title and w.title.strip() and w.visible]
            unique_titles = list(dict.fromkeys(titles))
            return {
                "ok": True,
                "windows": unique_titles[:25],
                "count": len(unique_titles),
                "message": f"Found {len(unique_titles)} visible windows.",
            }
        except Exception as exc:
            return {"ok": False, "error": f"Unable to enumerate windows: {exc}"}

    def focus_window(self, title: str) -> dict[str, Any]:
        try:
            import pygetwindow as gw

            needle = title.strip().lower()
            matches = [w for w in gw.getAllWindows() if w.title and needle in w.title.lower()]
            if not matches:
                return {"ok": False, "error": f"No open window title contains '{title}'."}
            win = matches[0]
            if win.isMinimized:
                win.restore()
            win.activate()
            return {"ok": True, "title": win.title, "message": f"Focused '{win.title}'."}
        except Exception as exc:
            return {"ok": False, "error": f"Could not focus window '{title}': {exc}"}

    def open_url(self, url: str) -> dict[str, Any]:
        target = url.strip()
        if not target.startswith(("http://", "https://")):
            target = f"https://{target}"
        webbrowser.open(target)
        return {"ok": True, "url": target, "message": f"Opened {target} in your browser."}

    def web_search(self, query: str) -> dict[str, Any]:
        encoded = urllib.parse.quote_plus(query.strip())
        url = f"https://www.google.com/search?q={encoded}"
        webbrowser.open(url)
        return {"ok": True, "query": query, "url": url, "message": f"Searching Google for '{query}'."}

    def open_path(self, path: str) -> dict[str, Any]:
        home = Path.home()
        shortcuts = {
            "desktop": home / "Desktop",
            "downloads": home / "Downloads",
            "documents": home / "Documents",
            "pictures": home / "Pictures",
            "music": home / "Music",
            "videos": home / "Videos",
            "home": home,
        }
        cleaned = path.strip().strip("\"'")
        target = shortcuts.get(cleaned.lower(), Path(os.path.expandvars(cleaned)).expanduser())
        if not target.exists():
            return {"ok": False, "error": f"Path does not exist: {target}"}
        os.startfile(str(target))  # type: ignore[attr-defined]
        return {"ok": True, "path": str(target), "message": f"Opened {target}."}

    def get_system_stats(self) -> dict[str, Any]:
        cpu = psutil.cpu_percent(interval=0.15)
        mem = psutil.virtual_memory()
        disk_drive = Path.home().anchor or "C:\\"
        disk = psutil.disk_usage(disk_drive)
        battery = psutil.sensors_battery()

        active_title = ""
        try:
            import pygetwindow as gw

            active = gw.getActiveWindow()
            if active and active.title:
                active_title = active.title.strip()
        except Exception:
            pass

        return {
            "ok": True,
            "hostname": platform.node(),
            "os": f"{platform.system()} {platform.release()}",
            "cpu_percent": round(cpu, 1),
            "ram_percent": round(mem.percent, 1),
            "ram_used_gb": round(mem.used / (1024**3), 2),
            "ram_total_gb": round(mem.total / (1024**3), 2),
            "disk_percent": round(disk.percent, 1),
            "battery_percent": round(battery.percent, 1) if battery else None,
            "battery_plugged": bool(battery.power_plugged) if battery else None,
            "active_window": active_title,
        }

    def set_volume(
        self,
        level: int | None = None,
        delta: int | None = None,
        muted: bool | None = None,
    ) -> dict[str, Any]:
        coinit = False
        try:
            import comtypes
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

            comtypes.CoInitialize()
            coinit = True
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))

            if muted is not None:
                volume.SetMute(1 if muted else 0, None)

            current = int(round(volume.GetMasterVolumeLevelScalar() * 100))
            new_level = current
            if level is not None:
                new_level = max(0, min(100, int(level)))
                volume.SetMasterVolumeLevelScalar(new_level / 100.0, None)
            elif delta is not None:
                new_level = max(0, min(100, current + int(delta)))
                volume.SetMasterVolumeLevelScalar(new_level / 100.0, None)

            is_muted = bool(volume.GetMute())
            if muted is True:
                msg = "System audio muted."
            elif muted is False and level is None and delta is None:
                msg = f"System audio unmuted (volume {new_level}%)."
            else:
                msg = f"Volume set to {new_level}%."
            return {"ok": True, "volume_percent": new_level, "muted": is_muted, "message": msg}
        except Exception as exc:
            return {"ok": False, "error": f"Failed to adjust volume: {exc}"}
        finally:
            if coinit:
                try:
                    import comtypes

                    comtypes.CoUninitialize()
                except Exception:
                    pass

    def set_brightness(self, level: int) -> dict[str, Any]:
        clamped = max(0, min(100, int(level)))
        try:
            import screen_brightness_control as sbc

            sbc.set_brightness(clamped)
            return {"ok": True, "brightness_percent": clamped, "message": f"Display brightness set to {clamped}%."}
        except Exception as exc:
            return {"ok": False, "error": f"Could not adjust display brightness: {exc}"}

    def take_screenshot(self, filename: str | None = None) -> dict[str, Any]:
        try:
            from PIL import ImageGrab

            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            safe_name = (filename or f"kurama_shot_{stamp}").replace("..", "").strip()
            if not safe_name.lower().endswith(".png"):
                safe_name += ".png"
            out_path = SCREENSHOTS_DIR / safe_name
            img = ImageGrab.grab(all_screens=True)
            img.save(out_path, format="PNG")
            return {
                "ok": True,
                "path": str(out_path),
                "url": f"/api/screenshots/{out_path.name}",
                "message": f"Saved screenshot to {out_path.name}.",
            }
        except Exception as exc:
            return {"ok": False, "error": f"Screenshot failed: {exc}"}

    def get_clipboard(self) -> dict[str, Any]:
        try:
            import win32clipboard

            win32clipboard.OpenClipboard()
            try:
                data = win32clipboard.GetClipboardData()
            finally:
                win32clipboard.CloseClipboard()
            return {"ok": True, "text": str(data)[:4000], "message": "Read clipboard contents."}
        except Exception as exc:
            return {"ok": False, "error": f"Could not read clipboard: {exc}"}

    def set_clipboard(self, text: str) -> dict[str, Any]:
        try:
            import win32clipboard

            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardText(text)
            finally:
                win32clipboard.CloseClipboard()
            return {"ok": True, "message": "Copied text to clipboard."}
        except Exception as exc:
            return {"ok": False, "error": f"Could not write clipboard: {exc}"}

    def type_text(self, text: str, press_enter: bool = False) -> dict[str, Any]:
        try:
            import pyautogui

            pyautogui.write(text, interval=0.01)
            if press_enter:
                pyautogui.press("enter")
            return {"ok": True, "message": f"Typed {len(text)} characters into active window."}
        except Exception as exc:
            return {"ok": False, "error": f"Failed to type text: {exc}"}

    def press_hotkey(self, keys: list[str]) -> dict[str, Any]:
        try:
            import pyautogui

            cleaned = [k.strip().lower() for k in keys if k.strip()]
            if not cleaned:
                return {"ok": False, "error": "No keys provided."}
            pyautogui.hotkey(*cleaned)
            return {"ok": True, "keys": cleaned, "message": f"Pressed hotkey {'+'.join(cleaned)}."}
        except Exception as exc:
            return {"ok": False, "error": f"Hotkey failed: {exc}"}

    def lock_screen(self) -> dict[str, Any]:
        ctypes.windll.user32.LockWorkStation()
        return {"ok": True, "message": "Workstation locked."}

    def save_preference(self, key: str, value: str) -> dict[str, Any]:
        self.memory.set_preference(key, value)
        return {"ok": True, "key": key, "value": value, "message": f"Remembered preference '{key}'."}

    def run_powershell(self, command: str) -> dict[str, Any]:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": proc.stdout.strip()[:3000],
            "stderr": proc.stderr.strip()[:1500],
            "message": proc.stdout.strip()[:250] or ("PowerShell command completed." if proc.returncode == 0 else "PowerShell command failed."),
        }

    def power_action(self, action: str) -> dict[str, Any]:
        act = action.strip().lower()
        if act == "shutdown":
            subprocess.Popen(["shutdown", "/s", "/t", "5"])
            return {"ok": True, "message": "Shutting down Windows in 5 seconds."}
        if act == "restart":
            subprocess.Popen(["shutdown", "/r", "/t", "5"])
            return {"ok": True, "message": "Restarting Windows in 5 seconds."}
        if act == "sleep":
            time.sleep(0.3)
            ctypes.windll.powrprof.SetSuspendState(0, 1, 0)
            return {"ok": True, "message": "Putting PC to sleep."}
        return {"ok": False, "error": f"Unsupported power action '{action}'. Use shutdown, restart, or sleep."}
