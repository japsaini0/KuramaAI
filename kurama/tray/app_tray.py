"""System tray icon and quick menu for running Kurama silently in the background."""

from __future__ import annotations

import threading
import webbrowser
from typing import Callable

from PIL import Image, ImageDraw
import pystray

from kurama.config import BASE_DIR, SettingsManager
from kurama.events import EventBus, KuramaEvent

TRAY_EMBLEM_PATH = BASE_DIR / "frontend" / "static" / "assets" / "kurama-emblem.png"


def _make_icon_image(state: str, wake_enabled: bool) -> Image.Image:
    """Render Baby Kurama tray icon with a live status indicator dot."""
    size = 64
    if TRAY_EMBLEM_PATH.exists():
        try:
            img = Image.open(TRAY_EMBLEM_PATH).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
        except Exception:
            img = Image.new("RGBA", (size, size), (20, 17, 29, 255))
    else:
        img = Image.new("RGBA", (size, size), (20, 17, 29, 255))

    draw = ImageDraw.Draw(img)
    if state in ("listening_cmd", "thinking", "speaking"):
        dot_color = (74, 222, 128, 255)   # Live green
    elif wake_enabled:
        dot_color = (245, 132, 53, 255)   # Kurama fiery orange (armed)
    else:
        dot_color = (165, 140, 126, 255)  # Muted standby

    draw.ellipse((42, 42, 62, 62), fill=(11, 8, 8, 255))
    draw.ellipse((45, 45, 59, 59), fill=dot_color)
    return img


class KuramaTray:
    """Manages the Windows notification-area tray icon and quick toggles."""

    def __init__(
        self,
        settings_manager: SettingsManager,
        event_bus: EventBus,
        on_toggle_wake: Callable[[bool], None],
        on_push_to_talk: Callable[[], None],
        on_quit: Callable[[], None],
        on_toggle_quickbox: Callable[[], None] | None = None,
    ) -> None:
        self.settings_manager = settings_manager
        self.event_bus = event_bus
        self.on_toggle_wake = on_toggle_wake
        self.on_push_to_talk = on_push_to_talk
        self.on_quit = on_quit
        self.on_toggle_quickbox = on_toggle_quickbox

        self._state = "idle"
        self._icon: pystray.Icon | None = None
        self.event_bus.add_sync_listener(self._on_event)

    def _on_event(self, event: KuramaEvent) -> None:
        if event.type in ("state_change", "wake_word_toggled"):
            self._state = str(event.payload.get("state", self._state))
            if self._icon:
                try:
                    wake_on = self.settings_manager.settings.wake_word_enabled
                    self._icon.icon = _make_icon_image(self._state, wake_on)
                    self._icon.update_menu()
                except Exception:
                    pass

    def _open_web_panel(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        s = self.settings_manager.settings
        webbrowser.open(f"http://{s.kurama_host}:{s.kurama_port}/")

    def _open_admin_slot(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        s = self.settings_manager.settings
        webbrowser.open(f"http://{s.kurama_host}:{s.kurama_port}/admin")

    def _toggle_wake_action(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        current = self.settings_manager.settings.wake_word_enabled
        self.on_toggle_wake(not current)

    def _ptt_action(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        self.on_push_to_talk()

    def _quickbox_action(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        if self.on_toggle_quickbox:
            self.on_toggle_quickbox()

    def _quit_action(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        icon.stop()
        self.on_quit()

    def run_detached(self) -> threading.Thread:
        """Start tray icon on a background daemon thread."""
        t = threading.Thread(target=self.run_blocking, daemon=True, name="kurama-tray")
        t.start()
        return t

    def run_blocking(self) -> None:
        s = self.settings_manager.settings
        menu = pystray.Menu(
            pystray.MenuItem(
                lambda item: f"Quick Command Box ({self.settings_manager.settings.quick_box_hotkey})",
                self._quickbox_action,
            ),
            pystray.MenuItem("Open Kurama Web Panel", self._open_web_panel, default=True),
            pystray.MenuItem("Open Admin Panel Slot", self._open_admin_slot),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                lambda item: f"Always-On 'Hey Kurama': {'ON' if self.settings_manager.settings.wake_word_enabled else 'OFF'}",
                self._toggle_wake_action,
                checked=lambda item: self.settings_manager.settings.wake_word_enabled,
            ),
            pystray.MenuItem("Push to Talk (Listen Once)", self._ptt_action),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit Kurama", self._quit_action),
        )
        self._icon = pystray.Icon(
            "kurama",
            _make_icon_image(self._state, s.wake_word_enabled),
            f"{s.kurama_name} Assistant",
            menu,
        )
        self._icon.run()

    def stop(self) -> None:
        if self._icon:
            try:
                self._icon.stop()
            except Exception:
                pass
