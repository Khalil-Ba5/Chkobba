"""
services/game_store.py — Room-state storage abstraction.

Public surface
--------------
    GameStore       — abstract base; both backends implement this.
    MemoryGameStore — in-process dict + threading.Lock (dev / single-worker).
    RedisGameStore  — redis.Redis backend (production / multi-worker).
    get_game_store()— factory; reads REDIS_URL env var, returns the right impl.

Each room is stored as a single JSON blob under the key  game:<room_id>.
The blob shape is:

    {
        "room_id":        str,
        "mode":           "solo" | "1v1" | "2v2",
        "status":         "waiting" | "active" | "round_over" | "match_over",
        "created_at":     ISO-8601 str,
        "last_action_at": ISO-8601 str,
        "players": [
            {"guest_id": str, "display_name": str, "seat": int,
             "is_bot": bool, "connected": bool, "sid": str | None}
        ],
        "game": { ... all GameManager serialisable fields ... }
    }

Callers never reach into the blob shape — they treat it as an opaque dict.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from abc import ABC, abstractmethod
from contextlib import nullcontext
from typing import ContextManager, Optional

logger = logging.getLogger(__name__)

_KEY_PREFIX = "game:"


# ---------------------------------------------------------------------------
# Abstract base
# ---------------------------------------------------------------------------

class GameStore(ABC):

    @abstractmethod
    def get(self, room_id: str) -> Optional[dict]:
        """Return the room blob, or None if it does not exist."""

    @abstractmethod
    def set(self, room_id: str, state: dict, ttl_seconds: int = 86400) -> None:
        """Persist the room blob.  ttl_seconds is honoured only by Redis."""

    @abstractmethod
    def delete(self, room_id: str) -> None:
        """Remove the room from the store (idempotent)."""

    @abstractmethod
    def list_active(self) -> list[str]:
        """Return a list of all currently-stored room_ids."""

    @abstractmethod
    def exists(self, room_id: str) -> bool:
        """Return True if the room is in the store."""

    def room_lock(self, room_id: str) -> ContextManager:
        """Lock to hold around a load-modify-save cycle.  Do not nest."""
        return nullcontext()


# ---------------------------------------------------------------------------
# In-memory backend  (dev / single worker)
# ---------------------------------------------------------------------------

class MemoryGameStore(GameStore):
    """Backed by a plain dict; lives for the duration of the server process.

    TTL is not enforced — entries survive until the process restarts or the
    room is explicitly deleted.  That is fine for development.
    """

    def __init__(self) -> None:
        self._store: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._room_locks: dict[str, threading.Lock] = {}

    def room_lock(self, room_id: str) -> ContextManager:
        with self._lock:
            return self._room_locks.setdefault(room_id, threading.Lock())

    def get(self, room_id: str) -> Optional[dict]:
        with self._lock:
            return self._store.get(room_id)

    def set(self, room_id: str, state: dict, ttl_seconds: int = 86400) -> None:
        with self._lock:
            self._store[room_id] = state

    def delete(self, room_id: str) -> None:
        with self._lock:
            self._store.pop(room_id, None)

    def list_active(self) -> list[str]:
        with self._lock:
            return list(self._store.keys())

    def exists(self, room_id: str) -> bool:
        with self._lock:
            return room_id in self._store


# ---------------------------------------------------------------------------
# Database-backed backend  (production, single worker: games survive restarts)
# ---------------------------------------------------------------------------

class PersistentGameStore(MemoryGameStore):
    """The in-memory store, written through to the ``game_rooms`` table.

    Reads come from memory.  Every set() saves the room's latest blob to the
    database (so after every move), every delete() removes its row.  On start,
    restore() loads the rooms that have not expired: see services/game_restore.py
    for how their clocks resume.  A database error is logged and never stops
    the game: the room is then only in memory, as with MemoryGameStore.
    """

    PRUNE_EVERY = 500          # sets between two clean-ups of expired rows

    def __init__(self) -> None:
        super().__init__()
        self._db_locks: dict[str, threading.Lock] = {}
        self._sets = 0

    def _db_lock(self, room_id: str) -> threading.Lock:
        with self._lock:
            return self._db_locks.setdefault(room_id, threading.Lock())

    def set(self, room_id: str, state: dict, ttl_seconds: int = 86400) -> None:
        super().set(room_id, state, ttl_seconds)
        self._persist(room_id, ttl_seconds)

    def delete(self, room_id: str) -> None:
        super().delete(room_id)
        self._persist(room_id, 0)
        with self._lock:
            self._db_locks.pop(room_id, None)

    def _persist(self, room_id: str, ttl_seconds: int) -> None:
        import time as _time
        from models.db import get_connection
        # Saves the room as it is in memory *now*, so two quick saves landing
        # out of order still leave the newest state in the database.
        with self._db_lock(room_id):
            blob = super().get(room_id)
            try:
                raw = json.dumps(blob) if blob is not None else None
            except (TypeError, ValueError):
                logger.exception("[game_store] room %.8s is not JSON; not saved", room_id)
                return
            now = _time.time()
            try:
                conn = get_connection()
                try:
                    if raw is None:
                        conn.execute("DELETE FROM game_rooms WHERE room_id = ?", (room_id,))
                    else:
                        conn.execute(
                            "INSERT INTO game_rooms (room_id, blob, saved_at, expires_at) VALUES (?, ?, ?, ?) "
                            "ON CONFLICT (room_id) DO UPDATE SET blob = excluded.blob, "
                            "saved_at = excluded.saved_at, expires_at = excluded.expires_at",
                            (room_id, raw, now, now + max(60, int(ttl_seconds or 86400))))
                    self._sets += 1
                    if self._sets % self.PRUNE_EVERY == 0:
                        conn.execute("DELETE FROM game_rooms WHERE expires_at < ?", (now,))
                    conn.commit()
                finally:
                    conn.close()
            except Exception:
                logger.exception("[game_store] could not save room %.8s", room_id)

    def restore(self) -> int:
        """Load the saved rooms that have not expired (call once, at start).

        Each one is marked for services.game_restore: its clocks move on by the
        downtime when the first player is back.  Returns the number of rooms.
        """
        import time as _time
        from models.db import get_connection
        from services.game_restore import mark_restored
        now = _time.time()
        try:
            conn = get_connection()
            try:
                conn.execute("DELETE FROM game_rooms WHERE expires_at < ?", (now,))
                conn.commit()
                rows = conn.execute("SELECT room_id, blob, saved_at FROM game_rooms").fetchall()
            finally:
                conn.close()
        except Exception:
            logger.exception("[game_store] could not load saved rooms")
            return 0
        count = 0
        for room_id, raw, saved_at in rows:
            try:
                blob = json.loads(raw)
            except ValueError:
                logger.error("[game_store] corrupt saved room %.8s skipped", room_id)
                continue
            mark_restored(blob, float(saved_at))
            with self._lock:
                self._store[room_id] = blob
            count += 1
        if count:
            logger.info("[game_store] %d running game(s) restored from the database", count)
        return count


# ---------------------------------------------------------------------------
# Redis backend  (production / multi-worker)
# ---------------------------------------------------------------------------

class RedisGameStore(GameStore):
    """Backed by a Redis instance.

    Each room is stored as a JSON string at key  game:<room_id>  with a TTL
    so abandoned games are automatically evicted.

    list_active() uses SCAN (not KEYS) to avoid blocking Redis on large
    key-spaces.
    """

    def __init__(self, redis_url: str) -> None:
        import redis as _redis
        self._r = _redis.Redis.from_url(redis_url, decode_responses=True)

    def _key(self, room_id: str) -> str:
        return f"{_KEY_PREFIX}{room_id}"

    def room_lock(self, room_id: str) -> ContextManager:
        # Distinct prefix so list_active() never mistakes a lock for a room.
        return self._r.lock(f"lock:{room_id}", timeout=15, blocking_timeout=15)

    def get(self, room_id: str) -> Optional[dict]:
        raw = self._r.get(self._key(room_id))
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            logger.error("Corrupt blob for room %s", room_id)
            return None

    def set(self, room_id: str, state: dict, ttl_seconds: int = 86400) -> None:
        self._r.setex(self._key(room_id), ttl_seconds, json.dumps(state))

    def delete(self, room_id: str) -> None:
        self._r.delete(self._key(room_id))

    def list_active(self) -> list[str]:
        prefix_len = len(_KEY_PREFIX)
        room_ids: list[str] = []
        cursor = 0
        while True:
            cursor, keys = self._r.scan(cursor, match=f"{_KEY_PREFIX}*", count=100)
            room_ids.extend(k[prefix_len:] for k in keys)
            if cursor == 0:
                break
        return room_ids

    def exists(self, room_id: str) -> bool:
        return bool(self._r.exists(self._key(room_id)))


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def get_game_store() -> GameStore:
    """Return the appropriate backend based on environment.

    If REDIS_URL is set, a RedisGameStore is returned.
    Otherwise a PersistentGameStore (memory + the game_rooms table), or a plain
    MemoryGameStore when CHKOBBA_PERSIST_GAMES=0.

    Call this once at app startup (after the tables exist), then restore():
        app.game_store = get_game_store()
    """
    redis_url = os.environ.get("REDIS_URL")
    if redis_url:
        logger.info("[game_store] Using Redis backend (REDIS_URL set)")
        return RedisGameStore(redis_url)
    if os.environ.get("CHKOBBA_PERSIST_GAMES", "1") == "0":
        logger.info("[game_store] Using in-memory backend (CHKOBBA_PERSIST_GAMES=0)")
        return MemoryGameStore()
    logger.info("[game_store] Using in-memory backend saved to the database")
    return PersistentGameStore()
