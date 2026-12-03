"""Risk tiers and async human-in-the-loop confirmation gate for Kurama actions."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from kurama.events import EventBus


class RiskTier(str, Enum):
    """Risk classification for Kurama automation tools."""

    SAFE = "safe"
    MODERATE = "moderate"
    HIGH = "high"


@dataclass
class PendingApproval:
    """In-flight confirmation waiting for user approval via Web Panel or voice."""

    id: str
    tool_name: str
    arguments: dict[str, Any]
    risk_tier: RiskTier
    reason: str
    source: str
    future: asyncio.Future[bool] = field(repr=False)

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "tool_name": self.tool_name,
            "arguments": self.arguments,
            "risk_tier": self.risk_tier.value,
            "reason": self.reason,
            "source": self.source,
        }


class ConfirmationManager:
    """Gates risky system actions until explicitly approved or denied."""

    def __init__(self, event_bus: EventBus, timeout_seconds: float = 45.0) -> None:
        self.event_bus = event_bus
        self.timeout_seconds = timeout_seconds
        self._pending: dict[str, PendingApproval] = {}

    def requires_confirmation(self, tier: RiskTier, policy: str) -> bool:
        if policy == "ask_all_tools":
            return True
        if policy == "ask_moderate_and_high":
            return tier in (RiskTier.MODERATE, RiskTier.HIGH)
        if policy == "auto_safe":
            return tier == RiskTier.HIGH
        # Default "ask_high_risk"
        return tier == RiskTier.HIGH

    def list_pending(self) -> list[dict[str, Any]]:
        return [item.to_public_dict() for item in self._pending.values()]

    async def request_approval(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        risk_tier: RiskTier,
        reason: str,
        source: str = "web",
    ) -> bool:
        loop = asyncio.get_running_loop()
        approval_id = f"apr_{uuid.uuid4().hex[:10]}"
        fut: asyncio.Future[bool] = loop.create_future()
        pending = PendingApproval(
            id=approval_id,
            tool_name=tool_name,
            arguments=arguments,
            risk_tier=risk_tier,
            reason=reason,
            source=source,
            future=fut,
        )
        self._pending[approval_id] = pending
        self.event_bus.emit("approval_required", **pending.to_public_dict())

        try:
            approved = await asyncio.wait_for(fut, timeout=self.timeout_seconds)
            self.event_bus.emit(
                "approval_resolved",
                id=approval_id,
                tool_name=tool_name,
                approved=approved,
                reason="user_decision",
            )
            return bool(approved)
        except asyncio.TimeoutError:
            self.event_bus.emit(
                "approval_resolved",
                id=approval_id,
                tool_name=tool_name,
                approved=False,
                reason="timeout",
            )
            return False
        finally:
            self._pending.pop(approval_id, None)

    def resolve(self, approval_id: str, approved: bool) -> bool:
        pending = self._pending.get(approval_id)
        if not pending or pending.future.done():
            return False
        pending.future.set_result(approved)
        return True

    def resolve_latest(self, approved: bool) -> bool:
        """Resolve the most recent pending approval (useful for voice 'confirm'/'cancel')."""
        if not self._pending:
            return False
        latest_id = list(self._pending.keys())[-1]
        return self.resolve(latest_id, approved)
