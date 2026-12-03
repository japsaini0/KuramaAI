"""Unified tool registry mapping schemas, risk tiers, and execution through SafetyGate."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Callable

from kurama.config import SettingsManager
from kurama.events import EventBus
from kurama.llm.base import ToolSpec
from kurama.memory import KuramaMemory

from .safety import ConfirmationManager, RiskTier
from .system_tools import SystemTools


@dataclass
class RegisteredTool:
    spec: ToolSpec
    tier: RiskTier
    handler: Callable[..., dict[str, Any]]
    confirm_reason: str = ""


class ToolRegistry:
    """Holds all Windows automation tools and runs them through ConfirmationManager + AuditLog."""

    def __init__(
        self,
        system_tools: SystemTools,
        memory: KuramaMemory,
        confirmations: ConfirmationManager,
        settings_manager: SettingsManager,
        event_bus: EventBus,
    ) -> None:
        self.sys = system_tools
        self.memory = memory
        self.confirmations = confirmations
        self.settings_manager = settings_manager
        self.event_bus = event_bus
        self._tools: dict[str, RegisteredTool] = {}
        self._register_defaults()

    def _register_defaults(self) -> None:
        self.register(
            ToolSpec(
                name="open_app",
                description="Open any installed Windows desktop app, Microsoft Store app, or Start Menu program (e.g., Chrome, Word, Excel, VS Code, Calculator).",
                parameters={
                    "type": "object",
                    "properties": {"name": {"type": "string", "description": "App name or alias such as 'chrome', 'word', 'notepad', 'vs code'."}},
                    "required": ["name"],
                },
            ),
            RiskTier.SAFE,
            lambda name: self.sys.open_app(name=name),
        )
        self.register(
            ToolSpec(
                name="close_app",
                description="Close/terminate a running Windows application by name.",
                parameters={
                    "type": "object",
                    "properties": {"name": {"type": "string", "description": "App or process name to close."}},
                    "required": ["name"],
                },
            ),
            RiskTier.MODERATE,
            lambda name: self.sys.close_app(name=name),
            confirm_reason="Closing a running application may lose unsaved work.",
        )
        self.register(
            ToolSpec(
                name="list_windows",
                description="List currently visible open application windows on Windows.",
                parameters={"type": "object", "properties": {}},
            ),
            RiskTier.SAFE,
            lambda: self.sys.list_windows(),
        )
        self.register(
            ToolSpec(
                name="focus_window",
                description="Bring an open window to the foreground by partial title.",
                parameters={
                    "type": "object",
                    "properties": {"title": {"type": "string", "description": "Part of the window title to focus."}},
                    "required": ["title"],
                },
            ),
            RiskTier.SAFE,
            lambda title: self.sys.focus_window(title=title),
        )
        self.register(
            ToolSpec(
                name="open_url",
                description="Open a web URL in the user's default browser.",
                parameters={
                    "type": "object",
                    "properties": {"url": {"type": "string", "description": "Full URL or domain name."}},
                    "required": ["url"],
                },
            ),
            RiskTier.SAFE,
            lambda url: self.sys.open_url(url=url),
        )
        self.register(
            ToolSpec(
                name="web_search",
                description="Search Google in the user's default browser.",
                parameters={
                    "type": "object",
                    "properties": {"query": {"type": "string", "description": "Search query."}},
                    "required": ["query"],
                },
            ),
            RiskTier.SAFE,
            lambda query: self.sys.web_search(query=query),
        )
        self.register(
            ToolSpec(
                name="open_path",
                description="Open a Windows folder or file path (supports shortcuts like 'downloads', 'documents', 'desktop').",
                parameters={
                    "type": "object",
                    "properties": {"path": {"type": "string", "description": "Folder or file path."}},
                    "required": ["path"],
                },
            ),
            RiskTier.SAFE,
            lambda path: self.sys.open_path(path=path),
        )
        self.register(
            ToolSpec(
                name="get_system_stats",
                description="Get live CPU, RAM, disk, battery, and active window status on this PC.",
                parameters={"type": "object", "properties": {}},
            ),
            RiskTier.SAFE,
            lambda: self.sys.get_system_stats(),
        )
        self.register(
            ToolSpec(
                name="set_volume",
                description="Set system speaker volume (0-100), adjust by delta, or mute/unmute.",
                parameters={
                    "type": "object",
                    "properties": {
                        "level": {"type": "integer", "description": "Exact volume percentage 0-100."},
                        "delta": {"type": "integer", "description": "Relative change such as 10 or -10."},
                        "muted": {"type": "boolean", "description": "True to mute, False to unmute."},
                    },
                },
            ),
            RiskTier.SAFE,
            lambda level=None, delta=None, muted=None: self.sys.set_volume(level=level, delta=delta, muted=muted),
        )
        self.register(
            ToolSpec(
                name="set_brightness",
                description="Set display screen brightness (0-100).",
                parameters={
                    "type": "object",
                    "properties": {"level": {"type": "integer", "description": "Brightness percentage 0-100."}},
                    "required": ["level"],
                },
            ),
            RiskTier.SAFE,
            lambda level: self.sys.set_brightness(level=level),
        )
        self.register(
            ToolSpec(
                name="take_screenshot",
                description="Capture a PNG screenshot of the desktop and save it locally.",
                parameters={
                    "type": "object",
                    "properties": {"filename": {"type": "string", "description": "Optional filename without extension."}},
                },
            ),
            RiskTier.SAFE,
            lambda filename=None: self.sys.take_screenshot(filename=filename),
        )
        self.register(
            ToolSpec(
                name="get_clipboard",
                description="Read text currently stored on the Windows clipboard.",
                parameters={"type": "object", "properties": {}},
            ),
            RiskTier.SAFE,
            lambda: self.sys.get_clipboard(),
        )
        self.register(
            ToolSpec(
                name="set_clipboard",
                description="Copy text to the Windows clipboard.",
                parameters={
                    "type": "object",
                    "properties": {"text": {"type": "string", "description": "Text to copy."}},
                    "required": ["text"],
                },
            ),
            RiskTier.SAFE,
            lambda text: self.sys.set_clipboard(text=text),
        )
        self.register(
            ToolSpec(
                name="type_text",
                description="Type text into whichever application window is currently focused.",
                parameters={
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "Text to type."},
                        "press_enter": {"type": "boolean", "description": "Whether to press Enter afterwards."},
                    },
                    "required": ["text"],
                },
            ),
            RiskTier.MODERATE,
            lambda text, press_enter=False: self.sys.type_text(text=text, press_enter=press_enter),
            confirm_reason="Typing directly into the active window sends keyboard input.",
        )
        self.register(
            ToolSpec(
                name="press_hotkey",
                description="Send a keyboard shortcut combination (e.g., ['ctrl', 'c'] or ['alt', 'tab']).",
                parameters={
                    "type": "object",
                    "properties": {
                        "keys": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Keys to press together.",
                        }
                    },
                    "required": ["keys"],
                },
            ),
            RiskTier.MODERATE,
            lambda keys: self.sys.press_hotkey(keys=keys),
            confirm_reason="Sending hotkeys simulates keyboard shortcuts on the active window.",
        )
        self.register(
            ToolSpec(
                name="lock_screen",
                description="Lock the Windows session immediately.",
                parameters={"type": "object", "properties": {}},
            ),
            RiskTier.MODERATE,
            lambda: self.sys.lock_screen(),
            confirm_reason="Locks your active Windows session.",
        )
        self.register(
            ToolSpec(
                name="save_preference",
                description="Save a persistent user preference or alias for Kurama to remember.",
                parameters={
                    "type": "object",
                    "properties": {
                        "key": {"type": "string"},
                        "value": {"type": "string"},
                    },
                    "required": ["key", "value"],
                },
            ),
            RiskTier.SAFE,
            lambda key, value: self.sys.save_preference(key=key, value=value),
        )
        self.register(
            ToolSpec(
                name="run_routine",
                description="Execute a saved multi-step Kurama routine by name (such as 'focus mode' or 'morning briefing').",
                parameters={
                    "type": "object",
                    "properties": {"name": {"type": "string", "description": "Routine name."}},
                    "required": ["name"],
                },
            ),
            RiskTier.SAFE,
            lambda name: {"ok": True, "routine": name},  # Special-cased async in execute()
        )
        self.register(
            ToolSpec(
                name="run_powershell",
                description="Run a Windows PowerShell command. High-risk: always requires explicit confirmation.",
                parameters={
                    "type": "object",
                    "properties": {"command": {"type": "string", "description": "PowerShell script or command."}},
                    "required": ["command"],
                },
            ),
            RiskTier.HIGH,
            lambda command: self.sys.run_powershell(command=command),
            confirm_reason="Executing arbitrary PowerShell commands can modify system state or files.",
        )
        self.register(
            ToolSpec(
                name="power_action",
                description="Shutdown, restart, or sleep the PC. High-risk: always requires confirmation.",
                parameters={
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["shutdown", "restart", "sleep"],
                            "description": "Power action to perform.",
                        }
                    },
                    "required": ["action"],
                },
            ),
            RiskTier.HIGH,
            lambda action: self.sys.power_action(action=action),
            confirm_reason="Power actions will shut down, restart, or suspend your computer.",
        )

    def register(
        self,
        spec: ToolSpec,
        tier: RiskTier,
        handler: Callable[..., dict[str, Any]],
        confirm_reason: str = "",
    ) -> None:
        self._tools[spec.name] = RegisteredTool(spec=spec, tier=tier, handler=handler, confirm_reason=confirm_reason)

    def specs(self) -> list[ToolSpec]:
        return [item.spec for item in self._tools.values()]

    def list_tools_metadata(self) -> list[dict[str, Any]]:
        return [
            {
                "name": item.spec.name,
                "description": item.spec.description,
                "risk_tier": item.tier.value,
                "parameters": item.spec.parameters,
            }
            for item in self._tools.values()
        ]

    async def execute(self, name: str, arguments: dict[str, Any], source: str = "web") -> dict[str, Any]:
        tool = self._tools.get(name)
        if not tool:
            return {"ok": False, "error": f"Unknown tool '{name}'."}

        if name == "run_routine":
            return await self._execute_routine(str(arguments.get("name", "")), source=source)

        policy = self.settings_manager.settings.safety_policy
        if self.confirmations.requires_confirmation(tool.tier, policy):
            self.event_bus.emit(
                "tool_execution",
                tool=name,
                args=arguments,
                tier=tool.tier.value,
                status="awaiting_confirm",
            )
            approved = await self.confirmations.request_approval(
                tool_name=name,
                arguments=arguments,
                risk_tier=tool.tier,
                reason=tool.confirm_reason or f"Confirm running {name}",
                source=source,
            )
            if not approved:
                self.memory.log_tool(name, arguments, tool.tier.value, "cancelled", "User declined or timed out.", source)
                self.event_bus.emit(
                    "tool_execution",
                    tool=name,
                    args=arguments,
                    tier=tool.tier.value,
                    status="cancelled",
                )
                return {"ok": False, "cancelled": True, "message": f"{name} was cancelled."}

        self.event_bus.emit(
            "tool_execution",
            tool=name,
            args=arguments,
            tier=tool.tier.value,
            status="running",
        )
        try:
            result = await asyncio.to_thread(tool.handler, **arguments)
            status = "success" if result.get("ok", True) else "failed"
            self.memory.log_tool(
                name,
                arguments,
                tool.tier.value,
                status,
                str(result.get("message") or result.get("error") or status),
                source,
            )
            self.event_bus.emit(
                "tool_execution",
                tool=name,
                args=arguments,
                tier=tool.tier.value,
                status=status,
                result=result,
            )
            return result
        except TypeError as exc:
            err = {"ok": False, "error": f"Invalid arguments for {name}: {exc}"}
            self.memory.log_tool(name, arguments, tool.tier.value, "failed", err["error"], source)
            self.event_bus.emit("tool_execution", tool=name, args=arguments, tier=tool.tier.value, status="failed", result=err)
            return err
        except Exception as exc:
            err = {"ok": False, "error": str(exc)}
            self.memory.log_tool(name, arguments, tool.tier.value, "failed", err["error"], source)
            self.event_bus.emit("tool_execution", tool=name, args=arguments, tier=tool.tier.value, status="failed", result=err)
            return err

    async def _execute_routine(self, routine_name: str, source: str) -> dict[str, Any]:
        routine = self.memory.get_routine(routine_name)
        if not routine:
            return {"ok": False, "error": f"Routine '{routine_name}' not found."}

        step_results: list[dict[str, Any]] = []
        for step in routine.get("steps", []):
            tool_name = str(step.get("tool", ""))
            args = step.get("args") or {}
            res = await self.execute(tool_name, args, source=source)
            step_results.append({"tool": tool_name, "result": res})

        return {
            "ok": True,
            "routine": routine["name"],
            "steps_executed": len(step_results),
            "results": step_results,
            "message": f"Executed routine '{routine['name']}' ({len(step_results)} step(s)).",
        }
