# Kurama Admin Panel UI Integration Contract

When you are ready to drop in your custom Admin Panel UI, you have two ways to integrate it seamlessly with Kurama:

## Option A — Serve from Kurama (`http://127.0.0.1:8765/admin`)
Place your static HTML/CSS/JS files or built React/Vite `dist/` output inside `frontend/admin/` (replacing the placeholder `index.html`). FastAPI automatically serves `frontend/admin/` at `/admin`.

## Option B — Separate Frontend Dev Server (Vite / Next.js)
CORS is pre-configured for `http://localhost:5173`, `http://localhost:3000`, and `http://localhost:4173`.
Point your frontend API client to:
- **REST Base:** `http://127.0.0.1:8765/api`
- **WebSocket:** `ws://127.0.0.1:8765/ws`

---

## REST Endpoints

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Health check |
| `GET` | `/api/status` | Live state (`idle`, `listening_wake`, `listening_cmd`, `thinking`, `speaking`, `error`), voice status, indexed app count, system stats |
| `GET` | `/api/settings` | Fetch public settings (API keys are masked as `AIz****1234`) |
| `POST` | `/api/settings` | Update LLM provider, model, API keys (`gemini_api_key`, `openai_api_key`, `groq_api_key`, `anthropic_api_key`), `wake_word_enabled`, `tts_enabled`, `safety_policy` |
| `POST` | `/api/voice/toggle` | Body `{"enabled": true \| false}` — opens or closes microphone hardware for `"Hey Kurama"` |
| `POST` | `/api/voice/tts` | Body `{"enabled": true \| false}` — toggles spoken voice output |
| `POST` | `/api/voice/push-to-talk` | Triggers a one-shot voice command even if always-on listening is off |
| `POST` | `/api/chat` | Body `{"text": "open chrome", "source": "web", "speak": true}` |
| `GET` / `DELETE` | `/api/history` | Read or clear conversation history |
| `GET` | `/api/apps` | List discovered Windows apps + aliases (`?q=word`) |
| `POST` | `/api/apps/reindex` | Re-scan Start Menu, Registry App Paths, and Microsoft Store apps |
| `GET` / `POST` / `DELETE` | `/api/aliases` | Manage custom app aliases (`{"alias": "browser", "target": "Google Chrome"}`) |
| `GET` / `POST` / `DELETE` | `/api/routines` | Manage multi-step automation routines |
| `POST` | `/api/routines/{name}/run` | Run a routine immediately |
| `GET` | `/api/tools` | List all automation tools and their risk tiers |
| `GET` | `/api/audit` | Recent tool execution audit trail |
| `GET` / `POST` | `/api/approvals` & `/api/approvals/{id}` | Approve/deny pending Tier-3 high-risk actions (`{"approved": true \| false}`) |

---

## WebSocket (`/ws`) Protocol

### Server -> UI Events
Each message has `{ "type": string, "payload": object, "timestamp": string }`:
- `hello` — initial snapshot (`status`, `history`, `approvals`, `recent_events`)
- `state_change` — `{ state, detail, wake_word_enabled, tts_enabled, active_provider, effective_model }`
- `wake_word_toggled` — `{ enabled, mic_active, error }`
- `wake_word_detected` — `{ transcript, inline_command }`
- `transcript` — `{ id, role, content, source, metadata, created_at }`
- `tool_execution` — `{ tool, args, tier, status, result? }`
- `approval_required` — `{ id, tool_name, arguments, risk_tier, reason, source }`
- `approval_resolved` — `{ id, tool_name, approved, reason }`
- `system_metrics` — `{ cpu_percent, ram_percent, disk_percent, battery_percent, active_window }`

### UI -> Server Actions
Send JSON `{ "action": string, "payload": object }`:
- `send_message` — `{ "text": "...", "speak": true }`
- `toggle_wake_word` — `{ "enabled": true \| false }`
- `toggle_tts` — `{ "enabled": true \| false }`
- `trigger_listen` — `{}`
- `stop_speaking` — `{}`
- `confirm_action` — `{ "id": "apr_...", "approved": true \| false }`
