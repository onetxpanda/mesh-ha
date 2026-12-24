"""Governed MeshCore Traffic Policy — token-bucket lanes, dedupe, and TX pacing.

Modeled after meshcore-ha v3.0+ Mesh Traffic Policy to protect shared LoRa mesh
airtime:
  - ``direct``   lane: unicast direct messages (default: burst 15, refill 1 / 30s = 120/hr)
  - ``messages`` lane: channel/group broadcasts (default: burst 8,  refill 1 / 60s = 60/hr)
  - ``flood``    lane: flood adverts & flood ops (default: burst 4,  refill 1 / 180s = 20/hr)

Calls fail fast when a lane is empty (no unbounded backlog queues) and report
the exact seconds until the next credit is available.
"""

from __future__ import annotations

import asyncio
import math
import threading
import time
from dataclasses import dataclass
from typing import Any, Literal

LaneName = Literal["direct", "messages", "flood"]


class TrafficPolicyError(RuntimeError):
    """Raised when an outbound mesh transmission is rejected by the traffic policy."""

    def __init__(self, lane: str, retry_after_seconds: int, reason: str = "traffic_policy") -> None:
        self.lane = lane
        self.retry_after_seconds = max(1, int(retry_after_seconds))
        self.reason = reason
        super().__init__(
            f"Mesh traffic {lane} lane is empty; try again in {self.retry_after_seconds} seconds."
        )


@dataclass
class _LaneBucket:
    name: str
    capacity: float
    refill_interval_seconds: float  # seconds per 1 credit
    tokens: float
    last_refill: float
    consumed_total: int = 0
    rejected_total: int = 0

    def refill(self, now: float) -> None:
        if now <= self.last_refill:
            return
        elapsed = now - self.last_refill
        if self.refill_interval_seconds > 0:
            added = elapsed / self.refill_interval_seconds
            self.tokens = min(self.capacity, self.tokens + added)
        else:
            self.tokens = self.capacity
        self.last_refill = now

    def retry_after(self, cost: float, now: float) -> int:
        self.refill(now)
        if self.tokens >= cost:
            return 0
        deficit = cost - self.tokens
        return max(1, int(math.ceil(deficit * self.refill_interval_seconds)))

    def snapshot(self, now: float) -> dict[str, Any]:
        self.refill(now)
        next_in = 0
        if self.tokens < 1.0:
            next_in = self.retry_after(1.0, now)
        elif self.tokens < self.capacity:
            next_in = max(1, int(math.ceil((1.0 - (self.tokens % 1.0)) * self.refill_interval_seconds)))
        per_hour = int(round(3600.0 / self.refill_interval_seconds)) if self.refill_interval_seconds > 0 else 0
        return {
            "lane": self.name,
            "available": round(self.tokens, 2),
            "available_whole": int(math.floor(self.tokens)),
            "capacity": int(self.capacity),
            "refill_seconds": int(self.refill_interval_seconds),
            "per_hour": per_hour,
            "next_credit_seconds": next_in,
            "consumed_total": self.consumed_total,
            "rejected_total": self.rejected_total,
        }


