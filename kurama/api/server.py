"""FastAPI application, REST endpoints, WebSocket hub, and static UI mounts for Kurama."""

from __future__ import annotations

import asyncio
import contextlib
import time
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from kurama.automation.app_index import WindowsAppIndex
from kurama.automation.registry import ToolRegistry
from kurama.automation.safety import ConfirmationManager
from kurama.automation.system_tools import SCREENSHOTS_DIR, SystemTools
from kurama.config import BASE_DIR, SettingsManager, SettingsUpdate
from kurama.core.orchestrator import KuramaBrain
from kurama.events import EventBus
from kurama.memory import KuramaMemory
from kurama.voice.stt import LocalWhisperSTT
from kurama.voice.tts import TTSEngine
from kurama.voice.wake_engine import WakeWordEngine

FRONTEND_STATIC_DIR = BASE_DIR / "frontend" / "static"
FRONTEND_ADMIN_DIR = BASE_DIR / "frontend" / "admin"


class ChatRequest(BaseModel):
    text: str
    source: str = "web"
    session_id: str = "default"
    speak: bool = True


class ToggleRequest(BaseModel):
    enabled: bool


class ApprovalDecisionRequest(BaseModel):
    approved: bool


class AliasRequest(BaseModel):
    alias: str
    target: str


class PreferenceRequest(BaseModel):
    key: str
    value: str


class RoutineRequest(BaseModel):
    name: str
    description: str = ""
    steps: list[dict[str, Any]]


class KuramaRuntime:
    """Wires together all Kurama subsystems in one lifecycle container."""

    def __init__(self, settings_manager: SettingsManager | None = None) -> None:
        self.started_at = time.time()
        self.settings_manager = settings_manager or SettingsManager()
        s = self.settings_manager.settings
        self.event_bus = EventBus()
        self.memory = KuramaMemory(s.db_path)
        self.app_index = WindowsAppIndex()
        self.system_tools = SystemTools(self.app_index, self.memory)
        self.confirmations = ConfirmationManager(self.event_bus)
        self.tools = ToolRegistry(
            system_tools=self.system_tools,
            memory=self.memory,
            confirmations=self.confirmations,
            settings_manager=self.settings_manager,
            event_bus=self.event_bus,
        )
        self.stt = LocalWhisperSTT(model_size=s.whisper_model)
        self.tts = TTSEngine(self.settings_manager, self.event_bus)
        self.brain = KuramaBrain(
            settings_manager=self.settings_manager,
            memory=self.memory,
            app_index=self.app_index,
            confirmations=self.confirmations,
            tools=self.tools,
            event_bus=self.event_bus,
            tts=self.tts,
        )
        self.wake_engine = WakeWordEngine(
            settings_manager=self.settings_manager,
            event_bus=self.event_bus,
            stt=self.stt,
            tts=self.tts,
            on_command=self._handle_voice_command,
            on_state=self.brain.set_state,
        )
        self.brain.attach_wake_engine(self.wake_engine)
        self.main_loop: asyncio.AbstractEventLoop | None = None
        self._quick_overlay: Any = None
        self._hotkey_listener: Any = None

    def attach_quickbox(self, overlay: Any, hotkey_listener: Any) -> None:
        self._quick_overlay = overlay
        self._hotkey_listener = hotkey_listener

    def toggle_quickbox(self) -> bool:
        if self._quick_overlay is not None:
            self._quick_overlay.toggle()
            return True
        return False

    def sync_quickbox_settings(self) -> None:
        s = self.settings_manager.settings
        if self._quick_overlay is not None:
            self._quick_overlay.update_config(s.quick_box_hotkey, s.quick_box_auto_mic)
        if self._hotkey_listener is not None:
            self._hotkey_listener.update_config(s.quick_box_enabled, s.quick_box_hotkey)

    async def _handle_voice_command(self, text: str) -> dict[str, Any]:
        return await self.brain.process_input(text, source="voice", speak_reply=True)


