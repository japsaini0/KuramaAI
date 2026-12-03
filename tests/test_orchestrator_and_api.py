"""End-to-end API, WebSocket, and Orchestrator tests using FastAPI TestClient."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from kurama.api.server import KuramaRuntime, create_app
from kurama.config import SettingsManager, SettingsUpdate


def _make_runtime(tmp_path: Path) -> KuramaRuntime:
    mgr = SettingsManager(env_path=tmp_path / ".env", runtime_path=tmp_path / "runtime.json")
    mgr.update(SettingsUpdate(tts_enabled=False, wake_word_enabled=False))
    rt = KuramaRuntime(settings_manager=mgr)
    # Override db to isolated temp path
    from kurama.memory import KuramaMemory

    rt.memory = KuramaMemory(tmp_path / "test.db")
    rt.system_tools.memory = rt.memory
    rt.tools.memory = rt.memory
    rt.brain.memory = rt.memory
    return rt


def test_rest_api_and_local_intent_flow(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path)
    app = create_app(runtime=rt, enable_background_tasks=False)

    with TestClient(app) as client:
        assert client.get("/api/health").json()["ok"] is True

        status = client.get("/api/status").json()
        assert status["name"] == "Kurama"
        assert status["active_provider"] == "local_fallback"

        # Web Panel, Admin Panel, and Obsidian Kitsune assets render cleanly
        assert client.get("/").status_code == 200
        assert client.get("/static/app.js").status_code == 200
        assert client.get("/static/assets/kurama-emblem.png").status_code == 200
        assert client.get("/static/assets/baryon-avatar.png").status_code == 200
        assert client.get("/static/assets/kurama-banner.jpg").status_code == 200
        assert client.get("/admin").status_code == 200
        assert client.get("/admin/admin.css").status_code == 200
        assert client.get("/admin/admin.js").status_code == 200
        assert client.get("/admin/assets/kurama-emblem.png").status_code == 200
        assert client.get("/admin/assets/kurama-banner.jpg").status_code == 200

        # Chat in local intent mode calls real get_system_stats tool
        chat_res = client.post("/api/chat", json={"text": "system stats", "source": "web", "speak": False})
        assert chat_res.status_code == 200
        body = chat_res.json()
        assert body["ok"] is True
        assert body["tools"][0]["tool"] == "get_system_stats"
        assert "CPU" in body["reply"]

        # Admin metrics endpoint returns real analytics & system stats
        metrics_res = client.get("/api/admin/metrics")
        assert metrics_res.status_code == 200
        m = metrics_res.json()
        assert m["analytics"]["total_chats"] >= 1
        assert len(m["analytics"]["daily_series"]) == 7
        assert m["analytics"]["total_tool_calls"] >= 1

        # Settings mask keys
        s_res = client.post("/api/settings", json={"openai_api_key": "sk-test-secret-123456"})
        assert s_res.status_code == 200
        s_json = s_res.json()
        assert s_json["keys_configured"]["openai"] is True
        assert "sk-test-secret-123456" not in str(s_json)

        # NVIDIA API key configuration, masking, and UI exposure
        nv_res = client.post("/api/settings", json={"nvidia_api_key": "nvapi-secret-9988", "llm_provider": "nvidia"})
        assert nv_res.status_code == 200
        nv_json = nv_res.json()
        assert nv_json["active_provider"] == "nvidia"
        assert nv_json["effective_model"] == "minimaxai/minimax-m3.1-flash"
        assert nv_json["keys_configured"]["nvidia"] is True
        assert "nvapi-secret-9988" not in str(nv_json)

        assert "ms-nvidia-key" in client.get("/").text
        assert "nvidia_api_key" in client.get("/static/app.js").text


def test_websocket_hello_and_tts_toggle(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path)
    app = create_app(runtime=rt, enable_background_tasks=False)

    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello"
            assert "status" in hello["payload"]

            ws.send_json({"action": "toggle_tts", "payload": {"enabled": True}})
            ev = ws.receive_json()
            assert ev["type"] == "state_change"
            assert ev["payload"]["tts_enabled"] is True
