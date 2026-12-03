"""Async event bus for real-time WebSocket and Tray state synchronization."""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable


@dataclass
class KuramaEvent:
    """Structured event broadcast to connected panels and listeners."""

    type: str
    payload: dict[str, Any]
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "payload": self.payload,
            "timestamp": self.timestamp,
        }


class EventBus:
    """Thread-safe async pub/sub event bus with recent ring-buffer replay."""

    def __init__(self, history_limit: int = 100) -> None:
        self._subscribers: set[asyncio.Queue[KuramaEvent]] = set()
        self._sync_callbacks: list[Callable[[KuramaEvent], None]] = []
        self._recent: deque[KuramaEvent] = deque(maxlen=history_limit)
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Bind the main asyncio event loop so worker threads can emit safely."""
        self._loop = loop

    def subscribe(self) -> asyncio.Queue[KuramaEvent]:
        queue: asyncio.Queue[KuramaEvent] = asyncio.Queue(maxsize=256)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[KuramaEvent]) -> None:
        self._subscribers.discard(queue)

    def add_sync_listener(self, callback: Callable[[KuramaEvent], None]) -> None:
        self._sync_callbacks.append(callback)

    def recent_events(self, limit: int = 30) -> list[dict[str, Any]]:
        return [e.to_dict() for e in list(self._recent)[-limit:]]

    def emit(self, event_type: str, **payload: Any) -> KuramaEvent:
        """Emit an event from either async code or background worker threads."""
        event = KuramaEvent(type=event_type, payload=payload)
        self._recent.append(event)

        for cb in list(self._sync_callbacks):
            try:
                cb(event)
            except Exception:
                pass

        if self._loop and self._loop.is_running():
            try:
                running_loop = asyncio.get_running_loop()
            except RuntimeError:
                running_loop = None

            if running_loop is self._loop:
                self._dispatch_to_queues(event)
            else:
                self._loop.call_soon_threadsafe(self._dispatch_to_queues, event)
        else:
            self._dispatch_to_queues(event)

        return event

    def _dispatch_to_queues(self, event: KuramaEvent) -> None:
        for q in list(self._subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass
