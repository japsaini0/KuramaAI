"""Configuration, persistence, and safe secret masking for Kurama."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Literal

from dotenv import dotenv_values
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

if getattr(sys, "frozen", False):
    BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    APP_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
    APP_DIR = BASE_DIR

DATA_DIR = APP_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
ENV_PATH = APP_DIR / ".env"
RUNTIME_CONFIG_PATH = DATA_DIR / "runtime_settings.json"


LLMProviderName = Literal[
    "auto",
    "gemini",
    "openai",
    "groq",
    "anthropic",
    "nvidia",
    "ollama",
    "local_fallback",
]


def mask_secret(value: str | None) -> str:
    """Return a masked representation suitable for UI settings responses."""
    if not value:
        return ""
    stripped = value.strip()
    if len(stripped) <= 6:
        return "*" * len(stripped)
    return f"{stripped[:3]}{'*' * (len(stripped) - 7)}{stripped[-4:]}"


class KuramaSettings(BaseSettings):
    """Typed application settings loaded from environment and .env."""

    model_config = SettingsConfigDict(
        env_file=str(ENV_PATH),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    kurama_name: str = "Kurama"
    kurama_host: str = "127.0.0.1"
    kurama_port: int = 8765

    llm_provider: str = "auto"
    llm_model: str = ""

    gemini_api_key: str = ""
    openai_api_key: str = ""
    groq_api_key: str = ""
    anthropic_api_key: str = ""
    nvidia_api_key: str = ""
    openai_base_url: str = ""
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    ollama_base_url: str = "http://127.0.0.1:11434/v1"

    wake_word_enabled: bool = False
    wake_phrases: str = "hey kurama,ok kurama,hi kurama,kurama"
    wake_engine: str = "local_whisper"
    picovoice_access_key: str = ""
    whisper_model: str = "tiny.en"

    tts_enabled: bool = True
    tts_engine: str = "edge"
    tts_voice: str = "en-US-AndrewNeural"

    safety_policy: str = "ask_high_risk"
    require_admin_token: bool = False
    admin_token: str = ""

    quick_box_enabled: bool = True
    quick_box_hotkey: str = "Win+Shift"
    quick_box_auto_mic: bool = False

    db_path: Path = Field(default_factory=lambda: DATA_DIR / "kurama.db")

    @property
    def wake_phrase_list(self) -> list[str]:
        """Parse comma-separated wake phrases normalized to lowercase."""
        phrases = [p.strip().lower() for p in self.wake_phrases.split(",") if p.strip()]
        return phrases or ["hey kurama", "kurama"]

    def resolve_active_provider(self) -> str:
        """Choose the effective LLM provider based on configured keys."""
        if self.llm_provider != "auto":
            return self.llm_provider
        if self.gemini_api_key.strip():
            return "gemini"
        if self.openai_api_key.strip():
            return "openai"
        if self.groq_api_key.strip():
            return "groq"
        if self.anthropic_api_key.strip():
            return "anthropic"
        if self.nvidia_api_key.strip():
            return "nvidia"
        return "local_fallback"

    def default_model_for(self, provider: str) -> str:
        """Return a sensible default model when llm_model is empty."""
        if self.llm_model.strip():
            return self.llm_model.strip()
        defaults = {
            "gemini": "gemini-2.5-flash",
            "openai": "gpt-4o-mini",
            "groq": "qwen/qwen3.8-27b",
            "anthropic": "claude-3-5-sonnet-latest",
            "nvidia": "minimaxai/minimax-m3.1-flash",
            "ollama": "llama3.2",
            "local_fallback": "local-intent-v1",
        }
        return defaults.get(provider, "local-intent-v1")

    def to_public_dict(self) -> dict[str, Any]:
        """Export settings safely with all API keys masked."""
        active_provider = self.resolve_active_provider()
        return {
            "kurama_name": self.kurama_name,
            "host": self.kurama_host,
            "port": self.kurama_port,
            "llm_provider": self.llm_provider,
            "active_provider": active_provider,
            "llm_model": self.llm_model,
            "effective_model": self.default_model_for(active_provider),
            "keys_configured": {
                "gemini": bool(self.gemini_api_key.strip()),
                "openai": bool(self.openai_api_key.strip()),
                "groq": bool(self.groq_api_key.strip()),
                "anthropic": bool(self.anthropic_api_key.strip()),
                "nvidia": bool(self.nvidia_api_key.strip()),
                "picovoice": bool(self.picovoice_access_key.strip()),
            },
            "masked_keys": {
                "gemini_api_key": mask_secret(self.gemini_api_key),
                "openai_api_key": mask_secret(self.openai_api_key),
                "groq_api_key": mask_secret(self.groq_api_key),
                "anthropic_api_key": mask_secret(self.anthropic_api_key),
                "nvidia_api_key": mask_secret(self.nvidia_api_key),
                "picovoice_access_key": mask_secret(self.picovoice_access_key),
            },
            "openai_base_url": self.openai_base_url,
            "nvidia_base_url": self.nvidia_base_url,
            "ollama_base_url": self.ollama_base_url,
            "wake_word_enabled": self.wake_word_enabled,
            "wake_phrases": self.wake_phrase_list,
            "wake_engine": self.wake_engine,
            "whisper_model": self.whisper_model,
            "tts_enabled": self.tts_enabled,
            "tts_engine": self.tts_engine,
            "tts_voice": self.tts_voice,
            "safety_policy": self.safety_policy,
            "require_admin_token": self.require_admin_token,
            "has_admin_token": bool(self.admin_token.strip()),
            "quick_box_enabled": self.quick_box_enabled,
            "quick_box_hotkey": self.quick_box_hotkey,
            "quick_box_auto_mic": self.quick_box_auto_mic,
        }


class SettingsUpdate(BaseModel):
    """Validated payload for updating Kurama settings from API / Admin UI."""

    kurama_name: str | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    gemini_api_key: str | None = None
    openai_api_key: str | None = None
    groq_api_key: str | None = None
    anthropic_api_key: str | None = None
    nvidia_api_key: str | None = None
    openai_base_url: str | None = None
    nvidia_base_url: str | None = None
    ollama_base_url: str | None = None
    wake_word_enabled: bool | None = None
    wake_phrases: str | list[str] | None = None
    wake_engine: str | None = None
    picovoice_access_key: str | None = None
    whisper_model: str | None = None
    tts_enabled: bool | None = None
    tts_engine: str | None = None
    tts_voice: str | None = None
    safety_policy: str | None = None
    require_admin_token: bool | None = None
    admin_token: str | None = None
    quick_box_enabled: bool | None = None
    quick_box_hotkey: str | None = None
    quick_box_auto_mic: bool | None = None


class SettingsManager:
    """Loads, updates, and persists settings cleanly without exposing raw secrets."""

    SECRET_FIELDS = {
        "gemini_api_key",
        "openai_api_key",
        "groq_api_key",
        "anthropic_api_key",
        "nvidia_api_key",
        "picovoice_access_key",
        "admin_token",
    }

    def __init__(self, env_path: Path = ENV_PATH, runtime_path: Path = RUNTIME_CONFIG_PATH) -> None:
        self.env_path = env_path
        self.runtime_path = runtime_path
        self._settings = self._load()

    @property
    def settings(self) -> KuramaSettings:
        return self._settings

    def _load(self) -> KuramaSettings:
        file_env: dict[str, Any] = {}
        if self.env_path.exists():
            file_env.update({k.lower(): v for k, v in dotenv_values(self.env_path).items() if v is not None})
        if self.runtime_path.exists():
            try:
                runtime_data = json.loads(self.runtime_path.read_text(encoding="utf-8"))
                if isinstance(runtime_data, dict):
                    for k, v in runtime_data.items():
                        file_env[k.lower()] = v
            except (json.JSONDecodeError, OSError):
                pass
        # Explicit process env variables override file settings when non-empty,
        # except secrets already saved cleanly into .env stay respected on restart.
        for field_name in KuramaSettings.model_fields:
            env_key = field_name.upper()
            if env_key in os.environ and os.environ[env_key] != "":
                if field_name in self.SECRET_FIELDS and str(file_env.get(field_name, "")).strip():
                    continue
                file_env[field_name] = os.environ[env_key]
        return KuramaSettings(_env_file=None, **file_env)

    def update(self, patch: SettingsUpdate) -> KuramaSettings:
        """Apply partial updates and persist non-secret/runtime values."""
        data = self._settings.model_dump()
        updates = patch.model_dump(exclude_none=True)

        if "wake_phrases" in updates and isinstance(updates["wake_phrases"], list):
            updates["wake_phrases"] = ",".join(str(x).strip() for x in updates["wake_phrases"] if str(x).strip())

        for key, value in updates.items():
            # Ignore masked placeholder echoes like "AIz****1234" from UI forms
            if key in self.SECRET_FIELDS and isinstance(value, str) and "****" in value:
                continue
            data[key] = value

        self._settings = KuramaSettings(_env_file=None, **data)
        self._persist(updates)
        return self._settings

    def _persist(self, changed_fields: dict[str, Any]) -> None:
        """Persist non-secret fields to JSON and secrets to .env."""
        non_secrets = {}
        if self.runtime_path.exists():
            try:
                non_secrets = json.loads(self.runtime_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                non_secrets = {}

        secret_updates: dict[str, str] = {}
        for key, value in changed_fields.items():
            if key in self.SECRET_FIELDS:
                if isinstance(value, str) and "****" not in value:
                    secret_updates[key.upper()] = value
            else:
                non_secrets[key] = value

        self.runtime_path.parent.mkdir(parents=True, exist_ok=True)
        self.runtime_path.write_text(json.dumps(non_secrets, indent=2), encoding="utf-8")

        if secret_updates:
            self._write_env_keys(secret_updates)

    def _write_env_keys(self, updates: dict[str, str]) -> None:
        existing_lines: list[str] = []
        if self.env_path.exists():
            existing_lines = self.env_path.read_text(encoding="utf-8").splitlines()
        elif (BASE_DIR / ".env.example").exists():
            existing_lines = (BASE_DIR / ".env.example").read_text(encoding="utf-8").splitlines()

        updated_keys: set[str] = set()
        new_lines: list[str] = []
        for line in existing_lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                k, _ = stripped.split("=", 1)
                k_upper = k.strip().upper()
                if k_upper in updates:
                    new_lines.append(f"{k_upper}={updates[k_upper]}")
                    updated_keys.add(k_upper)
                    continue
            new_lines.append(line)

        for k_upper, val in updates.items():
            if k_upper not in updated_keys:
                new_lines.append(f"{k_upper}={val}")

        self.env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
