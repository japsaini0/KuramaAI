<div align="center">

# 🔥 Kurama — Personal Windows AI Assistant

**A Jarvis-inspired AI daemon for Windows. Talks, listens, automates — entirely on your machine.**

[![Windows](https://img.shields.io/badge/Platform-Windows%2010%2F11-blue?logo=windows)](https://github.com/japsaini0/kuramaai)
[![Python](https://img.shields.io/badge/Python-3.11%2B-yellow?logo=python)](https://python.org)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![Release](https://img.shields.io/badge/Download-Kurama.exe-orange)](https://github.com/japsaini0/kuramaai/releases/latest)

[**⬇ Download (Windows .exe)**](https://github.com/japsaini0/kuramaai/releases/latest) · [**Docs**](#-rest-api--websocket-reference) · [**Report a bug**](https://github.com/japsaini0/kuramaai/issues)

</div>

---

## ✨ What is Kurama?

Kurama is a **background AI daemon** that runs silently on Windows. It gives you:

- 🎙️ **Always-on "Hey Kurama" voice listener** — 100% local, no cloud needed (Silero VAD + faster-whisper)
- 🖥️ **Quick Command Box** — a floating overlay triggered by `Win+Shift` anywhere on your screen
- 🌐 **Web Panel** at `http://127.0.0.1:8765/` — chat with Kurama in your browser
- 🛠️ **Admin Panel** at `http://127.0.0.1:8765/admin` — settings, history, analytics
- 🤖 **Windows Automation** — open apps, control volume/brightness, take screenshots, run routines
- 🔑 **Bring Your Own Key** — works with Gemini, OpenAI, Groq, Anthropic, NVIDIA NIM, Ollama, or **fully offline**

> **Privacy first.** Your API key never leaves your computer. Kurama binds to `127.0.0.1` only — it is never reachable from the network.

---

## 🚀 Quick Start

### Option A — Download the app (easiest)

1. Go to [**Releases**](https://github.com/japsaini0/kuramaai/releases/latest) and download `Kurama.exe`
2. Double-click it — Kurama starts and a tray icon appears
3. Open **Admin Panel** → `http://127.0.0.1:8765/admin` → paste your API key
4. Done! Press **`Win+Shift`** or enable **"Hey Kurama"** from the tray / Admin Panel

### Option B — Run from source

```powershell
# 1. Clone
git clone https://github.com/japsaini0/kuramaai.git
cd kuramaai

# 2. Create virtual environment
python -m venv .venv
.venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure (optional — you can also set keys via Admin Panel)
copy .env.example .env
# Edit .env and add your API key

# 5. Launch
python run_kurama.py --open
```

> The app works without an API key — it falls back to smart local intent matching for common commands.

---

## 🎯 What can Kurama do?

| Command | What happens |
|---|---|
| `"open Chrome"` | Launches Chrome via Start Menu / Registry / Store |
| `"volume 50"` / `"mute"` | Sets system volume |
| `"take a screenshot"` | Saves screenshot, shows in Admin Panel |
| `"brightness 70"` | Adjusts screen brightness |
| `"run focus mode routine"` | Executes a saved multi-step routine |
| `"what's my CPU usage?"` | Live system telemetry |
| `"remind me to call John at 5pm"` | Saves a preference/reminder |
| Anything via LLM | Full AI response streamed back via voice + UI |

---

## 🗂️ Project Structure

```
kuramaai/
├── run_kurama.py          # Main entrypoint
├── build.py               # Build Kurama.exe
├── kurama.spec            # PyInstaller config
├── requirements.txt
├── .env.example           # Config template (copy → .env, never commit .env)
│
├── kurama/
│   ├── api/server.py      # FastAPI server, REST endpoints, WebSocket
│   ├── core/orchestrator.py # AI brain — routes input to LLM or local intent
│   ├── llm/               # Provider adapters (Gemini, OpenAI, Groq, Anthropic, NVIDIA, Ollama)
│   ├── automation/        # Windows tools (apps, system, safety gate)
│   ├── voice/             # STT (Whisper), TTS (edge-tts), wake word engine
│   ├── quickbox/          # Floating overlay + global hotkey
│   ├── tray/              # System tray icon
│   ├── memory.py          # SQLite conversation + audit storage
│   └── config.py          # Settings loader (masks secrets in UI)
│
├── frontend/
│   ├── static/            # Main web panel (/)
│   └── admin/             # Admin panel (/admin)
│
└── data/                  # Created at runtime — NOT committed (gitignored)
    ├── kurama.db          # SQLite database
    └── runtime_settings.json
```

---

## ⚙️ Configuration

Copy `.env.example` → `.env` and fill in what you need.  
**Or** skip this entirely and configure everything through the Admin Panel UI.

```env
# Pick ONE provider (or leave blank for local mode)
GEMINI_API_KEY=your-key-here
OPENAI_API_KEY=
GROQ_API_KEY=
ANTHROPIC_API_KEY=
NVIDIA_API_KEY=

# Which provider to use (auto = picks whichever key you've set)
LLM_PROVIDER=auto

# Voice
WAKE_WORD_ENABLED=false
TTS_ENABLED=true
TTS_VOICE=en-US-AndrewNeural

# Quick Command Box
QUICK_BOX_HOTKEY=Win+Shift
```

> ⚠️ **Never commit `.env`** — it's in `.gitignore` and contains your API key.

---

## 🔐 Security

- **API keys are stored locally only** — in `.env` next to the app, never sent to us
- **Localhost binding only** — `127.0.0.1:8765`, not reachable from other machines
- **Keys masked in UI** — the Admin Panel shows `AIz***...1234`, never the real key
- **3-tier safety gate** — high-risk actions (shutdown, delete files) require your confirmation
- **Keys NOT embedded in `.exe`** — the distributed binary contains zero secrets

See [SECURITY.md](SECURITY.md) for the full policy and how to report vulnerabilities.

---

## 🏗️ Building from Source

To produce a single distributable `Kurama.exe`:

```powershell
pip install pyinstaller  # once, in your .venv
python build.py          # → dist/Kurama.exe  (~120 MB)
python build.py --clean  # wipe and rebuild fresh
python build.py --debug  # keep console for debugging
```

The build script automatically:
- Verifies `.env` and `data/` are gitignored (security check)
- Confirms no API keys will be embedded in the binary
- Writes `dist/release_info.txt` with file size + sha256 hash

---

## 📡 REST API & WebSocket Reference

> Full spec in [ADMIN_UI_INTEGRATION.md](ADMIN_UI_INTEGRATION.md)

**Base URL:** `http://127.0.0.1:8765`

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/health` | Health check |
| `GET` | `/api/status` | Live state + system stats |
| `GET/POST` | `/api/settings` | Read/update settings & API keys |
| `POST` | `/api/chat` | Send a message |
| `GET/DELETE` | `/api/history` | Conversation history |
| `GET` | `/api/apps` | Indexed Windows apps |
| `GET/POST/DELETE` | `/api/aliases` | App aliases |
| `GET/POST/DELETE` | `/api/routines` | Automation routines |
| `GET` | `/api/audit` | Tool execution log |
| `POST/GET` | `/api/approvals/{id}` | Approve/deny high-risk actions |
| `WS` | `/ws` | Real-time event stream |

**WebSocket events:** `hello`, `state_change`, `transcript`, `tool_execution`, `approval_required`, `system_metrics`

---

## 🤝 Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). PRs welcome!

---

## 📄 License

MIT © 2026 — see [LICENSE](LICENSE)

---

<div align="center">
<sub>Built with FastAPI · faster-whisper · edge-tts · PyInstaller · pystray</sub>
</div>
