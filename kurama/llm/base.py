"""Base types and interface for pluggable LLM providers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolSpec:
    """JSON-schema definition for a Kurama system tool."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass
class ToolCall:
    """Normalized tool invocation emitted by an LLM."""

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMMessage:
    """Normalized conversation message passed across providers."""

    role: str  # "system" | "user" | "assistant" | "tool"
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None


@dataclass
class LLMResponse:
    """Normalized response returned from an LLM provider."""

    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    provider: str = "unknown"
    model: str = "unknown"


class BaseLLMProvider(ABC):
    """Abstract base class for Kurama LLM providers."""

    provider_name: str = "base"

    def __init__(self, model: str) -> None:
        self.model = model

    @abstractmethod
    async def generate(
        self,
        messages: list[LLMMessage],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        """Generate assistant text and/or tool calls."""
