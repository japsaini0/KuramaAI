"""Kurama Core Orchestrator: unified brain loop for Voice, Web Panel, and CLI."""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

from kurama.automation.app_index import WindowsAppIndex
from kurama.automation.registry import ToolRegistry
from kurama.automation.safety import ConfirmationManager
from kurama.config import SettingsManager
from kurama.events import EventBus
from kurama.llm.base import LLMMessage
from kurama.llm.factory import build_provider
from kurama.memory import KuramaMemory
from kurama.voice.tts import TTSEngine


class KuramaBrain:
    """Central coordinator managing state, reasoning, tool execution, and speech output."""

    def __init__(
        self,
        settings_manager: SettingsManager,
        memory: KuramaMemory,
        app_index: WindowsAppIndex,
        confirmations: ConfirmationManager,
        tools: ToolRegistry,
        event_bus: EventBus,
        tts: TTSEngine,
    ) -> None:
        self.settings_manager = settings_manager
        self.memory = memory
        self.app_index = app_index
        self.confirmations = confirmations
        self.tools = tools
        self.event_bus = event_bus
        self.tts = tts

        self._state: str = "idle"
        self._chat_lock = asyncio.Lock()
        self._wake_engine: Any = None

    @property
    def state(self) -> str:
        return self._state

    def attach_wake_engine(self, wake_engine: Any) -> None:
        self._wake_engine = wake_engine

    def set_state(self, state: str, detail: str = "") -> None:
        self._state = state
        s = self.settings_manager.settings
        self.event_bus.emit(
            "state_change",
            state=state,
            detail=detail,
            wake_word_enabled=s.wake_word_enabled,
            tts_enabled=s.tts_enabled,
            active_provider=s.resolve_active_provider(),
            effective_model=s.default_model_for(s.resolve_active_provider()),
        )

    def get_status(self) -> dict[str, Any]:
        s = self.settings_manager.settings
        active_provider = s.resolve_active_provider()
        mic_info = self._wake_engine.status_dict() if self._wake_engine else {"mic_active": False, "last_error": ""}
        return {
            "name": s.kurama_name,
            "state": self._state,
            "wake_word_enabled": s.wake_word_enabled,
            "tts_enabled": s.tts_enabled,
            "active_provider": active_provider,
            "effective_model": s.default_model_for(active_provider),
            "apps_indexed": len(self.app_index.apps),
            "pending_approvals": self.confirmations.list_pending(),
            "voice": mic_info,
        }

    def _build_system_prompt(self) -> str:
        s = self.settings_manager.settings
        prefs = self.memory.get_preferences()
        aliases = self.memory.get_aliases()
        routines = [r["name"] for r in self.memory.list_routines()]

        pref_lines = "\n".join(f"- {k}: {v}" for k, v in prefs.items()) or "- none saved yet"
        alias_sample = ", ".join(f"{k}->{v}" for k, v in list(aliases.items())[:15])
        routine_list = ", ".join(routines) or "none"

        return (
            f"You are {s.kurama_name}, a sharp, calm, loyal personal Windows AI assistant inspired by Jarvis.\n"
            "Rules:\n"
            "1. When the user asks to open/close apps, check PC status, control volume/brightness, open URLs, "
            "run routines, or automate Windows, use the provided tools directly.\n"
            "2. Keep responses concise, clear, and natural — especially for voice commands.\n"
            "3. Never fabricate tool results. If a tool failed or was cancelled, tell the user honestly.\n"
            "4. For high-risk actions (power_action, run_powershell), inform the user confirmation is required.\n\n"
            f"Known user preferences:\n{pref_lines}\n"
            f"Sample app aliases: {alias_sample}\n"
            f"Available routines: {routine_list}\n"
        )

    async def process_input(
        self,
        text: str,
        source: str = "web",
        session_id: str = "default",
        speak_reply: bool = True,
    ) -> dict[str, Any]:
        cleaned = text.strip()
        if not cleaned:
            return {"ok": False, "reply": "", "error": "Empty prompt."}

        # Voice confirmation shortcut when a Tier 3 action is awaiting approval
        if self.confirmations.list_pending():
            low = re.sub(r"[.!?\s]+$", "", cleaned.lower())
            if low in ("confirm", "yes", "approve", "proceed", "do it", "yes confirm"):
                self.confirmations.resolve_latest(True)
                return {"ok": True, "reply": "Confirmed.", "source": source}
            if low in ("cancel", "no", "deny", "abort", "stop"):
                self.confirmations.resolve_latest(False)
                return {"ok": True, "reply": "Cancelled.", "source": source}

        async with self._chat_lock:
            started_at = time.perf_counter()
            user_msg = self.memory.add_message("user", cleaned, source=source, session_id=session_id)
            self.event_bus.emit("transcript", **user_msg)

            self.set_state("thinking", detail=cleaned[:80])
            provider = build_provider(self.settings_manager.settings)
            tool_specs = self.tools.specs()

            history = self.memory.get_messages(limit=14, session_id=session_id)
            llm_messages: list[LLMMessage] = [LLMMessage(role="system", content=self._build_system_prompt())]
            for item in history:
                role = item["role"] if item["role"] in ("user", "assistant") else "assistant"
                llm_messages.append(LLMMessage(role=role, content=item["content"]))

            executed_tools: list[dict[str, Any]] = []
            final_reply = ""

            try:
                for _ in range(5):
                    response = await provider.generate(llm_messages, tools=tool_specs)
                    if not response.tool_calls:
                        final_reply = response.text or "Done."
                        break

                    llm_messages.append(
                        LLMMessage(
                            role="assistant",
                            content=response.text,
                            tool_calls=response.tool_calls,
                        )
                    )

                    for tc in response.tool_calls:
                        result = await self.tools.execute(tc.name, tc.arguments, source=source)
                        executed_tools.append({"tool": tc.name, "args": tc.arguments, "result": result})
                        llm_messages.append(
                            LLMMessage(
                                role="tool",
                                tool_call_id=tc.id,
                                name=tc.name,
                                content=json.dumps(result, ensure_ascii=False),
                            )
                        )
                else:
                    final_reply = "Completed the requested actions."
            except Exception as exc:
                final_reply = f"I ran into an error talking to {provider.provider_name}: {exc}"

            latency_ms = round((time.perf_counter() - started_at) * 1000, 1)
            assistant_msg = self.memory.add_message(
                "assistant",
                final_reply,
                source=source,
                session_id=session_id,
                metadata={"tools": executed_tools, "provider": provider.provider_name, "latency_ms": latency_ms},
            )
            self.event_bus.emit("transcript", **assistant_msg)

            if speak_reply and self.settings_manager.settings.tts_enabled:
                self.set_state("speaking")
                await self.tts.speak(final_reply)

            self._restore_idle_state()
            return {
                "ok": True,
                "reply": final_reply,
                "tools": executed_tools,
                "provider": provider.provider_name,
                "message": assistant_msg,
            }

    def _restore_idle_state(self) -> None:
        if self.settings_manager.settings.wake_word_enabled and self._wake_engine and self._wake_engine.is_running:
            self.set_state("listening_wake")
        else:
            self.set_state("idle")