class MessageDeduplicator:
    """Short-window deduplicator for duplicate LoRa flood/retry receptions."""

    def __init__(self, window_seconds: float = 15.0) -> None:
        self.window_seconds = window_seconds
        self._seen: dict[tuple[Any, ...], float] = {}
        self._lock = threading.Lock()

    def is_duplicate(self, key: tuple[Any, ...], now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        with self._lock:
            # Prune expired entries periodically
            expired = [k for k, ts in self._seen.items() if (t - ts) > self.window_seconds]
            for k in expired:
                self._seen.pop(k, None)
            if key in self._seen:
                return True
            self._seen[key] = t
            return False


class MeshTrafficGovernor:
    """Enforces governed token-bucket lanes and minimum TX pacing."""

    def __init__(self, settings: dict[str, Any]) -> None:
        self._lock = threading.RLock()
        self._tx_pace_lock = asyncio.Lock()
        self._last_tx_mono: float = 0.0
        self.enabled: bool = True
        self.min_tx_interval_ms: int = 1200
        self.deduper = MessageDeduplicator(window_seconds=15.0)
        now = time.monotonic()
        self._lanes: dict[str, _LaneBucket] = {
            "direct": _LaneBucket("direct", 15.0, 30.0, 15.0, now),
            "messages": _LaneBucket("messages", 8.0, 60.0, 8.0, now),
            "flood": _LaneBucket("flood", 4.0, 180.0, 4.0, now),
        }
        self.configure(settings)

    def configure(self, settings: dict[str, Any]) -> None:
        now = time.monotonic()
        with self._lock:
            self.enabled = bool(settings.get("traffic_policy_enabled", True))
            self.min_tx_interval_ms = max(0, int(settings.get("traffic_min_tx_interval_ms", 1200)))
            dedupe_s = max(0.0, float(settings.get("traffic_dedupe_seconds", 15)))
            self.deduper.window_seconds = dedupe_s

            specs = {
                "direct": (
                    max(1, int(settings.get("traffic_direct_burst", 15))),
                    max(1, int(settings.get("traffic_direct_refill_seconds", 30))),
                ),
                "messages": (
                    max(1, int(settings.get("traffic_messages_burst", 8))),
                    max(1, int(settings.get("traffic_messages_refill_seconds", 60))),
                ),
                "flood": (
                    max(1, int(settings.get("traffic_flood_burst", 4))),
                    max(1, int(settings.get("traffic_flood_refill_seconds", 180))),
                ),
            }
            for name, (cap, refill_s) in specs.items():
                b = self._lanes[name]
                b.refill(now)
                b.capacity = float(cap)
                b.refill_interval_seconds = float(refill_s)
                b.tokens = min(b.tokens, b.capacity)

    def consume(self, lane: LaneName, cost: int = 1, now: float | None = None) -> dict[str, Any]:
        """Atomically consume ``cost`` credits from ``lane`` or raise ``TrafficPolicyError``."""
        t = time.monotonic() if now is None else now
        cost_f = float(max(1, cost))
        with self._lock:
            b = self._lanes[lane]
            b.refill(t)
            if not self.enabled:
                b.consumed_total += int(cost_f)
                return b.snapshot(t)
            if b.tokens < cost_f:
                b.rejected_total += 1
                wait_s = b.retry_after(cost_f, t)
                raise TrafficPolicyError(lane, wait_s)
            b.tokens -= cost_f
            b.consumed_total += int(cost_f)
            return b.snapshot(t)

    def reset_lanes(self) -> dict[str, Any]:
        """Refill all lanes back to capacity (manual admin action)."""
        now = time.monotonic()
        with self._lock:
            for b in self._lanes.values():
                b.tokens = b.capacity
                b.last_refill = now
            return self.get_status(now)

    async def pace_tx(self, is_mock: bool = False) -> None:
        """Enforce minimum half-duplex LoRa TX spacing between real radio transmissions."""
        if is_mock or self.min_tx_interval_ms <= 0:
            return
        async with self._tx_pace_lock:
            now = time.monotonic()
            gap_s = self.min_tx_interval_ms / 1000.0
            wait = (self._last_tx_mono + gap_s) - now
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_tx_mono = time.monotonic()

    def get_status(self, now: float | None = None) -> dict[str, Any]:
        t = time.monotonic() if now is None else now
        with self._lock:
            return {
                "enabled": self.enabled,
                "mode": "governed" if self.enabled else "unrestricted",
                "min_tx_interval_ms": self.min_tx_interval_ms,
                "dedupe_seconds": int(self.deduper.window_seconds),
                "lanes": {name: b.snapshot(t) for name, b in self._lanes.items()},
            }
