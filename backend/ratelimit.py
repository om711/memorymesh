"""Small in-memory rate limiter for the AI reader.

On a public deployment, anyone can call /api/extract, and each call spends the
project's free-tier LLM quota. Two sliding windows protect it: one per visitor
(IP) and one shared by everyone. Free-tier providers return 429 rather than
charging, so this protects the demo's availability, not money.
"""
from __future__ import annotations

import threading
import time
from collections import deque


class RateLimited(Exception):
    """Too many AI requests; the message says how to continue."""


class SlidingWindow:
    def __init__(self, max_calls: int, per_seconds: float, clock=time.monotonic):
        self.max_calls = max_calls
        self.per_seconds = per_seconds
        self.clock = clock
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self.clock()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] >= self.per_seconds:
                q.popleft()
            if len(q) >= self.max_calls:
                return False
            q.append(now)
            if len(self._hits) > 10_000:          # forget idle visitors
                for k in [k for k, v in self._hits.items() if not v]:
                    del self._hits[k]
            return True


def parse_rule(rule: str, default: tuple[int, float]) -> tuple[int, float]:
    """'8/60' -> (8, 60.0). Falls back to default on bad input."""
    try:
        n, secs = rule.split("/")
        n, secs = int(n), float(secs)
        if n < 1 or secs <= 0:
            raise ValueError
        return n, secs
    except (AttributeError, ValueError):
        return default


class AIGate:
    def __init__(self, per_visitor: str = "8/60", overall: str = "20/60", clock=time.monotonic):
        self.visitor = SlidingWindow(*parse_rule(per_visitor, (8, 60.0)), clock=clock)
        self.overall = SlidingWindow(*parse_rule(overall, (20, 60.0)), clock=clock)

    def check(self, visitor_key: str) -> None:
        if not self.visitor.allow(visitor_key or "unknown"):
            raise RateLimited("You've used the AI reader a lot in the last minute. Wait a "
                              "minute, or enter the fact by hand.")
        if not self.overall.allow("*"):
            raise RateLimited("The AI reader is busy right now. Wait a minute, or enter the "
                              "fact by hand.")
