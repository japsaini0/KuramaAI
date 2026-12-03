"""Tests for SettingsManager masking, KuramaMemory, and ConfirmationManager safety tiers."""

from __future__ import annotations

import asyncio
from pathlib import Path

from kurama.automation.safety import ConfirmationManager, RiskTier
from kurama.config import SettingsManager, SettingsUpdate, mask_secret
from kurama.events import EventBus
from kurama.memory import KuramaMemory


def test_secret_masking_and_persistence(tmp_path: Path) -> None:
    env_path = tmp_path / ".env"
    runtime_path = tmp_path / "runtime.json"
    mgr = SettingsManager(env_path=env_path, runtime_path=runtime_path)

    mgr.update(SettingsUpdate(gemini_api_key="AIzaSySecretKey9876", llm_provider="gemini"))
    pub = mgr.settings.to_public_dict()
    assert pub["keys_configured"]["gemini"] is True
    assert "AIzaSySecretKey9876" not in str(pub)
    assert pub["masked_keys"]["gemini_api_key"].startswith("AIz")
    assert pub["masked_keys"]["gemini_api_key"].endswith("9876")
    assert mask_secret("abc") == "***"

    # Masked placeholder submitted back by UI must not overwrite real secret
    mgr.update(SettingsUpdate(gemini_api_key=pub["masked_keys"]["gemini_api_key"]))
    assert mgr.settings.gemini_api_key == "AIzaSySecretKey9876"

    # Reload from disk preserves secret and non-secret settings
    reloaded = SettingsManager(env_path=env_path, runtime_path=runtime_path)
    assert reloaded.settings.gemini_api_key == "AIzaSySecretKey9876"
    assert reloaded.settings.llm_provider == "gemini"


def test_nvidia_provider_config_and_factory(tmp_path: Path) -> None:
    from kurama.llm.factory import build_provider
    from kurama.llm.providers import OpenAICompatProvider

    env_path = tmp_path / ".env"
    runtime_path = tmp_path / "runtime.json"
    mgr = SettingsManager(env_path=env_path, runtime_path=runtime_path)

    mgr.update(SettingsUpdate(nvidia_api_key="nvapi-test-secret-4321"))
    assert mgr.settings.resolve_active_provider() == "nvidia"
    assert mgr.settings.default_model_for("nvidia") == "minimaxai/minimax-m3.1-flash"
    assert mgr.settings.default_model_for("groq") == "qwen/qwen3.8-27b"

    pub = mgr.settings.to_public_dict()
    assert pub["keys_configured"]["nvidia"] is True
    assert "nvapi-test-secret-4321" not in str(pub)
    assert pub["masked_keys"]["nvidia_api_key"].startswith("nva")
    assert pub["masked_keys"]["nvidia_api_key"].endswith("4321")

    provider = build_provider(mgr.settings)
    assert isinstance(provider, OpenAICompatProvider)
    assert provider.provider_name == "nvidia"
    assert provider.base_url == "https://integrate.api.nvidia.com/v1"
    assert provider.model == "minimaxai/minimax-m3.1-flash"

    reloaded = SettingsManager(env_path=env_path, runtime_path=runtime_path)
    assert reloaded.settings.nvidia_api_key == "nvapi-test-secret-4321"


def test_saved_env_secret_takes_precedence_over_stale_os_env(tmp_path: Path, monkeypatch) -> None:
    env_path = tmp_path / ".env"
    runtime_path = tmp_path / "runtime.json"
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-stale-os-env")

    mgr = SettingsManager(env_path=env_path, runtime_path=runtime_path)
    assert mgr.settings.nvidia_api_key == "nvapi-stale-os-env"

    mgr.update(SettingsUpdate(nvidia_api_key="nvapi-user-saved-9999"))
    reloaded = SettingsManager(env_path=env_path, runtime_path=runtime_path)
    assert reloaded.settings.nvidia_api_key == "nvapi-user-saved-9999"


def test_provider_api_error_surfaces_json_detail() -> None:
    import httpx
    import pytest

    from kurama.llm.providers import _raise_for_api_error

    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    res = httpx.Response(
        404,
        request=req,
        json={"error": {"message": "The model does not exist", "code": "model_not_found"}},
    )
    with pytest.raises(RuntimeError, match="groq HTTP 404: The model does not exist"):
        _raise_for_api_error(res, "groq")

    res_nim = httpx.Response(410, request=req, json={"title": "Gone", "detail": "Model retired"})
    with pytest.raises(RuntimeError, match="nvidia HTTP 410: Model retired"):
        _raise_for_api_error(res_nim, "nvidia")


def test_memory_crud(tmp_path: Path) -> None:
    mem = KuramaMemory(tmp_path / "kurama.db")
    mem.add_message("user", "open notepad", source="web")
    mem.add_message("assistant", "Opening Notepad.", source="web")
    msgs = mem.get_messages(limit=10)
    assert len(msgs) == 2
    assert msgs[0]["content"] == "open notepad"

    mem.set_preference("editor", "VS Code")
    assert mem.get_preferences()["editor"] == "VS Code"

    mem.set_alias("notes", "Notepad")
    assert mem.get_aliases()["notes"] == "Notepad"

    routine = mem.save_routine("study", "Open notes", [{"tool": "open_app", "args": {"name": "Notepad"}}])
    assert routine["name"] == "study"
    assert mem.delete_routine("study") is True


def test_confirmation_gate_approve_and_deny() -> None:
    async def _run() -> None:
        bus = EventBus()
        mgr = ConfirmationManager(bus, timeout_seconds=5.0)
        assert mgr.requires_confirmation(RiskTier.SAFE, "ask_high_risk") is False
        assert mgr.requires_confirmation(RiskTier.HIGH, "ask_high_risk") is True

        task1 = asyncio.create_task(mgr.request_approval("power_action", {"action": "shutdown"}, RiskTier.HIGH, "test"))
        await asyncio.sleep(0.02)
        pending = mgr.list_pending()
        assert len(pending) == 1
        assert mgr.resolve(pending[0]["id"], True) is True
        assert await task1 is True

        task2 = asyncio.create_task(mgr.request_approval("run_powershell", {"command": "dir"}, RiskTier.HIGH, "test"))
        await asyncio.sleep(0.02)
        assert mgr.resolve_latest(False) is True
        assert await task2 is False

    asyncio.run(_run())
