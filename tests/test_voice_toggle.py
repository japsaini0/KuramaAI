"""Tests for wake-word parsing, speech cleanup, and hardware mic toggle behavior."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from kurama.config import SettingsManager
from kurama.events import EventBus
from kurama.voice.stt import LocalWhisperSTT
from kurama.voice.tts import TTSEngine, clean_for_speech
from kurama.voice.wake_engine import WakeWordEngine, extract_wake_and_command


def test_extract_wake_and_command() -> None:
    phrases = ["hey kurama", "ok kurama", "kurama"]

    detected, cmd = extract_wake_and_command("Hey Kurama!", phrases)
    assert detected is True
    assert cmd == ""

    detected2, cmd2 = extract_wake_and_command("Hey Kurama, open Google Chrome", phrases)
    assert detected2 is True
    assert cmd2 == "open google chrome"

    detected3, cmd3 = extract_wake_and_command("hey kuruma check system stats", phrases)
    assert detected3 is True
    assert cmd3 == "check system stats"

    detected4, cmd4 = extract_wake_and_command("what is the weather today", phrases)
    assert detected4 is False
    assert cmd4 == ""


def test_clean_for_speech() -> None:
    text = "Here is **bold** `code` and [Chrome](https://google.com)!"
    cleaned = clean_for_speech(text)
    assert "**" not in cleaned
    assert "`" not in cleaned
    assert "Chrome" in cleaned


def test_wake_toggle_off_closes_stream(tmp_path: Path) -> None:
    mgr = SettingsManager(env_path=tmp_path / ".env", runtime_path=tmp_path / "runtime.json")
    bus = EventBus()
    stt = LocalWhisperSTT()
    tts = TTSEngine(mgr, bus)

    async def _noop(cmd: str) -> None:
        return None

    engine = WakeWordEngine(
        settings_manager=mgr,
        event_bus=bus,
        stt=stt,
        tts=tts,
        on_command=_noop,
        on_state=lambda s, d="": None,
    )
    mock_stream = MagicMock()
    engine._stream = mock_stream
    engine._mic_active = True

    status = engine.apply_toggle(False)
    assert mgr.settings.wake_word_enabled is False
    assert status["mic_active"] is False
    mock_stream.stop.assert_called_once()
    mock_stream.close.assert_called_once()
