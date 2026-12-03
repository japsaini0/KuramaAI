"""Async HTTP implementations for Gemini, OpenAI/Groq/NVIDIA/Ollama, and Anthropic."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx

from .base import BaseLLMProvider, LLMMessage, LLMResponse, ToolCall, ToolSpec


def _parse_args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _raise_for_api_error(res: httpx.Response, provider: str) -> None:
    """Raise a concise, readable error including the provider's JSON error detail."""
    if not res.is_error:
        return
    detail = ""
    try:
        payload = res.json()
        if isinstance(payload, dict):
            err = payload.get("error")
            if isinstance(err, dict):
                detail = str(err.get("message") or err.get("detail") or err.get("status") or "")
            elif isinstance(err, str):
                detail = err
            if not detail:
                detail = str(payload.get("detail") or payload.get("message") or payload.get("title") or "")
    except ValueError:
        detail = res.text.strip()
    detail = (detail or res.reason_phrase or "Request failed").strip()
    raise RuntimeError(f"{provider} HTTP {res.status_code}: {detail}")


class GeminiProvider(BaseLLMProvider):
    """Google Gemini API provider with native function calling."""

    provider_name = "gemini"

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash") -> None:
        super().__init__(model)
        self.api_key = api_key

    async def generate(
        self,
        messages: list[LLMMessage],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        system_parts: list[dict[str, str]] = []
        contents: list[dict[str, Any]] = []

        for msg in messages:
            if msg.role == "system":
                if msg.content:
                    system_parts.append({"text": msg.content})
            elif msg.role == "user":
                contents.append({"role": "user", "parts": [{"text": msg.content}]})
            elif msg.role == "assistant":
                parts: list[dict[str, Any]] = []
                if msg.content:
                    parts.append({"text": msg.content})
                for tc in msg.tool_calls:
                    parts.append({"functionCall": {"name": tc.name, "args": tc.arguments}})
                if parts:
                    contents.append({"role": "model", "parts": parts})
            elif msg.role == "tool":
                try:
                    resp_obj = json.loads(msg.content) if msg.content else {}
                except json.JSONDecodeError:
                    resp_obj = {"output": msg.content}
                if not isinstance(resp_obj, dict):
                    resp_obj = {"output": resp_obj}
                contents.append(
                    {
                        "role": "user",
                        "parts": [
                            {
                                "functionResponse": {
                                    "name": msg.name or "tool",
                                    "response": resp_obj,
                                }
                            }
                        ],
                    }
                )

        body: dict[str, Any] = {"contents": contents}
        if system_parts:
            body["systemInstruction"] = {"parts": system_parts}
        if tools:
            body["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": t.name,
                            "description": t.description,
                            "parameters": t.parameters,
                        }
                        for t in tools
                    ]
                }
            ]

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        async with httpx.AsyncClient(timeout=45.0) as client:
            res = await client.post(url, params={"key": self.api_key}, json=body)
            _raise_for_api_error(res, self.provider_name)
            data = res.json()

        candidates = data.get("candidates") or []
        if not candidates:
            return LLMResponse(text="I didn't receive a response from Gemini.", provider=self.provider_name, model=self.model)

        parts = candidates[0].get("content", {}).get("parts", [])
        text_chunks: list[str] = []
        tool_calls: list[ToolCall] = []
        for part in parts:
            if "text" in part:
                text_chunks.append(part["text"])
            elif "functionCall" in part:
                fc = part["functionCall"]
                tool_calls.append(
                    ToolCall(
                        id=f"call_{uuid.uuid4().hex[:12]}",
                        name=fc.get("name", ""),
                        arguments=_parse_args(fc.get("args")),
                    )
                )

        return LLMResponse(
            text="\n".join(text_chunks).strip(),
            tool_calls=tool_calls,
            provider=self.provider_name,
            model=self.model,
        )


