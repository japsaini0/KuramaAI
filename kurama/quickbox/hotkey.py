"""64-bit safe Windows global hotkey listener supporting Win+Shift and custom key combos."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import queue
import threading
import time
from dataclasses import dataclass
from typing import Callable

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012

MODIFIER_VKS: dict[int, str] = {
    0x5B: "win",    # VK_LWIN
    0x5C: "win",    # VK_RWIN
    0x10: "shift",  # VK_SHIFT
    0xA0: "shift",  # VK_LSHIFT
    0xA1: "shift",  # VK_RSHIFT
    0x11: "ctrl",   # VK_CONTROL
    0xA2: "ctrl",   # VK_LCONTROL
    0xA3: "ctrl",   # VK_RCONTROL
    0x12: "alt",    # VK_MENU
    0xA4: "alt",    # VK_LMENU
    0xA5: "alt",    # VK_RMENU
}

MODIFIER_ALIASES: dict[str, str] = {
    "win": "win",
    "windows": "win",
    "super": "win",
    "meta": "win",
    "cmd": "win",
    "shift": "shift",
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "option": "alt",
}

KEY_VK_MAP: dict[str, int] = {
    "space": 0x20,
    "spacebar": 0x20,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "escape": 0x1B,
    "backspace": 0x08,
    "insert": 0x2D,
    "delete": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "`": 0xC0,
    "tilde": 0xC0,
    "backtick": 0xC0,
    "/": 0xBF,
    ";": 0xBA,
    "'": 0xDE,
    "[": 0xDB,
    "]": 0xDD,
    "-": 0xBD,
    "=": 0xBB,
}
for _ch in "abcdefghijklmnopqrstuvwxyz":
    KEY_VK_MAP[_ch] = ord(_ch.upper())
for _d in "0123456789":
    KEY_VK_MAP[_d] = ord(_d)
for _fn in range(1, 13):
    KEY_VK_MAP[f"f{_fn}"] = 0x6F + _fn


@dataclass(frozen=True)
class HotkeySpec:
    """Normalized representation of a user-configured shortcut."""

    modifiers: frozenset[str]
    trigger_vk: int | None
    canonical: str

    @property
    def is_modifier_only(self) -> bool:
        return self.trigger_vk is None


def parse_hotkey(raw: str) -> HotkeySpec:
    """Parse shortcut text like 'Win+Shift', 'Alt+Space', or 'Ctrl+Shift+K'."""
    text = (raw or "").strip()
    if not text:
        raise ValueError("Hotkey cannot be empty.")

    parts = [p.strip().lower() for p in text.replace("-", "+").split("+") if p.strip()]
    if not parts:
        raise ValueError("Invalid hotkey format.")

    mods: set[str] = set()
    trigger_key: str | None = None
    trigger_vk: int | None = None

    for part in parts:
        if part in MODIFIER_ALIASES:
            mods.add(MODIFIER_ALIASES[part])
        elif part in KEY_VK_MAP:
            if trigger_vk is not None:
                raise ValueError(f"Only one primary key allowed in hotkey '{raw}'.")
            trigger_key = part
            trigger_vk = KEY_VK_MAP[part]
        else:
            raise ValueError(f"Unsupported key '{part}' in hotkey '{raw}'.")

    if not mods and trigger_vk is None:
        raise ValueError("Hotkey must specify modifiers or a function/key.")
    if mods and len(mods) == 1 and trigger_vk is None:
        raise ValueError(
            "Single modifier alone is not allowed; use at least two modifiers (e.g. Win+Shift) or add a key (e.g. Alt+Space)."
        )

    ordered_mods = [m.capitalize() if m != "ctrl" else "Ctrl" for m in ("win", "ctrl", "alt", "shift") if m in mods]
    if trigger_key:
        pretty_key = trigger_key.upper() if len(trigger_key) == 1 or trigger_key.startswith("f") else trigger_key.capitalize()
        ordered_mods.append(pretty_key)

    return HotkeySpec(
        modifiers=frozenset(mods),
        trigger_vk=trigger_vk,
        canonical="+".join(ordered_mods),
    )


class HotkeyStateMachine:
    """Key-transition state machine supporting Win+Shift tap and modifier+key combos."""

    def __init__(self, spec: HotkeySpec) -> None:
        self.spec = spec
        self.pressed_mods: set[str] = set()
        self._armed_modifier_chord = False
        self._other_key_pressed = False
        self._combo_fired = False
        self._last_fire_ts = 0.0

    def reset(self) -> None:
        self.pressed_mods.clear()
        self._armed_modifier_chord = False
        self._other_key_pressed = False
        self._combo_fired = False

    def set_spec(self, spec: HotkeySpec) -> None:
        self.spec = spec
        self.reset()

    def process_key(self, vk: int, is_down: bool, now: float | None = None) -> tuple[bool, bool]:
        """Process a discrete key transition and return (should_trigger, suppress_start_menu)."""
        ts = now if now is not None else time.monotonic()
        mod_name = MODIFIER_VKS.get(vk)

        if mod_name is not None:
            if is_down:
                self.pressed_mods.add(mod_name)
                if self.spec.is_modifier_only and self.pressed_mods == self.spec.modifiers and not self._other_key_pressed:
                    self._armed_modifier_chord = True
                elif self.spec.is_modifier_only and not self.pressed_mods.issubset(self.spec.modifiers):
                    self._armed_modifier_chord = False
                return False, False

            should_fire = False
            suppress_win = False
            if (
                self.spec.is_modifier_only
                and self._armed_modifier_chord
                and not self._other_key_pressed
                and mod_name in self.spec.modifiers
                and (ts - self._last_fire_ts > 0.3)
            ):
                should_fire = True
                suppress_win = "win" in self.spec.modifiers
                self._last_fire_ts = ts

            self.pressed_mods.discard(mod_name)
            if not self.pressed_mods:
                self._armed_modifier_chord = False
                self._other_key_pressed = False
                self._combo_fired = False
            elif self.spec.is_modifier_only:
                self._armed_modifier_chord = False
            return should_fire, suppress_win

        if is_down:
            self._other_key_pressed = True
            self._armed_modifier_chord = False
            if not self.spec.is_modifier_only and vk == self.spec.trigger_vk:
                if self.pressed_mods == self.spec.modifiers and not self._combo_fired and (ts - self._last_fire_ts > 0.3):
                    self._combo_fired = True
                    self._last_fire_ts = ts
                    return True, ("win" in self.spec.modifiers)
            return False, False

        if not self.spec.is_modifier_only and vk == self.spec.trigger_vk:
            self._combo_fired = False
        return False, False


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class GlobalHotkeyListener:
    """64-bit safe Windows WH_KEYBOARD_LL hook with wait-free SimpleQueue dispatch."""

    def __init__(self, hotkey: str, on_trigger: Callable[[], None]) -> None:
        self.spec = parse_hotkey(hotkey)
        self.on_trigger = on_trigger
        self._machine = HotkeyStateMachine(self.spec)
        self._enabled = True
        self._hook_thread: threading.Thread | None = None
        self._dispatch_thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._hook_handle: wintypes.HHOOK | None = None
        self._hook_proc: object = None
        self._stop_event = threading.Event()
        self._trigger_queue: queue.SimpleQueue[tuple[bool, bool]] = queue.SimpleQueue()
        self._last_error = ""

    @property
    def last_error(self) -> str:
        return self._last_error

    def update_config(self, enabled: bool, hotkey: str) -> None:
        spec = parse_hotkey(hotkey)
        self._enabled = enabled
        self.spec = spec
        self._machine.set_spec(spec)
        if enabled and not (self._hook_thread and self._hook_thread.is_alive()):
            self.start()
        elif not enabled and self._hook_thread and self._hook_thread.is_alive():
            self.stop()

    def start(self) -> bool:
        if not self._enabled:
            return False
        if self._hook_thread and self._hook_thread.is_alive():
            return True
        self._stop_event.clear()
        self._dispatch_thread = threading.Thread(target=self._dispatch_loop, daemon=True, name="kurama-hotkey-dispatch")
        self._dispatch_thread.start()
        self._hook_thread = threading.Thread(target=self._run_hook_loop, daemon=True, name="kurama-hotkey-hook")
        self._hook_thread.start()
        return True

    def stop(self) -> None:
        self._stop_event.set()
        self._trigger_queue.put((False, True))  # sentinel wake
        if self._thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
        if self._hook_thread and self._hook_thread.is_alive():
            self._hook_thread.join(timeout=1.5)
        if self._dispatch_thread and self._dispatch_thread.is_alive():
            self._dispatch_thread.join(timeout=1.5)
        self._thread_id = 0

    @staticmethod
    def _suppress_start_menu() -> None:
        try:
            user32 = ctypes.windll.user32
            user32.keybd_event(0xFF, 0, 0, 0)
            user32.keybd_event(0xFF, 0, 2, 0)
        except Exception:
            pass

    def _dispatch_loop(self) -> None:
        while not self._stop_event.is_set():
            suppress_win, is_stop = self._trigger_queue.get()
            if is_stop or self._stop_event.is_set():
                break
            if suppress_win:
                self._suppress_start_menu()
            try:
                self.on_trigger()
            except Exception:
                pass

    def _run_hook_loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()

        HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

        # Explicit 64-bit Win32 signatures are mandatory so CallNextHookEx never truncates pointers
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
        user32.UnhookWindowsHookEx.restype = wintypes.BOOL

        def _callback(n_code: int, w_param: int, l_param: int) -> int:
            try:
                if n_code >= 0 and self._enabled and w_param in (WM_KEYDOWN, WM_SYSKEYDOWN, WM_KEYUP, WM_SYSKEYUP):
                    kb = ctypes.cast(l_param, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                    vk = int(kb.vkCode)
                    if vk != 0xFF:
                        is_down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
                        fired, suppress_win = self._machine.process_key(vk, is_down)
                        if fired:
                            self._trigger_queue.put_nowait((suppress_win, False))
            except Exception:
                pass
            return user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

        self._hook_proc = HOOKPROC(_callback)
        self._hook_handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc, None, 0)
        if not self._hook_handle:
            self._last_error = f"SetWindowsHookExW failed (err={ctypes.GetLastError()})"
            return

        msg = wintypes.MSG()
        try:
            while not self._stop_event.is_set():
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if self._hook_handle:
                user32.UnhookWindowsHookEx(self._hook_handle)
                self._hook_handle = None
