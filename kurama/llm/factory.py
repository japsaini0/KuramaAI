"""Factory for creating the active LLM provider from current Kurama settings."""

from __future__ import annotations

from kurama.config import KuramaSettings

from .base import BaseLLMProvider
from .local_fallback import LocalIntentProvider
from .providers import AnthropicProvider, GeminiProvider, OpenAICompatProvider


def build_provider(settings: KuramaSettings) -> BaseLLMProvider:
    """Instantiate the configured provider, falling back safely if no key is set."""
    provider = settings.resolve_active_provider()
    model = settings.default_model_for(provider)

    if provider == "gemini" and settings.gemini_api_key.strip():
        return GeminiProvider(api_key=settings.gemini_api_key.strip(), model=model)

    if provider == "openai" and settings.openai_api_key.strip():
        return OpenAICompatProvider(
            api_key=settings.openai_api_key.strip(),
            model=model,
            base_url=settings.openai_base_url.strip() or "https://api.openai.com/v1",
            provider_name="openai",
        )

    if provider == "groq" and settings.groq_api_key.strip():
        return OpenAICompatProvider(
            api_key=settings.groq_api_key.strip(),
            model=model,
            base_url="https://api.groq.com/openai/v1",
            provider_name="groq",
        )

    if provider == "anthropic" and settings.anthropic_api_key.strip():
        return AnthropicProvider(api_key=settings.anthropic_api_key.strip(), model=model)

    if provider == "nvidia" and settings.nvidia_api_key.strip():
        return OpenAICompatProvider(
            api_key=settings.nvidia_api_key.strip(),
            model=model,
            base_url=settings.nvidia_base_url.strip() or "https://integrate.api.nvidia.com/v1",
            provider_name="nvidia",
        )

    if provider == "ollama":
        return OpenAICompatProvider(
            api_key="ollama",
            model=model,
            base_url=settings.ollama_base_url.strip() or "http://127.0.0.1:11434/v1",
            provider_name="ollama",
        )

    return LocalIntentProvider()
