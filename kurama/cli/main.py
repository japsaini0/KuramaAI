"""Optional Terminal CLI for Kurama (connects to the local HTTP daemon)."""

from __future__ import annotations

import argparse
import json
import sys

import httpx
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

console = Console()


def _base_url(host: str, port: int) -> str:
    return f"http://{host}:{port}"


def cmd_ask(base_url: str, prompt: str) -> int:
    try:
        res = httpx.post(f"{base_url}/api/chat", json={"text": prompt, "source": "cli", "speak": True}, timeout=60.0)
        res.raise_for_status()
        data = res.json()
        console.print(Panel(data.get("reply", ""), title="Kurama", border_style="yellow"))
        return 0
    except Exception as exc:
        console.print(f"[red]Failed to reach Kurama at {base_url}: {exc}[/red]")
        return 1


def cmd_status(base_url: str) -> int:
    try:
        res = httpx.get(f"{base_url}/api/status", timeout=10.0)
        res.raise_for_status()
        data = res.json()
        table = Table(title="Kurama Status")
        table.add_column("Key")
        table.add_column("Value")
        for k in ("name", "state", "wake_word_enabled", "tts_enabled", "active_provider", "effective_model", "apps_indexed"):
            table.add_row(k, str(data.get(k)))
        console.print(table)
        return 0
    except Exception as exc:
        console.print(f"[red]Status check failed: {exc}[/red]")
        return 1


def cmd_voice(base_url: str, enabled: bool) -> int:
    try:
        res = httpx.post(f"{base_url}/api/voice/toggle", json={"enabled": enabled}, timeout=10.0)
        res.raise_for_status()
        console.print(f"Always-on 'Hey Kurama' listening is now [bold]{'ON' if enabled else 'OFF'}[/bold].")
        return 0
    except Exception as exc:
        console.print(f"[red]Voice toggle failed: {exc}[/red]")
        return 1


def cmd_chat(base_url: str) -> int:
    console.print("[bold yellow]Kurama Terminal CLI[/bold yellow] — type 'exit' to quit, '/voice on' or '/voice off' to toggle mic.")
    while True:
        try:
            prompt = console.input("[bold cyan]You>[/bold cyan] ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\nBye.")
            return 0

        if not prompt:
            continue
        if prompt.lower() in ("exit", "quit"):
            return 0
        if prompt.lower() == "/voice on":
            cmd_voice(base_url, True)
            continue
        if prompt.lower() == "/voice off":
            cmd_voice(base_url, False)
            continue
        if prompt.lower() == "/status":
            cmd_status(base_url)
            continue
        cmd_ask(base_url, prompt)


def cli_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kurama-cli", description="Optional CLI client for Kurama daemon")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    sub = parser.add_subparsers(dest="command")

    ask_p = sub.add_parser("ask", help="Send a single prompt")
    ask_p.add_argument("prompt", nargs="+")

    sub.add_parser("chat", help="Interactive chat loop")
    sub.add_parser("status", help="Show daemon status")

    voice_p = sub.add_parser("voice", help="Turn Hey Kurama listener on or off")
    voice_p.add_argument("state", choices=["on", "off"])

    args = parser.parse_args(argv)
    url = _base_url(args.host, args.port)

    if args.command == "ask":
        return cmd_ask(url, " ".join(args.prompt))
    if args.command == "status":
        return cmd_status(url)
    if args.command == "voice":
        return cmd_voice(url, args.state == "on")
    return cmd_chat(url)


if __name__ == "__main__":
    sys.exit(cli_main())
