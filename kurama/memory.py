"""SQLite storage for Kurama memory: chat history, preferences, aliases, routines, and audit logs."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class KuramaMemory:
    """Thread-safe SQLite persistence layer for Kurama."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL DEFAULT 'default',
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'web',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS preferences (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_aliases (
                    alias TEXT PRIMARY KEY,
                    target TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS routines (
                    name TEXT PRIMARY KEY,
                    description TEXT NOT NULL DEFAULT '',
                    steps_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tool_name TEXT NOT NULL,
                    args_json TEXT NOT NULL,
                    risk_tier TEXT NOT NULL,
                    status TEXT NOT NULL,
                    result_summary TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'web',
                    created_at TEXT NOT NULL
                );
                """
            )
            self._seed_defaults(conn)

    def _seed_defaults(self, conn: sqlite3.Connection) -> None:
        now = _utc_now()
        default_aliases = {
            "browser": "Google Chrome",
            "chrome": "Google Chrome",
            "word": "Word",
            "ms word": "Word",
            "microsoft word": "Word",
            "excel": "Excel",
            "powerpoint": "PowerPoint",
            "vs code": "Visual Studio Code",
            "vscode": "Visual Studio Code",
            "code": "Visual Studio Code",
            "calc": "Calculator",
            "terminal": "Terminal",
            "cmd": "Command Prompt",
            "files": "File Explorer",
            "explorer": "File Explorer",
            "notepad": "Notepad",
            "settings": "Settings",
        }
        for alias, target in default_aliases.items():
            conn.execute(
                "INSERT OR IGNORE INTO app_aliases (alias, target, updated_at) VALUES (?, ?, ?)",
                (alias, target, now),
            )

        default_routines = [
            (
                "focus mode",
                "Open Visual Studio Code and mute system audio for distraction-free coding.",
                [
                    {"tool": "open_app", "args": {"name": "Visual Studio Code"}},
                    {"tool": "set_volume", "args": {"muted": True}},
                ],
            ),
            (
                "morning briefing",
                "Check system health stats and open Chrome.",
                [
                    {"tool": "get_system_stats", "args": {}},
                    {"tool": "open_app", "args": {"name": "Google Chrome"}},
                ],
            ),
        ]
        for name, desc, steps in default_routines:
            conn.execute(
                """
                INSERT OR IGNORE INTO routines (name, description, steps_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (name, desc, json.dumps(steps), now, now),
            )

    # --- Chat Messages ---

    def add_message(
        self,
        role: str,
        content: str,
        source: str = "web",
        session_id: str = "default",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = _utc_now()
        meta_str = json.dumps(metadata or {})
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO messages (session_id, role, content, source, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, role, content, source, meta_str, now),
            )
            msg_id = cur.lastrowid
        return {
            "id": msg_id,
            "session_id": session_id,
            "role": role,
            "content": content,
            "source": source,
            "metadata": metadata or {},
            "created_at": now,
        }

    def get_messages(self, limit: int = 50, session_id: str = "default") -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, session_id, role, content, source, metadata_json, created_at
                FROM messages
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
        items = []
        for row in reversed(rows):
            items.append(
                {
                    "id": row["id"],
                    "session_id": row["session_id"],
                    "role": row["role"],
                    "content": row["content"],
                    "source": row["source"],
                    "metadata": json.loads(row["metadata_json"]),
                    "created_at": row["created_at"],
                }
            )
        return items

    def clear_messages(self, session_id: str = "default") -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))

    # --- Preferences ---

    def set_preference(self, key: str, value: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO preferences (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (key.strip(), value.strip(), _utc_now()),
            )

    def get_preferences(self) -> dict[str, str]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM preferences ORDER BY key").fetchall()
        return {row["key"]: row["value"] for row in rows}

    def delete_preference(self, key: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM preferences WHERE key = ?", (key,))
        return cur.rowcount > 0

    # --- App Aliases ---

    def get_aliases(self) -> dict[str, str]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT alias, target FROM app_aliases ORDER BY alias").fetchall()
        return {row["alias"]: row["target"] for row in rows}

    def set_alias(self, alias: str, target: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO app_aliases (alias, target, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(alias) DO UPDATE SET target=excluded.target, updated_at=excluded.updated_at
                """,
                (alias.strip().lower(), target.strip(), _utc_now()),
            )

    def delete_alias(self, alias: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM app_aliases WHERE alias = ?", (alias.strip().lower(),))
        return cur.rowcount > 0

    # --- Routines ---

    def list_routines(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM routines ORDER BY name").fetchall()
        return [
            {
                "name": row["name"],
                "description": row["description"],
                "steps": json.loads(row["steps_json"]),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    def get_routine(self, name: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM routines WHERE LOWER(name) = LOWER(?)", (name.strip(),)).fetchone()
        if not row:
            return None
        return {
            "name": row["name"],
            "description": row["description"],
            "steps": json.loads(row["steps_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def save_routine(self, name: str, description: str, steps: list[dict[str, Any]]) -> dict[str, Any]:
        now = _utc_now()
        clean_name = name.strip().lower()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO routines (name, description, steps_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    description=excluded.description,
                    steps_json=excluded.steps_json,
                    updated_at=excluded.updated_at
                """,
                (clean_name, description.strip(), json.dumps(steps), now, now),
            )
        return self.get_routine(clean_name) or {"name": clean_name, "description": description, "steps": steps}

    def delete_routine(self, name: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM routines WHERE LOWER(name) = LOWER(?)", (name.strip(),))
        return cur.rowcount > 0

    # --- Audit Log ---

    def log_tool(
        self,
        tool_name: str,
        args: dict[str, Any],
        risk_tier: str,
        status: str,
        result_summary: str = "",
        source: str = "web",
    ) -> int:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO audit_log (tool_name, args_json, risk_tier, status, result_summary, source, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (tool_name, json.dumps(args), risk_tier, status, result_summary[:1000], source, _utc_now()),
            )
            return int(cur.lastrowid)

    def get_audit_log(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "tool_name": row["tool_name"],
                "args": json.loads(row["args_json"]),
                "risk_tier": row["risk_tier"],
                "status": row["status"],
                "result_summary": row["result_summary"],
                "source": row["source"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def get_admin_analytics(self) -> dict[str, Any]:
        """Compute live metrics, 7-day chat series, tool distribution, and latency stats."""
        from datetime import timedelta

        now_dt = datetime.now(timezone.utc)
        today_prefix = now_dt.strftime("%Y-%m-%d")

        with self._lock, self._connect() as conn:
            total_chats = conn.execute("SELECT COUNT(*) FROM messages WHERE role = 'user'").fetchone()[0]
            today_chats = conn.execute(
                "SELECT COUNT(*) FROM messages WHERE role = 'user' AND created_at LIKE ?",
                (f"{today_prefix}%",),
            ).fetchone()[0]

            # 7-day daily user prompt counts
            daily_series: list[dict[str, Any]] = []
            for offset in range(6, -1, -1):
                day_dt = now_dt - timedelta(days=offset)
                day_prefix = day_dt.strftime("%Y-%m-%d")
                cnt = conn.execute(
                    "SELECT COUNT(*) FROM messages WHERE role = 'user' AND created_at LIKE ?",
                    (f"{day_prefix}%",),
                ).fetchone()[0]
                daily_series.append(
                    {
                        "date": day_prefix,
                        "label": day_dt.strftime("%a"),
                        "count": int(cnt),
                    }
                )

            # Latency from recent assistant metadata
            lat_rows = conn.execute(
                "SELECT metadata_json FROM messages WHERE role = 'assistant' ORDER BY id DESC LIMIT 100"
            ).fetchall()
            latencies: list[float] = []
            for row in lat_rows:
                try:
                    meta = json.loads(row["metadata_json"])
                    if isinstance(meta, dict) and isinstance(meta.get("latency_ms"), (int, float)):
                        latencies.append(float(meta["latency_ms"]))
                except (json.JSONDecodeError, TypeError):
                    pass

            # Tool execution statistics & category breakdown
            audit_rows = conn.execute(
                "SELECT tool_name, status, source, result_summary, created_at FROM audit_log ORDER BY id DESC LIMIT 500"
            ).fetchall()
            total_tools = len(audit_rows)
            success_tools = sum(1 for r in audit_rows if r["status"] == "success")
            failed_tools = sum(1 for r in audit_rows if r["status"] == "failed")

            category_map = {
                "open_app": "Apps",
                "close_app": "Apps",
                "list_windows": "Apps",
                "focus_window": "Apps",
                "run_routine": "Apps",
                "get_system_stats": "System",
                "set_volume": "System",
                "set_brightness": "System",
                "take_screenshot": "System",
                "lock_screen": "System",
                "power_action": "System",
                "run_powershell": "System",
                "open_url": "Web & Files",
                "web_search": "Web & Files",
                "open_path": "Web & Files",
                "get_clipboard": "Web & Files",
                "set_clipboard": "Web & Files",
                "type_text": "Automation",
                "press_hotkey": "Automation",
                "save_preference": "Memory",
            }
            dist_counts: dict[str, int] = {"Apps": 0, "System": 0, "Web & Files": 0, "Chat": 0}
            for r in audit_rows:
                cat = category_map.get(r["tool_name"], "System")
                if cat in ("Automation", "Memory"):
                    cat = "System"
                dist_counts[cat] = dist_counts.get(cat, 0) + 1

            # Non-tool user chats count toward Chat category
            chat_only = max(0, int(total_chats) - total_tools)
            dist_counts["Chat"] = chat_only

            recent_msgs = conn.execute(
                "SELECT role, content, source, created_at FROM messages ORDER BY id DESC LIMIT 8"
            ).fetchall()

        avg_latency_ms = round(sum(latencies) / len(latencies), 1) if latencies else 0.0
        success_rate = round((success_tools / max(1, success_tools + failed_tools)) * 100, 1) if (success_tools + failed_tools) else 100.0

        recent_activity: list[dict[str, Any]] = []
        for r in audit_rows[:6]:
            recent_activity.append(
                {
                    "kind": "tool",
                    "title": f"{r['tool_name']} ({r['status']})",
                    "detail": r["result_summary"] or r["source"],
                    "status": r["status"],
                    "created_at": r["created_at"],
                }
            )
        for m in recent_msgs[:6]:
            if m["role"] == "user":
                recent_activity.append(
                    {
                        "kind": "chat",
                        "title": f"Prompt via {m['source']}",
                        "detail": m["content"][:90],
                        "status": "info",
                        "created_at": m["created_at"],
                    }
                )
        recent_activity.sort(key=lambda x: x["created_at"], reverse=True)

        return {
            "total_chats": int(total_chats),
            "today_chats": int(today_chats),
            "total_tool_calls": total_tools,
            "success_rate": success_rate,
            "avg_latency_ms": avg_latency_ms,
            "recent_latencies_ms": list(reversed(latencies[:12])),
            "daily_series": daily_series,
            "intent_distribution": dist_counts,
            "recent_activity": recent_activity[:10],
        }
