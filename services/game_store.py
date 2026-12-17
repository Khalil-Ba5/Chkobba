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
# Database-backed backend  (production: write-behind, versioned, loaded lazily)
# ---------------------------------------------------------------------------

class PersistentGameStore(MemoryGameStore):
    """The in-memory store, saved to the ``game_rooms`` table behind the game.

    Reads come from memory; the game never waits for the database.

    Write-behind
        ``set()`` and ``delete()`` change memory and mark the room "to save".
        A background writer saves the rooms in the order they changed (the
        latest state of each room, so ten quick changes cost one write),
        retrying with backoff while the database is slow or down. ``pending()``
        is the queue length; when the oldest change has waited BEHIND_ALERT_S,
        an error is logged once (Sentry). ``flush()`` saves everything now
        (shutdown, tests). CHKOBBA_WRITE_BEHIND=0 saves inside set() instead
        (the tests' default, so they read the database right after a move).

    Versions
        Every room has a version that goes up with each change and is saved in
        the row. A save only replaces a row with a lower version, so a stale
        copy (another instance's, during a deploy) can never overwrite newer
        state: the save is refused, the room is reloaded from the database at
        its next read, and ``on_stale`` (the socket layer) re-sends it.

    Lazy loading
        Nothing is loaded at start. A room is read from the database the
        first time it is asked for (``get()`` misses), and ``refresh()`` reads
        it again when a page joins it, so an instance started during a deploy
        sees what the old one saved when it stopped. Rooms loaded this way are
        marked for services/game_restore.py (clocks move on by the downtime).
    """

    PRUNE_EVERY = 500          # saves between two clean-ups of expired rows
    BEHIND_ALERT_S = 15.0      # the oldest unsaved change is this old: log an error
    MISS_TTL_S = 3.0           # a room the database does not have either: ask again after this
    RETRY_S = (0.5, 1, 2, 5, 10)

    def __init__(self, write_behind: bool | None = None) -> None:
        super().__init__()
        self._db_locks: dict[str, threading.Lock] = {}
        self._sets = 0
        self._versions: dict[str, int] = {}     # version of the copy in memory
        self._ttls: dict[str, int] = {}
        self._dirty: dict[str, float] = {}      # room -> when its oldest unsaved change was made (in order)
        self._deleted: set[str] = set()         # deleted here, row not removed yet
        self._stale: set[str] = set()           # the database has a newer copy: reload at the next read
        self._misses: dict[str, float] = {}     # room -> when the database last did not have it
        self._wake = threading.Event()
        self._writer = None
        self._failures = 0
        self._behind_logged = False
        self.on_stale = None                    # callback(room_id), set by ui/sockets.py
        self.stale_refused = 0                  # saves refused because the database had newer state
        if write_behind is None:
            write_behind = os.environ.get("CHKOBBA_WRITE_BEHIND", "1") != "0"
        self.write_behind = write_behind

    def _db_lock(self, room_id: str) -> threading.Lock:
        with self._lock:
            return self._db_locks.setdefault(room_id, threading.Lock())

    # ── Reading ──────────────────────────────────────────────────────────────

    def get(self, room_id: str) -> Optional[dict]:
        with self._lock:
            if room_id in self._store and room_id not in self._stale:
                return self._store[room_id]
            if room_id in self._deleted:
                return None
            miss = self._misses.get(room_id)
        if room_id not in self._stale and miss is not None:
            import time as _time
            if _time.time() - miss < self.MISS_TTL_S:
                return None
        return self._load(room_id)

    def exists(self, room_id: str) -> bool:
        return self.get(room_id) is not None

    LIST_TTL_S = 5.0           # the database's room list is asked for at most this often

    def list_active(self) -> list[str]:
        """Rooms in memory and, not yet loaded, in the database."""
        import time as _time
        now = _time.time()
        cached = getattr(self, "_db_ids", None)
        if cached is None or now - cached[0] >= self.LIST_TTL_S:
            try:
                from models.db import get_connection
                conn = get_connection()
                try:
                    cached = (now, {r[0] for r in conn.execute(
                        "SELECT room_id FROM game_rooms WHERE expires_at >= ?", (now,))})
                finally:
                    conn.close()
                self._db_ids = cached
            except Exception:
                logger.warning("[game_store] could not list the saved rooms; memory only")
                cached = cached or (now, set())
        # Memory's rooms in their order (oldest first, as before), then the
        # ones only the database has.
        mem = super().list_active()
        extra = sorted(cached[1] - set(mem))
        with self._lock:
            return [i for i in mem + extra if i not in self._deleted]

    def _load(self, room_id: str, *, only_if_newer: bool = False) -> Optional[dict]:
        """Read *room_id* from the database into memory (None: no such row)."""
        import time as _time
        from models.db import get_connection
        from services.game_restore import mark_restored
        try:
            conn = get_connection()
            try:
                row = conn.execute("SELECT blob, saved_at, version FROM game_rooms WHERE room_id = ? "
                                   "AND expires_at >= ?", (room_id, _time.time())).fetchone()
            finally:
                conn.close()
        except Exception:
            logger.warning("[game_store] could not read room %.8s; keeping what memory has", room_id)
            with self._lock:
                return self._store.get(room_id)
        with self._lock:
            if row is None:
                self._stale.discard(room_id)
                self._misses[room_id] = _time.time()
                if len(self._misses) > 10_000:
                    self._misses.clear()
                return self._store.get(room_id) if only_if_newer else None
            version = int(row[2] or 0)
            if only_if_newer and room_id in self._store and version <= self._versions.get(room_id, 0):
                return self._store[room_id]
            if room_id in self._dirty and room_id not in self._stale:
                return self._store.get(room_id)       # this instance has newer, unsaved changes
            try:
                blob = json.loads(row[0])
            except ValueError:
                logger.error("[game_store] corrupt saved room %.8s skipped", room_id)
                return None
            mark_restored(blob, float(row[1]))
            self._store[room_id] = blob
            self._versions[room_id] = version
            self._stale.discard(room_id)
            self._misses.pop(room_id, None)
        logger.info("[game_store] room %.8s loaded from the database (version %d)", room_id, version)
        return blob

    def refresh(self, room_id: str) -> Optional[dict]:
        """A page joins the room: take the database copy if it is newer than
        memory's (another instance saved it, e.g. during a deploy)."""
        with self._lock:
            if room_id in self._dirty or room_id in self._deleted:
                return self._store.get(room_id)
        return self._load(room_id, only_if_newer=True)

    def version(self, room_id: str) -> int:
        with self._lock:
            return self._versions.get(room_id, 0)

    def peek(self, room_id: str) -> Optional[dict]:
        """Memory's copy, even a stale one; never reads the database."""
        with self._lock:
            return self._store.get(room_id)

    # ── Writing ──────────────────────────────────────────────────────────────

    def set(self, room_id: str, state: dict, ttl_seconds: int = 86400) -> None:
        import time as _time
        with self._lock:
            self._store[room_id] = state
            self._versions[room_id] = self._versions.get(room_id, 0) + 1
            self._ttls[room_id] = ttl_seconds
            self._deleted.discard(room_id)
            self._misses.pop(room_id, None)
            self._dirty.setdefault(room_id, _time.time())
        self._queued(room_id)

    def delete(self, room_id: str) -> None:
        import time as _time
        with self._lock:
            self._store.pop(room_id, None)
            self._versions[room_id] = self._versions.get(room_id, 0) + 1
            self._deleted.add(room_id)
            self._stale.discard(room_id)
            self._dirty.setdefault(room_id, _time.time())
        self._queued(room_id)

    def _queued(self, room_id: str) -> None:
        if not self.write_behind:
            self._save(room_id)
            return
        self._start_writer()
        self._wake.set()

    def pending(self) -> int:
        """Rooms with changes not saved yet."""
        with self._lock:
            return len(self._dirty)

    def behind_s(self) -> float:
        """Age of the oldest unsaved change (0: none)."""
        import time as _time
        with self._lock:
            return (_time.time() - min(self._dirty.values())) if self._dirty else 0.0

    def flush(self, timeout: float = 20.0) -> bool:
        """Save every pending room now. True when nothing is left."""
        import time as _time
        end = _time.time() + timeout
        while _time.time() < end:
            with self._lock:
                todo = list(self._dirty)
            if not todo:
                return True
            for room_id in todo:
                self._save(room_id)
            if not self.pending():
                return True
            _time.sleep(0.2)
        return self.pending() == 0

    def _start_writer(self) -> None:
        if self._writer is not None:
            return
        with self._lock:
            if self._writer is not None:
                return
            self._writer = threading.Thread(target=self._write_loop, name="game-store-writer", daemon=True)
        self._writer.start()

    def _write_loop(self) -> None:
        import time as _time
        while True:
            self._wake.wait(1.0)
            self._wake.clear()
            while True:
                with self._lock:
                    room_id = next(iter(self._dirty), None)
                if room_id is None:
                    break
                if self._save(room_id):
                    self._failures = 0
                else:
                    self._failures += 1
                    self._check_behind()             # during the outage, not after it
                    _time.sleep(self.RETRY_S[min(self._failures, len(self.RETRY_S)) - 1])
            self._check_behind()

    def _check_behind(self) -> None:
        behind = self.behind_s()
        if behind >= self.BEHIND_ALERT_S and not self._behind_logged:
            self._behind_logged = True
            logger.error("[game_store] saving games is %.0f s behind (%d rooms waiting): is the database down?",
                         behind, self.pending())
        elif behind == 0 and self._behind_logged:
            self._behind_logged = False
            logger.info("[game_store] saving games caught up")

    def _save(self, room_id: str) -> bool:
        """Write the room as it is in memory now. True when done (or refused as
        stale); False when the database failed (the room stays to save)."""
        import time as _time
        from models.db import get_connection
        with self._db_lock(room_id):
            with self._lock:
                if room_id not in self._dirty:
                    return True
                blob = self._store.get(room_id)
                version = self._versions.get(room_id, 0)
                ttl = self._ttls.get(room_id, 86400)
                gone = room_id in self._deleted
                try:
                    raw = None if gone or blob is None else json.dumps(blob)
                except (TypeError, ValueError):
                    logger.exception("[game_store] room %.8s is not JSON; not saved", room_id)
                    self._dirty.pop(room_id, None)
                    return True
            now = _time.time()
            try:
                conn = get_connection()
                try:
                    if raw is None:
                        cur = conn.execute("DELETE FROM game_rooms WHERE room_id = ? AND version < ?",
                                           (room_id, version))
                        refused = False
                    else:
                        cur = conn.execute(
                            "INSERT INTO game_rooms (room_id, blob, saved_at, expires_at, version) "
                            "VALUES (?, ?, ?, ?, ?) "
                            "ON CONFLICT (room_id) DO UPDATE SET blob = excluded.blob, "
                            "saved_at = excluded.saved_at, expires_at = excluded.expires_at, "
                            "version = excluded.version WHERE game_rooms.version < excluded.version",
                            (room_id, raw, now, now + max(60, int(ttl or 86400)), version))
                        refused = cur.rowcount == 0
                    self._sets += 1
                    if self._sets % self.PRUNE_EVERY == 0:
                        conn.execute("DELETE FROM game_rooms WHERE expires_at < ?", (now,))
                    conn.commit()
                finally:
                    conn.close()
            except Exception:
                logger.warning("[game_store] could not save room %.8s (will retry)", room_id, exc_info=True)
                return False
            with self._lock:
                if self._versions.get(room_id, 0) == version:
                    self._dirty.pop(room_id, None)       # nothing changed while saving
                    if gone:
                        self._deleted.discard(room_id)
                        self._versions.pop(room_id, None)
                        self._ttls.pop(room_id, None)
                        self._db_locks.pop(room_id, None)
                if refused:
                    self._dirty.pop(room_id, None)
                    self._stale.add(room_id)
                    self.stale_refused += 1
            if refused:
                logger.warning("[game_store] room %.8s: the database has a newer copy (another instance); "
                               "this one (version %d) was not saved and will be reloaded", room_id, version)
                cb = self.on_stale
                if cb:
                    try:
                        cb(room_id)
                    except Exception:
                        logger.exception("[game_store] on_stale failed")
            return True

    def restore(self) -> int:
        """At start: delete the expired rows and say how many rooms wait in the
        database. They are loaded lazily, at first use (see the class notes)."""
        import time as _time
        from models.db import get_connection
        try:
            conn = get_connection()
            try:
                conn.execute("DELETE FROM game_rooms WHERE expires_at < ?", (_time.time(),))
                conn.commit()
                n = conn.execute("SELECT COUNT(*) FROM game_rooms").fetchone()[0]
            finally:
                conn.close()
        except Exception:
            logger.exception("[game_store] could not look at the saved rooms")
            return 0
        if n:
            logger.info("[game_store] %d running game(s) saved in the database (loaded at first use)", n)
        return int(n)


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
