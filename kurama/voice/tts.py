"""Dual-mode Text-to-Speech engine for Windows (edge-tts neural + offline pyttsx3 fallback)."""

from __future__ import annotations

import asyncio
import ctypes
import re
import tempfile
import threading
import uuid
import winsound
from pathlib import Path
from typing import Callable

from kurama.config import SettingsManager
from kurama.events import EventBus


def clean_for_speech(text: str) -> str:
    """Strip markdown symbols and overly verbose URLs before speaking."""
    cleaned = re.sub(r"```[\s\S]*?```", " code block omitted. ", text)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    cleaned = re.sub(r"https?://\S+", "link", cleaned)
    cleaned = re.sub(r"[*_#>~|]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > 420:
        cleaned = cleaned[:417].rsplit(" ", 1)[0] + "..."
    return cleaned


def _play_mp3_winmm(path: Path, alias: str, stop_event: threading.Event) -> None:
    """Play an MP3 file natively on Windows via winmm.dll MCI without external binaries."""
    winmm = ctypes.windll.winmm
    buf = ctypes.create_unicode_buffer(256)

    def mci(cmd: str) -> int:
        return int(winmm.mciSendStringW(cmd, buf, 255, 0))

    if mci(f'open "{path}" type mpegvideo alias {alias}') != 0:
        raise RuntimeError("winmm failed to open audio file")

    try:
        mci(f"play {alias}")
        while not stop_event.is_set():
            mci(f"status {alias} mode")
            mode = buf.value.strip().lower()
            if mode in ("stopped", "not ready", ""):
                break
            stop_event.wait(0.08)
    finally:
        mci(f"stop {alias}")
        mci(f"close {alias}")


class TTSEngine:
    """Speaks Kurama responses with anti-echo callbacks and offline fallback."""

    def __init__(
        self,
        settings_manager: SettingsManager,
        event_bus: EventBus,
        on_speaking_changed: Callable[[bool], None] | None = None,
    ) -> None:
        self.settings_manager = settings_manager
        self.event_bus = event_bus
        self.on_speaking_changed = on_speaking_changed
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._is_speaking = False

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking

    def play_wake_chime(self) -> None:
        """Play a crisp confirmation tone when 'Hey Kurama' is detected."""
        try:
            winsound.Beep(880, 85)
            winsound.Beep(1175, 95)
        except Exception:
            pass

    def stop(self) -> None:
        """Interrupt active speech playback."""
        self._stop_event.set()

    async def speak(self, text: str) -> None:
        settings = self.settings_manager.settings
        if not settings.tts_enabled:
            return
        spoken = clean_for_speech(text)
        if not spoken:
            return

        await asyncio.to_thread(self._speak_sync, spoken, settings.tts_engine, settings.tts_voice)

    def _set_speaking(self, active: bool) -> None:
        self._is_speaking = active
        if self.on_speaking_changed:
            try:
                self.on_speaking_changed(active)
            except Exception:
                pass
        self.event_bus.emit("tts_state", speaking=active)

    def _speak_sync(self, text: str, engine: str, voice: str) -> None:
        with self._lock:
            self._stop_event.clear()
            self._set_speaking(True)
            try:
                if engine == "edge":
                    try:
                        self._speak_edge(text, voice)
                        return
                    except Exception:
                        pass
                self._speak_pyttsx3(text)
            finally:
                self._set_speaking(False)

    def _speak_edge(self, text: str, voice: str) -> None:
        import edge_tts

        tmp_file = Path(tempfile.gettempdir()) / f"kurama_tts_{uuid.uuid4().hex[:10]}.mp3"

        async def _save() -> None:
            communicate = edge_tts.Communicate(text=text, voice=voice)
            await communicate.save(str(tmp_file))

        try:
            asyncio.run(_save())
            if not self._stop_event.is_set() and tmp_file.exists():
                _play_mp3_winmm(tmp_file, f"kurama_{uuid.uuid4().hex[:8]}", self._stop_event)
        finally:
            try:
                tmp_file.unlink(missing_ok=True)
            except OSError:
                pass

    def _speak_pyttsx3(self, text: str) -> None:
        coinit = False
        try:
            import pythoncom

            pythoncom.CoInitialize()
            coinit = True
        except Exception:
            pass

        try:
            import pyttsx3

            engine = pyttsx3.init()
            engine.setProperty("rate", 182)
            engine.say(text)
            engine.runAndWait()
            engine.stop()
        except Exception:
            pass
        finally:
            if coinit:
                try:
                    import pythoncom

                    pythoncom.CoUninitialize()
                except Exception:
                    pass