def create_app(runtime: KuramaRuntime | None = None, enable_background_tasks: bool = True) -> FastAPI:
    rt = runtime or KuramaRuntime()

    async def _require_admin_auth(x_kurama_token: str | None = Header(default=None)) -> None:
        s = rt.settings_manager.settings
        if s.require_admin_token and s.admin_token.strip():
            if x_kurama_token != s.admin_token.strip():
                raise HTTPException(status_code=401, detail="Invalid or missing X-Kurama-Token header.")

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        loop = asyncio.get_running_loop()
        rt.main_loop = loop
        rt.event_bus.bind_loop(loop)
        rt.wake_engine.bind_loop(loop)

        telemetry_task: asyncio.Task[None] | None = None
        if enable_background_tasks:
            # Index installed Windows apps without delaying HTTP server readiness
            asyncio.create_task(asyncio.to_thread(rt.app_index.refresh))
            if rt.settings_manager.settings.wake_word_enabled:
                asyncio.create_task(asyncio.to_thread(rt.wake_engine.start))

            async def _telemetry_loop() -> None:
                while True:
                    await asyncio.sleep(2.5)
                    if rt.event_bus._subscribers:
                        stats = await asyncio.to_thread(rt.system_tools.get_system_stats)
                        rt.event_bus.emit("system_metrics", **stats)

            telemetry_task = asyncio.create_task(_telemetry_loop())

        try:
            yield
        finally:
            if telemetry_task:
                telemetry_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await telemetry_task
            rt.wake_engine.stop()
            rt.tts.stop()

    app = FastAPI(title="Kurama Personal AI", version="0.1.0", lifespan=lifespan)
    app.state.runtime = rt

    # ── API Security: restrict cross-origin access to localhost only ──────────
    # API keys are stored locally and must NEVER be reachable from external
    # origins.  Only requests from localhost / 127.0.0.1 are permitted.
    # When running as a packaged .exe, the front-end is served by the same
    # process, so no cross-origin access is needed at all.
    _port = rt.settings_manager.settings.kurama_port
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            # Bundled / production: same-origin (served from this process)
            f"http://127.0.0.1:{_port}",
            f"http://localhost:{_port}",
            # Dev servers (Vite / Next) – local machine only
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # --- Health & Status ---

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "name": rt.settings_manager.settings.kurama_name}

    @app.get("/api/status")
    async def get_status() -> dict[str, Any]:
        status = rt.brain.get_status()
        status["stats"] = await asyncio.to_thread(rt.system_tools.get_system_stats)
        return status

    # --- Settings & API Keys ---

    @app.get("/api/settings", dependencies=[Depends(_require_admin_auth)])
    async def get_settings() -> dict[str, Any]:
        return rt.settings_manager.settings.to_public_dict()

    @app.post("/api/settings", dependencies=[Depends(_require_admin_auth)])
    async def update_settings(patch: SettingsUpdate) -> dict[str, Any]:
        if patch.quick_box_hotkey is not None:
            from kurama.quickbox.hotkey import parse_hotkey

            try:
                patch.quick_box_hotkey = parse_hotkey(patch.quick_box_hotkey).canonical
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"Invalid shortcut: {exc}") from exc

        prev_wake = rt.settings_manager.settings.wake_word_enabled
        updated = rt.settings_manager.update(patch)
        if patch.whisper_model and patch.whisper_model != rt.stt.model_size:
            rt.stt = LocalWhisperSTT(model_size=updated.whisper_model)
            rt.wake_engine.stt = rt.stt
        if patch.wake_word_enabled is not None and updated.wake_word_enabled != prev_wake:
            if updated.wake_word_enabled:
                await asyncio.to_thread(rt.wake_engine.start)
            else:
                await asyncio.to_thread(rt.wake_engine.stop)
        if patch.quick_box_enabled is not None or patch.quick_box_hotkey is not None or patch.quick_box_auto_mic is not None:
            rt.sync_quickbox_settings()
        rt.brain.set_state(rt.brain.state, detail="settings_updated")
        return updated.to_public_dict()

    @app.post("/api/quickbox/toggle")
    async def toggle_quickbox() -> dict[str, Any]:
        shown = rt.toggle_quickbox()
        return {
            "ok": shown,
            "hotkey": rt.settings_manager.settings.quick_box_hotkey,
            "enabled": rt.settings_manager.settings.quick_box_enabled,
        }

    # --- Voice Controls ---

    @app.post("/api/voice/toggle")
    async def toggle_voice(body: ToggleRequest) -> dict[str, Any]:
        voice_status = await asyncio.to_thread(rt.wake_engine.apply_toggle, body.enabled)
        return {
            "ok": True,
            "wake_word_enabled": rt.settings_manager.settings.wake_word_enabled,
            "voice": voice_status,
            "status": rt.brain.get_status(),
        }

    @app.post("/api/voice/tts")
    async def toggle_tts(body: ToggleRequest) -> dict[str, Any]:
        rt.settings_manager.update(SettingsUpdate(tts_enabled=body.enabled))
        if not body.enabled:
            rt.tts.stop()
        rt.brain.set_state(rt.brain.state)
        return {"ok": True, "tts_enabled": body.enabled}

    @app.post("/api/voice/push-to-talk")
    async def push_to_talk() -> dict[str, Any]:
        rt.wake_engine.trigger_push_to_talk()
        return {"ok": True, "message": "Listening for a single voice command."}

    @app.post("/api/voice/stop-speaking")
    async def stop_speaking() -> dict[str, Any]:
        rt.tts.stop()
        return {"ok": True}

    # --- Chat & History ---

    @app.post("/api/chat")
    async def chat(req: ChatRequest) -> dict[str, Any]:
        return await rt.brain.process_input(
            req.text,
            source=req.source,
            session_id=req.session_id,
            speak_reply=req.speak,
        )

    @app.get("/api/history")
    async def get_history(limit: int = 50, session_id: str = "default") -> dict[str, Any]:
        return {"items": rt.memory.get_messages(limit=limit, session_id=session_id)}

    @app.delete("/api/history")
    async def clear_history(session_id: str = "default") -> dict[str, Any]:
        rt.memory.clear_messages(session_id=session_id)
        rt.event_bus.emit("history_cleared", session_id=session_id)
        return {"ok": True}

    # --- Apps & Aliases ---

    @app.get("/api/apps")
    async def list_apps(q: str = "") -> dict[str, Any]:
        apps = rt.app_index.apps
        if not apps:
            apps = await asyncio.to_thread(rt.app_index.refresh)
        if q.strip():
            needle = q.strip().lower()
            apps = [a for a in apps if needle in a.name.lower() or needle in a.exe_name.lower()]
        return {
            "count": len(apps),
            "apps": [a.to_dict() for a in apps[:200]],
            "aliases": rt.memory.get_aliases(),
        }

    @app.post("/api/apps/reindex")
    async def reindex_apps() -> dict[str, Any]:
        apps = await asyncio.to_thread(rt.app_index.refresh)
        return {"ok": True, "count": len(apps)}

    @app.get("/api/aliases")
    async def get_aliases() -> dict[str, Any]:
        return {"aliases": rt.memory.get_aliases()}

    @app.post("/api/aliases", dependencies=[Depends(_require_admin_auth)])
    async def save_alias(body: AliasRequest) -> dict[str, Any]:
        rt.memory.set_alias(body.alias, body.target)
        return {"ok": True, "aliases": rt.memory.get_aliases()}

    @app.delete("/api/aliases/{alias}", dependencies=[Depends(_require_admin_auth)])
    async def remove_alias(alias: str) -> dict[str, Any]:
        deleted = rt.memory.delete_alias(alias)
        return {"ok": deleted, "aliases": rt.memory.get_aliases()}

    # --- Routines ---

    @app.get("/api/routines")
    async def list_routines() -> dict[str, Any]:
        return {"routines": rt.memory.list_routines()}

    @app.post("/api/routines", dependencies=[Depends(_require_admin_auth)])
    async def save_routine(body: RoutineRequest) -> dict[str, Any]:
        routine = rt.memory.save_routine(body.name, body.description, body.steps)
        return {"ok": True, "routine": routine}

    @app.post("/api/routines/{name}/run")
    async def run_routine(name: str) -> dict[str, Any]:
        return await rt.tools.execute("run_routine", {"name": name}, source="web")

    @app.delete("/api/routines/{name}", dependencies=[Depends(_require_admin_auth)])
    async def delete_routine(name: str) -> dict[str, Any]:
        return {"ok": rt.memory.delete_routine(name)}

    # --- Preferences, Tools, Audit & Approvals ---

    @app.get("/api/preferences")
    async def list_preferences() -> dict[str, Any]:
        return {"preferences": rt.memory.get_preferences()}

    @app.post("/api/preferences")
    async def set_preference(body: PreferenceRequest) -> dict[str, Any]:
        rt.memory.set_preference(body.key, body.value)
        return {"ok": True, "preferences": rt.memory.get_preferences()}

    @app.delete("/api/preferences/{key}")
    async def delete_preference(key: str) -> dict[str, Any]:
        return {"ok": rt.memory.delete_preference(key)}

    @app.get("/api/tools")
    async def list_tools() -> dict[str, Any]:
        return {"tools": rt.tools.list_tools_metadata()}

    @app.get("/api/audit", dependencies=[Depends(_require_admin_auth)])
    async def get_audit(limit: int = 50) -> dict[str, Any]:
        return {"items": rt.memory.get_audit_log(limit=limit)}

    @app.get("/api/admin/metrics", dependencies=[Depends(_require_admin_auth)])
    async def get_admin_metrics() -> dict[str, Any]:
        analytics = await asyncio.to_thread(rt.memory.get_admin_analytics)
        stats = await asyncio.to_thread(rt.system_tools.get_system_stats)
        status = rt.brain.get_status()
        uptime_seconds = max(0, int(time.time() - rt.started_at))
        return {
            "uptime_seconds": uptime_seconds,
            "status": status,
            "system_stats": stats,
            "analytics": analytics,
            "settings": rt.settings_manager.settings.to_public_dict(),
        }

    @app.post("/api/admin/restart-voice", dependencies=[Depends(_require_admin_auth)])
    async def restart_voice() -> dict[str, Any]:
        await asyncio.to_thread(rt.wake_engine.stop)
        if rt.settings_manager.settings.wake_word_enabled:
            started = await asyncio.to_thread(rt.wake_engine.start)
            return {"ok": started, "voice": rt.wake_engine.status_dict()}
        return {"ok": True, "voice": rt.wake_engine.status_dict()}

    @app.get("/api/approvals")
    async def get_approvals() -> dict[str, Any]:
        return {"pending": rt.confirmations.list_pending()}

    @app.post("/api/approvals/{approval_id}")
    async def decide_approval(approval_id: str, body: ApprovalDecisionRequest) -> dict[str, Any]:
        ok = rt.confirmations.resolve(approval_id, body.approved)
        if not ok:
            raise HTTPException(status_code=404, detail="Approval ID not found or already resolved.")
        return {"ok": True, "id": approval_id, "approved": body.approved}

    @app.get("/api/screenshots/{filename}")
    async def get_screenshot(filename: str) -> FileResponse:
        safe = Path(filename).name
        target = SCREENSHOTS_DIR / safe
        if not target.exists():
            raise HTTPException(status_code=404, detail="Screenshot not found.")
        return FileResponse(target, media_type="image/png")

    # --- WebSocket Stream ---

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        await websocket.accept()
        queue = rt.event_bus.subscribe()

        async def _send_events() -> None:
            await websocket.send_json(
                {
                    "type": "hello",
                    "payload": {
                        "status": rt.brain.get_status(),
                        "history": rt.memory.get_messages(limit=30),
                        "approvals": rt.confirmations.list_pending(),
                        "recent_events": rt.event_bus.recent_events(limit=15),
                    },
                }
            )
            while True:
                ev = await queue.get()
                await websocket.send_json(ev.to_dict())

        sender_task = asyncio.create_task(_send_events())
        try:
            while True:
                msg = await websocket.receive_json()
                action = str(msg.get("action") or msg.get("type") or "")
                payload = msg.get("payload") if isinstance(msg.get("payload"), dict) else msg

                if action == "send_message":
                    text = str(payload.get("text") or "").strip()
                    speak = bool(payload.get("speak", True))
                    if text:
                        asyncio.create_task(rt.brain.process_input(text, source="web", speak_reply=speak))
                elif action == "toggle_wake_word":
                    enabled = bool(payload.get("enabled"))
                    await asyncio.to_thread(rt.wake_engine.apply_toggle, enabled)
                elif action == "toggle_tts":
                    enabled = bool(payload.get("enabled"))
                    rt.settings_manager.update(SettingsUpdate(tts_enabled=enabled))
                    if not enabled:
                        rt.tts.stop()
                    rt.brain.set_state(rt.brain.state)
                elif action == "trigger_listen":
                    rt.wake_engine.trigger_push_to_talk()
                elif action == "stop_speaking":
                    rt.tts.stop()
                elif action == "confirm_action":
                    aid = str(payload.get("id") or "")
                    approved = bool(payload.get("approved"))
                    rt.confirmations.resolve(aid, approved)
        except WebSocketDisconnect:
            pass
        finally:
            sender_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sender_task
            rt.event_bus.unsubscribe(queue)

    # --- Web Panel (/) & Custom Admin Panel UI Slot (/admin) ---

    if FRONTEND_STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(FRONTEND_STATIC_DIR)), name="static")

    @app.get("/", response_model=None)
    async def serve_web_panel() -> FileResponse | HTMLResponse:
        index = FRONTEND_STATIC_DIR / "index.html"
        if index.exists():
            return FileResponse(index)
        return HTMLResponse("<h1>Kurama Core Online</h1><p>Frontend static files missing.</p>")

    @app.get("/admin", response_model=None)
    @app.get("/admin/", response_model=None)
    async def serve_admin_panel() -> FileResponse | HTMLResponse:
        index = FRONTEND_STATIC_DIR / "index.html"
        if index.exists():
            return FileResponse(index)
        return HTMLResponse("<h1>Kurama Core Online</h1>")

    if FRONTEND_ADMIN_DIR.exists():
        app.mount("/admin", StaticFiles(directory=str(FRONTEND_ADMIN_DIR), html=True), name="admin")

    return app
