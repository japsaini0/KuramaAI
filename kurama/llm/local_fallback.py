"""Zero-API-key Local Intent Provider so Kurama works out of the box before an API key is supplied."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from .base import BaseLLMProvider, LLMMessage, LLMResponse, ToolCall, ToolSpec


class LocalIntentProvider(BaseLLMProvider):
    """Deterministic local command router & formatter when no external LLM API key is set."""

    provider_name = "local_fallback"

    def __init__(self, model: str = "local-intent-v1") -> None:
        super().__init__(model)

    async def generate(
        self,
        messages: list[LLMMessage],
        tools: list[ToolSpec] | None = None,
    ) -> LLMResponse:
        if not messages:
            return LLMResponse(text="Ready when you are.", provider=self.provider_name, model=self.model)

        last = messages[-1]
        if last.role == "tool":
            return LLMResponse(
                text=self._summarize_tool_result(last.name or "tool", last.content),
                provider=self.provider_name,
                model=self.model,
            )

        user_text = last.content.strip()
        lower = re.sub(r"^(hey\s+kurama|ok\s+kurama|hi\s+kurama|kurama)[,:\s]*", "", user_text, flags=re.I).strip()
        if not lower:
            return LLMResponse(
                text="Yes? I am listening. Tell me what to open or check on your PC.",
                provider=self.provider_name,
                model=self.model,
            )

        tool_call = self._match_intent(lower)
        if tool_call:
            return LLMResponse(
                text="",
                tool_calls=[tool_call],
                provider=self.provider_name,
                model=self.model,
            )

        if any(greet in lower.lower() for greet in ("hello", "hi", "hey", "who are you", "what can you do", "help")):
            return LLMResponse(
                text=(
                    "I am Kurama, running in Local Intent Mode (no LLM API key configured yet). "
                    "You can already ask me to open Chrome, Word, or any installed app, check system stats, "
                    "control volume or brightness, take a screenshot, search the web, or run routines. "
                    "Add your Gemini, OpenAI, Groq, Anthropic, or NVIDIA key in Settings when you want full conversational AI."
                ),
                provider=self.provider_name,
                model=self.model,
            )

        return LLMResponse(
            text=(
                f"I'm in Local Intent Mode (waiting for your API key) and didn't recognize \"{lower}\" as a direct system command. "
                "Try commands like 'open chrome', 'open word', 'system stats', 'volume 40', 'take screenshot', or add an API key in Settings for full AI."
            ),
            provider=self.provider_name,
            model=self.model,
        )

    def _match_intent(self, text: str) -> ToolCall | None:
        low = text.lower().strip()
        call_id = f"local_{uuid.uuid4().hex[:10]}"

        # Open URL explicitly
        url_match = re.match(r"^(?:open|go to|visit)\s+(https?://\S+|[a-z0-9.-]+\.(?:com|org|net|io|dev|in|ai)(?:/\S*)?)$", low)
        if url_match:
            url = url_match.group(1)
            if not url.startswith("http"):
                url = f"https://{url}"
            return ToolCall(id=call_id, name="open_url", arguments={"url": url})

        # Web search
        search_match = re.match(r"^(?:search(?:\s+(?:for|google|the web))?|google)\s+(.+)$", text, flags=re.I)
        if search_match:
            return ToolCall(id=call_id, name="web_search", arguments={"query": search_match.group(1).strip()})

        # YouTube shortcut
        yt_match = re.match(r"^open\s+youtube(?:\s+(?:and\s+search|for)\s+(.+))?$", text, flags=re.I)
        if yt_match:
            q = yt_match.group(1)
            if q:
                return ToolCall(id=call_id, name="open_url", arguments={"url": f"https://www.youtube.com/results?search_query={q.strip()}"})
            return ToolCall(id=call_id, name="open_url", arguments={"url": "https://www.youtube.com"})

        # Routines
        routine_match = re.match(r"^(?:run\s+routine|start\s+routine|activate)\s+(.+)$", text, flags=re.I)
        if routine_match:
            return ToolCall(id=call_id, name="run_routine", arguments={"name": routine_match.group(1).strip()})
        if low in ("focus mode", "morning briefing"):
            return ToolCall(id=call_id, name="run_routine", arguments={"name": low})

        # Open / Launch app or folder
        open_match = re.match(r"^(?:open|launch|start|run)\s+(.+)$", text, flags=re.I)
        if open_match:
            target = open_match.group(1).strip().strip("\"'")
            if re.match(r"^[a-zA-Z]:\\", target) or target.lower() in ("downloads", "documents", "desktop"):
                return ToolCall(id=call_id, name="open_path", arguments={"path": target})
            return ToolCall(id=call_id, name="open_app", arguments={"name": target})

        # Close app
        close_match = re.match(r"^(?:close|quit|exit|kill)\s+(.+)$", text, flags=re.I)
        if close_match:
            return ToolCall(id=call_id, name="close_app", arguments={"name": close_match.group(1).strip()})

        # Window management
        focus_match = re.match(r"^(?:focus|switch to|show)\s+(?:window\s+)?(.+)$", text, flags=re.I)
        if focus_match:
            return ToolCall(id=call_id, name="focus_window", arguments={"title": focus_match.group(1).strip()})

        if any(p in low for p in ("list windows", "open windows", "running apps", "what is open", "what's open")):
            return ToolCall(id=call_id, name="list_windows", arguments={})

        # System stats
        if any(p in low for p in ("system stats", "system status", "cpu", "ram", "memory usage", "battery", "pc status")):
            return ToolCall(id=call_id, name="get_system_stats", arguments={})

        # Volume
        if low in ("mute", "mute audio", "mute sound", "mute volume"):
            return ToolCall(id=call_id, name="set_volume", arguments={"muted": True})
        if low in ("unmute", "unmute audio", "unmute sound", "unmute volume"):
            return ToolCall(id=call_id, name="set_volume", arguments={"muted": False})
        vol_num = re.search(r"volume(?:\s+to)?\s+(\d{1,3})", low)
        if vol_num:
            return ToolCall(id=call_id, name="set_volume", arguments={"level": max(0, min(100, int(vol_num.group(1))))})
        if "volume up" in low or "increase volume" in low:
            return ToolCall(id=call_id, name="set_volume", arguments={"delta": 10})
        if "volume down" in low or "decrease volume" in low or "lower volume" in low:
            return ToolCall(id=call_id, name="set_volume", arguments={"delta": -10})

        # Brightness
        bright_num = re.search(r"brightness(?:\s+to)?\s+(\d{1,3})", low)
        if bright_num:
            return ToolCall(id=call_id, name="set_brightness", arguments={"level": max(0, min(100, int(bright_num.group(1))))})

        # Screenshot
        if "screenshot" in low or "capture screen" in low:
            return ToolCall(id=call_id, name="take_screenshot", arguments={})

        # Lock / Power actions
        if "lock screen" in low or "lock pc" in low or low == "lock":
            return ToolCall(id=call_id, name="lock_screen", arguments={})
        if "shut down" in low or "shutdown" in low:
            return ToolCall(id=call_id, name="power_action", arguments={"action": "shutdown"})
        if "restart pc" in low or "reboot" in low:
            return ToolCall(id=call_id, name="power_action", arguments={"action": "restart"})
        if "sleep pc" in low or "put pc to sleep" in low:
            return ToolCall(id=call_id, name="power_action", arguments={"action": "sleep"})

        return None

    def _summarize_tool_result(self, tool_name: str, content: str) -> str:
        try:
            data: Any = json.loads(content)
        except json.JSONDecodeError:
            return content

        if isinstance(data, dict):
            if data.get("cancelled"):
                return f"Cancelled {tool_name} as requested."
            if not data.get("ok", True):
                return data.get("error") or f"Could not complete {tool_name}."
            if "message" in data and data["message"]:
                return str(data["message"])

            if tool_name == "get_system_stats":
                bat = data.get("battery_percent")
                bat_str = f", battery at {bat}%" if bat is not None else ""
                return (
                    f"System status: CPU {data.get('cpu_percent', '?')}%, "
                    f"RAM {data.get('ram_percent', '?')}%, "
                    f"disk {data.get('disk_percent', '?')}%{bat_str}."
                )

        return f"Completed {tool_name}."
