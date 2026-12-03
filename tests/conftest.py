"""Shared pytest fixtures keeping tests isolated from host environment API keys."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_llm_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent host OS API keys or provider overrides from leaking into tests."""
    for var in (
        "LLM_PROVIDER",
        "LLM_MODEL",
        "GEMINI_API_KEY",
        "OPENAI_API_KEY",
        "GROQ_API_KEY",
        "ANTHROPIC_API_KEY",
        "NVIDIA_API_KEY",
        "OPENAI_BASE_URL",
        "NVIDIA_BASE_URL",
        "OLLAMA_BASE_URL",
        "PICOVOICE_ACCESS_KEY",
        "ADMIN_TOKEN",
    ):
        monkeypatch.delenv(var, raising=False)
