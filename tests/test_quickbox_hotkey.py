"""Tests for customizable global hotkey parsing, Win+Shift chord logic, and API validation."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kurama.api.server import KuramaRuntime, create_app
from kurama.config import SettingsManager, SettingsUpdate
from kurama.memory import KuramaMemory
from kurama.quickbox.hotkey import HotkeyStateMachine, parse_hotkey


def test_parse_hotkey_variants() -> None:
    spec1 = parse_hotkey("win + shift")
    assert spec1.is_modifier_only is True
    assert spec1.modifiers == frozenset({"win", "shift"})
    assert spec1.canonical == "Win+Shift"

    spec2 = parse_hotkey("ctrl-shift-k")
    assert spec2.is_modifier_only is False
    assert spec2.modifiers == frozenset({"ctrl", "shift"})
    assert spec2.trigger_vk == ord("K")
    assert spec2.canonical == "Ctrl+Shift+K"

    spec3 = parse_hotkey("alt+space")
    assert spec3.canonical == "Alt+Space"

    with pytest.raises(ValueError):
        parse_hotkey("win")  # single modifier alone not allowed

    with pytest.raises(ValueError):
        parse_hotkey("")


def test_win_shift_state_machine_does_not_steal_win_shift_s() -> None:
    machine = HotkeyStateMachine(parse_hotkey("Win+Shift"))

    # Tap Win+Shift cleanly -> triggers on release and requests Start Menu suppression
    assert machine.process_key(0x5B, True, now=1.0) == (False, False)   # LWin down
    assert machine.process_key(0xA0, True, now=1.05) == (False, False)  # LShift down
    assert machine.process_key(0xA0, False, now=1.10) == (True, True)   # LShift up -> fires!
    assert machine.process_key(0x5B, False, now=1.12) == (False, False) # LWin up

    # Win+Shift+S (Snipping Tool) -> must NOT trigger Kurama
    assert machine.process_key(0x5B, True, now=2.0) == (False, False)
    assert machine.process_key(0xA0, True, now=2.05) == (False, False)
    assert machine.process_key(ord("S"), True, now=2.10) == (False, False)
    assert machine.process_key(ord("S"), False, now=2.15) == (False, False)
    assert machine.process_key(0xA0, False, now=2.20) == (False, False)
    assert machine.process_key(0x5B, False, now=2.25) == (False, False)

    # Single Win tap -> must NOT trigger Kurama
    assert machine.process_key(0x5B, True, now=3.0) == (False, False)
    assert machine.process_key(0x5B, False, now=3.05) == (False, False)


def test_combo_hotkey_triggers_immediately() -> None:
    machine = HotkeyStateMachine(parse_hotkey("Ctrl+Shift+K"))
    assert machine.process_key(0xA2, True, now=1.0) == (False, False)
    assert machine.process_key(0xA0, True, now=1.02) == (False, False)
    assert machine.process_key(ord("K"), True, now=1.05) == (True, False)
    assert machine.process_key(ord("K"), False, now=1.08) == (False, False)


def test_api_hotkey_settings_validation_and_persistence(tmp_path: Path) -> None:
    mgr = SettingsManager(env_path=tmp_path / ".env", runtime_path=tmp_path / "runtime.json")
    mgr.update(SettingsUpdate(tts_enabled=False, wake_word_enabled=False))
    rt = KuramaRuntime(settings_manager=mgr)
    rt.memory = KuramaMemory(tmp_path / "test.db")
    rt.system_tools.memory = rt.memory
    rt.tools.memory = rt.memory
    rt.brain.memory = rt.memory

    app = create_app(runtime=rt, enable_background_tasks=False)
    with TestClient(app) as client:
        # Default hotkey is Win+Shift and auto_mic is False (text mode default)
        s0 = client.get("/api/settings").json()
        assert s0["quick_box_hotkey"] == "Win+Shift"
        assert s0["quick_box_enabled"] is True
        assert s0["quick_box_auto_mic"] is False

        # Change shortcut and enable auto_mic via settings
        res = client.post("/api/settings", json={"quick_box_hotkey": "ctrl+alt+k", "quick_box_enabled": True, "quick_box_auto_mic": True})
        assert res.status_code == 200
        assert res.json()["quick_box_hotkey"] == "Ctrl+Alt+K"
        assert res.json()["quick_box_auto_mic"] is True

        # Invalid shortcut returns 400
        bad = client.post("/api/settings", json={"quick_box_hotkey": "ctrl"})
        assert bad.status_code == 400
