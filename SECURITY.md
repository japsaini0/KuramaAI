# Security Policy

## API Key Protection

Kurama is designed so your API keys **never leave your machine**:

| Layer | What it does |
|---|---|
| **`.gitignore`** | `.env` and `data/` are excluded from Git — keys can't be accidentally pushed |
| **Localhost binding** | Server only binds to `127.0.0.1` — not reachable from the network |
| **CORS restriction** | API endpoints only accept requests from `localhost` / `127.0.0.1` |
| **UI masking** | Admin Panel shows `AIz***...1234` — the full key is never sent to the browser |
| **Build-time check** | `build.py` verifies no secrets are bundled into `Kurama.exe` |
| **Encrypted storage** | Keys are stored in `.env` on your local disk only |

## What data is stored locally

- `data/kurama.db` — SQLite: conversation history, aliases, routines, audit log
- `.env` — your API keys (never uploaded anywhere)
- `data/runtime_settings.json` — non-secret settings (provider, TTS voice, etc.)

None of this is uploaded, telemetered, or shared.

## Supported Versions

| Version | Supported |
|---|---|
| Latest release | ✅ |
| Older releases | ❌ Please update |

## Reporting a Vulnerability

If you find a security issue, please **do not open a public issue**.

Email: `your-email@example.com` (replace with yours)

Include:
- Description of the vulnerability
- Steps to reproduce
- Potential impact

You'll receive a response within 48 hours.
