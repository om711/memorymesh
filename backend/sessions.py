"""One private memory per visitor.

Each browser gets a random, unguessable session id in a cookie. The server
keeps one in-memory SQLite database per id, so visitors never see or change
each other's memory. Memory is bounded: at most `max_sessions` are kept
(least recently used dropped first), and a session idle for `idle_seconds`
is dropped. Everything lives in RAM, so a server restart clears it, like
the free hosting plan's sleep already does.

Limitation: this works for one server process. Several processes would each
have their own sessions; a shared store (e.g. Postgres per tenant) is the
production path.
"""
from __future__ import annotations

import re
import secrets
import sqlite3
import threading
import time
from collections import OrderedDict

from . import db

COOKIE = "mm_session"
_VALID_ID = re.compile(r"^[A-Za-z0-9_-]{20,64}$")


def new_id() -> str:
    return secrets.token_urlsafe(24)          # 32 characters, 192 random bits


def valid_id(sid: str | None) -> bool:
    return bool(sid) and bool(_VALID_ID.match(sid))


def _new_memory() -> sqlite3.Connection:
    conn = db.connect(":memory:")
    db.init_db(conn)
    return conn


class SessionStore:
    def __init__(self, max_sessions: int = 200, idle_seconds: float = 6 * 3600,
                 clock=time.monotonic, factory=_new_memory):
        self.max_sessions = max(1, max_sessions)
        self.idle_seconds = idle_seconds
        self.clock = clock
        self.factory = factory
        self._items: OrderedDict[str, list] = OrderedDict()   # id -> [conn, lock, last_used]
        self._lock = threading.Lock()

    def get(self, sid: str) -> tuple[sqlite3.Connection, threading.Lock]:
        """The visitor's memory and its lock (one request at a time per visitor)."""
        if not valid_id(sid):
            raise ValueError("invalid session id")
        now = self.clock()
        with self._lock:
            self._expire(now)
            item = self._items.pop(sid, None)
            if item is None:
                item = [self.factory(), threading.Lock(), now]
            item[2] = now
            self._items[sid] = item                  # most recently used goes last
            while len(self._items) > self.max_sessions:
                _, old = self._items.popitem(last=False)
                self._close(old)
            return item[0], item[1]

    def _expire(self, now: float) -> None:
        for sid in [s for s, it in self._items.items() if now - it[2] > self.idle_seconds]:
            self._close(self._items.pop(sid))

    @staticmethod
    def _close(item: list) -> None:
        with item[1]:                                 # wait for a request still using it
            item[0].close()

    def __len__(self) -> int:
        return len(self._items)

    def close_all(self) -> None:
        with self._lock:
            while self._items:
                self._close(self._items.popitem()[1])