class OpenAICompatProvider(BaseLLMProvider):
    """OpenAI, Groq, NVIDIA NIM, OpenRouter, or local Ollama OpenAI-compatible provider."""

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str = "https://api.openai.com/v1",
        provider_name: str = "openai",
    ) -> None:
        super().__init__(model)
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.provider_name = provider_name

    async def generate(
        self,
        messages: list[LLMMessage],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        formatted_msgs: list[dict[str, Any]] = []
        for msg in messages:
            if msg.role == "tool":
                formatted_msgs.append(
                    {
                        "role": "tool",
                        "tool_call_id": msg.tool_call_id or "call_0",
                        "content": msg.content,
                    }
                )
            elif msg.role == "assistant" and msg.tool_calls:
                formatted_msgs.append(
                    {
                        "role": "assistant",
                        "content": msg.content or None,
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {
                                    "name": tc.name,
                                    "arguments": json.dumps(tc.arguments),
                                },
                            }
                            for tc in msg.tool_calls
                        ],
                    }
                )
            else:
                formatted_msgs.append({"role": msg.role, "content": msg.content})

        body: dict[str, Any] = {
            "model": self.model,
            "messages": formatted_msgs,
            "temperature": 0.3,
        }
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in tools
            ]
            body["tool_choice"] = "auto"

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        url = f"{self.base_url}/chat/completions"
        async with httpx.AsyncClient(timeout=45.0) as client:
            res = await client.post(url, headers=headers, json=body)
            _raise_for_api_error(res, self.provider_name)
            data = res.json()

        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message", {})
        text = (message.get("content") or "").strip()
        tool_calls: list[ToolCall] = []

        for tc in message.get("tool_calls") or []:
            fn = tc.get("function") or {}
            tool_calls.append(
                ToolCall(
                    id=tc.get("id") or f"call_{uuid.uuid4().hex[:12]}",
                    name=fn.get("name", ""),
                    arguments=_parse_args(fn.get("arguments")),
                )
            )
        if not text and not tool_calls:
            text = (message.get("reasoning_content") or message.get("reasoning") or "").strip()

        return LLMResponse(
            text=text,
            tool_calls=tool_calls,
            provider=self.provider_name,
            model=self.model,
        )


class AnthropicProvider(BaseLLMProvider):
    """Anthropic Claude Messages API provider."""

    provider_name = "anthropic"

    def __init__(self, api_key: str, model: str = "claude-3-5-sonnet-latest") -> None:
        super().__init__(model)
        self.api_key = api_key

    async def generate(
        self,
        messages: list[LLMMessage],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        system_prompt = "\n\n".join(m.content for m in messages if m.role == "system" and m.content)
        anthropic_msgs: list[dict[str, Any]] = []

        for msg in messages:
            if msg.role == "system":
                continue
            if msg.role == "user":
                anthropic_msgs.append({"role": "user", "content": msg.content})
            elif msg.role == "assistant":
                blocks: list[dict[str, Any]] = []
                if msg.content:
                    blocks.append({"type": "text", "text": msg.content})
                for tc in msg.tool_calls:
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": tc.id,
                            "name": tc.name,
                            "input": tc.arguments,
                        }
                    )
                anthropic_msgs.append({"role": "assistant", "content": blocks or msg.content})
            elif msg.role == "tool":
                anthropic_msgs.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": msg.tool_call_id or "call_0",
                                "content": msg.content,
                            }
                        ],
                    }
                )

        body: dict[str, Any] = {
            "model": self.model,
            "max_tokens": 1024,
            "messages": anthropic_msgs,
        }
        if system_prompt:
            body["system"] = system_prompt
        if tools:
            body["tools"] = [
                {
                    "name": t.name,
                    "description": t.description,
                    "input_schema": t.parameters,
                }
                for t in tools
            ]

        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        async with httpx.AsyncClient(timeout=45.0) as client:
            res = await client.post("https://api.anthropic.com/v1/messages", headers=headers, json=body)
            _raise_for_api_error(res, self.provider_name)
            data = res.json()

        text_chunks: list[str] = []
        tool_calls: list[ToolCall] = []
        for block in data.get("content") or []:
            if block.get("type") == "text":
                text_chunks.append(block.get("text", ""))
            elif block.get("type") == "tool_use":
                tool_calls.append(
                    ToolCall(
                        id=block.get("id") or f"call_{uuid.uuid4().hex[:12]}",
                        name=block.get("name", ""),
                        arguments=_parse_args(block.get("input")),
                    )
                )

        return LLMResponse(
            text="\n".join(text_chunks).strip(),
            tool_calls=tool_calls,
            provider=self.provider_name,
            model=self.model,
        )
