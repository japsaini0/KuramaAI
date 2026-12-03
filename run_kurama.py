"""Main entrypoint to launch Kurama daemon + Web Panel + Quick Command Box + System Tray."""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import socket
import sys
import threading
import time
import traceback
import webbrowser

import uvicorn

from kurama.api.server import KuramaRuntime, create_app
from kurama.config import DATA_DIR, SettingsManager
from kurama.quickbox import GlobalHotkeyListener, QuickCommandOverlay
from kurama.tray.app_tray import KuramaTray

LOG_PATH = DATA_DIR / "kurama.log"
_SINGLE_INSTANCE_MUTEX = None


def _ensure_stdio_for_pythonw() -> None:
    """When launched via pythonw.exe (GUI/shortcut), stdout/stderr are None; redirect to log file."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or sys.stderr is None:
        log_file = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_file
        if sys.stderr is None:
            sys.stderr = log_file


def _acquire_single_instance_mutex() -> bool:
    """Return True if this is the primary Kurama daemon instance; False if already running."""
    global _SINGLE_INSTANCE_MUTEX
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, "Local\\KuramaPersonalAIDaemonMutex")
    err = kernel32.GetLastError()
    _SINGLE_INSTANCE_MUTEX = handle
    return err != 183  # ERROR_ALREADY_EXISTS


def _is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex((host, port)) == 0


def _open_browser_when_ready(host: str, port: int, url: str) -> None:
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        if _is_port_open(host, port):
            webbrowser.open(url)
            return
        time.sleep(0.2)
    webbrowser.open(url)


def _wire_quickbox(runtime: KuramaRuntime, host: str, port: int) -> tuple[QuickCommandOverlay, GlobalHotkeyListener]:
    s = runtime.settings_manager.settings

    def _on_submit(prompt: str) -> None:
        loop = runtime.main_loop
        if not loop or not loop.is_running():
            overlay.show_reply("Kurama core is still starting up. Try again in a moment.", is_error=True)
            return
        overlay.show_thinking(prompt)
        fut = asyncio.run_coroutine_threadsafe(
            runtime.brain.process_input(prompt, source="quickbox", speak_reply=True),
            loop,
        )
        try:
            res = fut.result(timeout=90)
            overlay.show_reply(res.get("reply") or "Done.", is_error=not res.get("ok", True))
        except Exception as exc:
            overlay.show_reply(f"Error: {exc}", is_error=True)

    def _on_ptt() -> None:
        runtime.wake_engine.trigger_push_to_talk(
            on_transcribed=lambda text: overlay.show_heard(text),
            on_finished=lambda err_msg: overlay.show_mic_status(err_msg or "Done", listening=False) if err_msg else None,
        )

    def _on_cancel_mic() -> None:
        runtime.wake_engine.cancel_push_to_talk()

    def _on_approval(approval_id: str, approved: bool) -> None:
        loop = runtime.main_loop
        if loop and loop.is_running():
            loop.call_soon_threadsafe(runtime.confirmations.resolve, approval_id, approved)

    overlay = QuickCommandOverlay(
        initial_hotkey=s.quick_box_hotkey,
        auto_mic=s.quick_box_auto_mic,
        panel_url=f"http://{host}:{port}/",
        on_submit=_on_submit,
        on_push_to_talk=_on_ptt,
        on_cancel_mic=_on_cancel_mic,
        on_approval=_on_approval,
    )

    def _on_bus_event(ev) -> None:
        if ev.type == "approval_required":
            overlay.show_approval(ev.payload)
        elif ev.type == "approval_resolved":
            overlay.clear_approval()
        elif ev.type == "transcript" and ev.payload.get("source") == "voice" and ev.payload.get("role") == "assistant":
            if overlay._visible:
                overlay.show_reply(str(ev.payload.get("content") or ""))

    runtime.event_bus.add_sync_listener(_on_bus_event)

    def _on_hotkey_trigger() -> None:
        print(f"Hotkey triggered: {hotkey_listener.spec.canonical}", flush=True)
        overlay.toggle()

    hotkey_listener = GlobalHotkeyListener(
        hotkey=s.quick_box_hotkey,
        on_trigger=_on_hotkey_trigger,
    )
    overlay.start()
    if s.quick_box_enabled:
        hotkey_listener.start()

    runtime.attach_quickbox(overlay, hotkey_listener)
    return overlay, hotkey_listener


def main(argv: list[str] | None = None) -> None:
    _ensure_stdio_for_pythonw()

    parser = argparse.ArgumentParser(description="Run Kurama personal AI daemon")
    parser.add_argument("--host", default=None, help="Bind host (defaults to KURAMA_HOST)")
    parser.add_argument("--port", type=int, default=None, help="Bind port (defaults to KURAMA_PORT)")
    parser.add_argument("--no-tray", action="store_true", help="Run without Windows system tray icon")
    parser.add_argument("--no-quickbox", action="store_true", help="Disable floating Quick Command Box overlay")
    parser.add_argument("--open", action="store_true", help="Open Web Panel in default browser on startup")
    parser.add_argument("--open-admin", action="store_true", help="Open Admin Panel in default browser on startup")
    parser.add_argument("--wake-on", action="store_true", help="Start with Hey Kurama background listening enabled")
    args = parser.parse_args(argv)

    settings_manager = SettingsManager()
    if args.wake_on:
        from kurama.config import SettingsUpdate

        settings_manager.update(SettingsUpdate(wake_word_enabled=True))

    s = settings_manager.settings
    host = args.host or s.kurama_host
    port = args.port or s.kurama_port

    # ── Security: enforce localhost-only binding ──────────────────────────────
    # Kurama stores your API keys locally. It must ONLY bind to 127.0.0.1 or
    # localhost so the keys are never reachable from the network.
    # Pass --host explicitly only if you have a specific controlled reason.
    if host not in ("127.0.0.1", "localhost", "::1"):
        import ctypes as _ctypes
        _ctypes.windll.user32.MessageBoxW(
            0,
            (
                f"Kurama refused to bind to '{host}'.\n\n"
                "For security, Kurama only binds to 127.0.0.1 (localhost).\n"
                "Your API keys are stored locally and must not be network-accessible.\n\n"
                "Remove --host or set KURAMA_HOST=127.0.0.1 in your .env file."
            ),
            "Kurama – Security Warning",
            0x30,  # MB_ICONWARNING
        )
        sys.exit(1)
    target_url = f"http://{host}:{port}/admin" if args.open_admin else f"http://{host}:{port}/"

    if not args.no_tray and (not _acquire_single_instance_mutex() or _is_port_open(host, port)):
        webbrowser.open(target_url)
        return

    runtime = KuramaRuntime(settings_manager=settings_manager)
    app = create_app(runtime=runtime, enable_background_tasks=True)

    overlay: QuickCommandOverlay | None = None
    hotkey_listener: GlobalHotkeyListener | None = None
    if not args.no_quickbox:
        overlay, hotkey_listener = _wire_quickbox(runtime, host, port)

    config = uvicorn.Config(app, host=host, port=port, log_level="info", use_colors=False)
    server = uvicorn.Server(config)

    if args.open or args.open_admin:
        threading.Thread(
            target=_open_browser_when_ready,
            args=(host, port, target_url),
            daemon=True,
        ).start()

    if args.no_tray:
        try:
            server.run()
        finally:
            if hotkey_listener:
                hotkey_listener.stop()
            if overlay:
                overlay.stop()
        return

    server_thread = threading.Thread(target=server.run, daemon=True, name="kurama-http")
    server_thread.start()

    tray = KuramaTray(
        settings_manager=settings_manager,
        event_bus=runtime.event_bus,
        on_toggle_wake=lambda enabled: runtime.wake_engine.apply_toggle(enabled),
        on_push_to_talk=lambda: runtime.wake_engine.trigger_push_to_talk(),
        on_toggle_quickbox=lambda: runtime.toggle_quickbox(),
        on_quit=lambda: setattr(server, "should_exit", True),
    )
    try:
        tray.run_blocking()
    except KeyboardInterrupt:
        pass
    finally:
        server.should_exit = True
        if hotkey_listener:
            hotkey_listener.stop()
        if overlay:
            overlay.stop()
        tray.stop()
        server_thread.join(timeout=3.0)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        _ensure_stdio_for_pythonw()
        traceback.print_exc()
        try:
            ctypes.windll.user32.MessageBoxW(
                0,
                f"Kurama failed to start:\n{exc}\n\nSee log: {LOG_PATH}",
                "Kurama Startup Error",
                0x10,
            )
        except Exception:
            pass
        sys.exit(1)
