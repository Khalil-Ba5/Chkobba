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

    Handoff (a lease per room)
        Every save also writes which instance saved it (``owner``) and until
        when it holds the room (``lease_until``, LEASE_S later; each save
        renews it). Another instance that loads a room still held elsewhere
        does not take it: ``held()`` is true, and the socket layer neither
        joins nor plays it (the page shows "Reconnexion…" and asks again).
        The old instance, stopping, saves everything and then ``release()``s
        its rooms (it writes nothing after that); the new one takes them at
        once. If the old one died without releasing, the lease runs out after
        at most LEASE_S. A save never replaces a row another instance holds.

        Handoff on demand: during the overlap the old instance is still
        healthy, so the new one does not wait for it to stop. When a page
        asks the new instance for a held room, it ``request_handoff``s it (sets
        ``wanted_at`` on the row). The old one looks every HANDOFF_POLL_S,
        ``give``s each wanted room (under the room lock: saves it, releases
        its row) and tells that room's pages to reconnect (``on_given``), so
        they reach the new instance too. The new one ``claim``s the row when
        it takes the room, so the old one can never write it again. LEASE_S
        is then only the fallback for an instance that died.
        An instance never forfeits a seat in a room it is giving away or that
        another instance asked for (``may_forfeit``): waiting on the handoff
        is the server's fault, and the new owner's clocks get that time back
        (a loaded room is "restored": services/game_restore.py).
        So during a deploy overlap a move is made on one copy only and is
        never undone. CHKOBBA_ROOM_LEASE=0 turns the handoff off (versions
        only), for the before/after measurement.
    """

    PRUNE_EVERY = 500          # saves between two clean-ups of expired rows
    BEHIND_ALERT_S = 15.0      # the oldest unsaved change is this old: log an error
    MISS_TTL_S = 3.0           # a room the database does not have either: ask again after this
    RETRY_S = (0.5, 1, 2, 5, 10)
    LEASE_S = float(os.environ.get("CHKOBBA_ROOM_LEASE_S", "15"))
    HELD_CHECK_S = 0.3         # a held room's row is read again at most this often
    HANDOFF_POLL_S = 0.5       # the old instance looks for wanted rooms this often
    GIVEN_HOLD_S = 120.0       # a room given away is not taken back for this long

    def __init__(self, write_behind: bool | None = None) -> None:
        super().__init__()
        import uuid
        self.instance = uuid.uuid4().hex[:16]   # this process, as an owner of rooms
        self.lease = os.environ.get("CHKOBBA_ROOM_LEASE", "1") != "0"
        self._held: dict[str, float] = {}       # room -> last check; held by another instance
        self.released = False                   # stopping: this instance writes nothing more
        self._given: dict[str, float] = {}      # room -> when given to another instance
        self.on_given = None                    # callback(room_id): tell its pages to reconnect
        self.handoffs_given = 0
        # Someone is connected to this instance (set by ui/app.py). With
        # nobody here the store sends the database nothing on its own, so a
        # Neon compute can scale to zero (see docs/OPERATIONS.md).
        self.busy = lambda: True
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
            if _time.monotonic() - miss < self.MISS_TTL_S:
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
        mem = super().list_active()
        # The database is asked only while it can tell something new: at
        # first, while someone is connected, or while it has rooms memory
        # does not. An idle instance sends it nothing (Neon scale to zero).
        due = cached is None or (_time.monotonic() - cached[0] >= self.LIST_TTL_S
                                 and (bool(cached[1] - set(mem)) or self._busy_now()))
        if due:
            try:
                from models.db import get_connection
                conn = get_connection()
                try:
                    cached = (_time.monotonic(), {r[0] for r in conn.execute(
                        "SELECT room_id FROM game_rooms WHERE expires_at >= ?", (now,))})
                finally:
                    conn.close()
                self._db_ids = cached
            except Exception:
                logger.warning("[game_store] could not list the saved rooms; memory only")
                cached = cached or (_time.monotonic(), set())
        # Memory's rooms in their order (oldest first, as before), then the
        # ones only the database has.
        extra = sorted(cached[1] - set(mem))
        with self._lock:
            return [i for i in mem + extra if i not in self._deleted]

    def _busy_now(self) -> bool:
        try:
            return bool(self.busy())
        except Exception:
            return True

    def _load(self, room_id: str, *, only_if_newer: bool = False) -> Optional[dict]:
        """Read *room_id* from the database into memory (None: no such row)."""
        import time as _time
        from models.db import get_connection
        from services.game_restore import mark_restored
        try:
            conn = get_connection()
            try:
                row = conn.execute("SELECT blob, saved_at, version, owner, lease_until FROM game_rooms "
                                   "WHERE room_id = ? AND expires_at >= ?", (room_id, _time.time())).fetchone()
            finally:
                conn.close()
        except Exception:
            logger.warning("[game_store] could not read room %.8s; keeping what memory has", room_id)
            with self._lock:
                return self._store.get(room_id)
        with self._lock:
            if row is None:
                self._stale.discard(room_id)
                self._misses[room_id] = _time.monotonic()
                if len(self._misses) > 10_000:
                    self._misses.clear()
                return self._store.get(room_id) if only_if_newer else None
            version = int(row[2] or 0)
            if self._foreign(row[3], row[4]):
                self._held.setdefault(room_id, 0.0)   # the first held() reads the row (and asks for it)
            else:
                self._held.pop(room_id, None)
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

    def _foreign(self, owner, lease_until) -> bool:
        import time as _time
        return bool(self.lease and owner and owner != self.instance and float(lease_until or 0) > _time.time())

    def held(self, room_id: str) -> bool:
        """True while another instance holds the room (see "Handoff"): this
        one must not join or play it yet. Once released (or the lease ran
        out), the newest copy is loaded and False is returned."""
        import time as _time
        from models.db import get_connection
        if self._gave(room_id):
            if not self._unclaimed(room_id):
                return True                       # given away: the other instance plays it
            with self._lock:                      # nobody took it (the asker went away): take it back
                self._given.pop(room_id, None)
                self._held[room_id] = 0.0
        with self._lock:
            last = self._held.get(room_id)
        if last is None:
            return False
        if _time.monotonic() - last < self.HELD_CHECK_S:
            return True
        try:
            conn = get_connection()
            try:
                row = conn.execute("SELECT owner, lease_until, wanted_at FROM game_rooms WHERE room_id = ?",
                                   (room_id,)).fetchone()
                if row is not None and self._foreign(row[0], row[1]) and not float(row[2] or 0):
                    self.request_handoff(room_id, conn)
            finally:
                conn.close()
        except Exception:
            with self._lock:
                self._held[room_id] = _time.monotonic()
            return True                           # cannot tell: keep waiting
        if row is not None and self._foreign(row[0], row[1]):
            with self._lock:
                self._held[room_id] = _time.monotonic()
            return True
        if not self.claim(room_id):
            with self._lock:
                self._held[room_id] = _time.monotonic()
            return True                           # a third instance was faster
        with self._lock:
            self._held.pop(room_id, None)
            self._stale.add(room_id)              # take what the old owner saved last
        self.get(room_id)
        logger.info("[game_store] room %.8s handed over to this instance", room_id)
        return False

    def _gave(self, room_id: str) -> bool:
        import time as _time
        with self._lock:
            at = self._given.get(room_id)
            if at is None:
                return False
            if _time.monotonic() - at < self.GIVEN_HOLD_S:
                return True
            self._given.pop(room_id, None)
            return False

    UNCLAIMED_S = 5.0          # a room given away and still not taken after this: take it back

    def _unclaimed(self, room_id: str) -> bool:
        import time as _time
        from models.db import get_connection
        with self._lock:
            at = self._given.get(room_id, float("-inf"))
        if _time.monotonic() - at < self.UNCLAIMED_S:
            return False
        try:
            conn = get_connection()
            try:
                row = conn.execute("SELECT owner, lease_until FROM game_rooms WHERE room_id = ?",
                                   (room_id,)).fetchone()
            finally:
                conn.close()
        except Exception:
            return False
        return row is not None and not self._foreign(row[0], row[1])

    def request_handoff(self, room_id: str, conn=None) -> None:
        """Ask the instance holding *room_id* to give it to this one now."""
        import time as _time
        from models.db import get_connection
        own = conn is None
        conn = conn or get_connection()
        try:
            conn.execute("UPDATE game_rooms SET wanted_at = ?, wanted_by = ? WHERE room_id = ? "
                         "AND owner IS NOT NULL AND owner <> ? AND wanted_at = 0",
                         (_time.time(), self.instance, room_id, self.instance))
            conn.commit()
        finally:
            if own:
                conn.close()
        logger.info("[game_store] room %.8s: asked its instance to hand it over", room_id)

    def claim(self, room_id: str) -> bool:
        """Take a released (or expired) room's row: from now on only this
        instance writes it. False if another instance holds it."""
        import time as _time
        from models.db import get_connection
        if not self.lease:
            return True
        now = _time.time()
        conn = get_connection()
        try:
            cur = conn.execute("UPDATE game_rooms SET owner = ?, lease_until = ?, wanted_at = 0, wanted_by = NULL "
                               "WHERE room_id = ? AND (owner IS NULL OR owner = ? OR lease_until < ?)",
                               (self.instance, now + self.LEASE_S, room_id, self.instance, now))
            conn.commit()
            return cur.rowcount != 0 or conn.execute(
                "SELECT 1 FROM game_rooms WHERE room_id = ?", (room_id,)).fetchone() is None
        finally:
            conn.close()

    def give(self, room_id: str) -> bool:
        """Another instance asked for *room_id*: save it and let it go. Under
        the room lock, so no move is half made; from here on this instance
        neither plays nor writes it. True when given."""
        import time as _time
        from models.db import get_connection
        with self.room_lock(room_id):
            with self._lock:
                self._given[room_id] = _time.monotonic()
            ok = False
            for _ in range(3):
                if self._save(room_id) and room_id not in self._dirty:
                    ok = True
                    break
                _time.sleep(0.2)
            if ok:
                try:
                    conn = get_connection()
                    try:
                        conn.execute("UPDATE game_rooms SET owner = NULL, lease_until = 0 "
                                     "WHERE room_id = ? AND owner = ?", (room_id, self.instance))
                        conn.commit()
                    finally:
                        conn.close()
                except Exception:
                    ok = False
            if not ok:                            # not saved: keep it (asked again at the next look)
                with self._lock:
                    self._given.pop(room_id, None)
                logger.warning("[game_store] room %.8s: could not hand it over yet", room_id)
                return False
            with self._lock:
                self._stale.add(room_id)
                self.handoffs_given += 1
        logger.warning("[game_store] room %.8s handed over to the new instance", room_id)
        cb = self.on_given
        if cb:
            try:
                cb(room_id)
            except Exception:
                logger.exception("[game_store] on_given failed")
        return True

    def _serve_handoffs(self) -> None:
        """The old instance: give every room another instance asked for."""
        import time as _time
        from models.db import get_connection
        now = _time.monotonic()                 # only for the poll interval
        if not self.lease or self.released or now - getattr(self, "_polled", float("-inf")) < self.HANDOFF_POLL_S:
            return
        self._polled = now
        if not self._active():
            return                                # no game anyone plays here: nothing to give
        try:
            conn = get_connection()
            try:
                wanted = [r[0] for r in conn.execute(
                    "SELECT room_id FROM game_rooms WHERE owner = ? AND wanted_at > 0 "
                    "AND (wanted_by IS NULL OR wanted_by <> ?)", (self.instance, self.instance))]
            finally:
                conn.close()
        except Exception:
            return
        for room_id in wanted:
            self.give(room_id)

    def busy_elsewhere(self, room_id: str) -> bool:
        """Memory only: given away, or known to be held by another instance."""
        with self._lock:
            held = room_id in self._held
        return held or self._gave(room_id)

    def may_forfeit(self, room_id: str) -> bool:
        """A seat's reconnect window ran out here: may this instance give it
        away? Not if the room is (being) handed to another instance: the
        player may be waiting there, and that wait is the server's fault."""
        from models.db import get_connection
        if not self.lease:
            return True
        if self.busy_elsewhere(room_id):
            return False
        try:
            conn = get_connection()
            try:
                row = conn.execute("SELECT owner, lease_until, wanted_at FROM game_rooms WHERE room_id = ?",
                                   (room_id,)).fetchone()
            finally:
                conn.close()
        except Exception:
            return True
        return row is None or not (float(row[2] or 0) or self._foreign(row[0], row[1]))

    def release(self) -> int:
        """Stopping (after the last flush): give up every room this instance
        holds, so the next one takes them at once. Nothing is written after."""
        from models.db import get_connection
        self.released = True
        try:
            conn = get_connection()
            try:
                cur = conn.execute("UPDATE game_rooms SET owner = NULL, lease_until = 0 "
                                   "WHERE owner = ?",
                                   (self.instance,))
                conn.commit()
                n = cur.rowcount
            finally:
                conn.close()
        except Exception:
            logger.exception("[game_store] could not release the rooms (their lease runs out in %.0f s)",
                             self.LEASE_S)
            return 0
        logger.warning("[game_store] released %d room(s) to the next instance", n)
        return n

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
        if self._gave(room_id):
            logger.warning("[game_store] room %.8s was handed over: this change is not saved here", room_id)
            return
        with self._lock:
            self._store[room_id] = state
            self._versions[room_id] = self._versions.get(room_id, 0) + 1
            self._ttls[room_id] = ttl_seconds
            self._deleted.discard(room_id)
            self._misses.pop(room_id, None)
            self._dirty.setdefault(room_id, _time.monotonic())
        self._queued(room_id)

    def delete(self, room_id: str) -> None:
        import time as _time
        if self._gave(room_id):
            return
        with self._lock:
            self._store.pop(room_id, None)
            self._versions[room_id] = self._versions.get(room_id, 0) + 1
            self._deleted.add(room_id)
            self._stale.discard(room_id)
            self._dirty.setdefault(room_id, _time.monotonic())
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
            return (_time.monotonic() - min(self._dirty.values())) if self._dirty else 0.0

    def flush(self, timeout: float = 20.0) -> bool:
        """Save every pending room now. True when nothing is left."""
        import time as _time
        end = _time.monotonic() + timeout
        while _time.monotonic() < end:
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

    def _active(self) -> bool:
        """Holds a game someone is connected to: leases and handoff requests
        need watching. Otherwise the leases simply run out, which is right:
        nobody plays here, so a new instance may take the rooms at once."""
        with self._lock:
            if not self._store:
                return False
        try:
            return bool(self.busy())
        except Exception:
            return True

    def _renew_leases(self) -> None:
        """Keep holding this instance's rooms while it runs, a quiet game too
        (a save renews only the room it saves)."""
        import time as _time
        from models.db import get_connection
        now = _time.time()
        if not self.lease or self.released or _time.monotonic() - getattr(self, "_renewed", float("-inf")) < self.LEASE_S / 3:
            return
        self._renewed = _time.monotonic()      # interval only; now (wall clock) goes in the row
        if not self._active():
            return
        try:
            conn = get_connection()
            try:
                conn.execute("UPDATE game_rooms SET lease_until = ? WHERE owner = ? AND lease_until > 0",
                             (now + self.LEASE_S, self.instance))
                conn.commit()
            finally:
                conn.close()
        except Exception:
            logger.warning("[game_store] could not renew the room leases (will retry)")

    def _write_loop(self) -> None:
        import time as _time
        while True:
            self._wake.wait(self.HANDOFF_POLL_S if self.lease else 1.0)
            self._wake.clear()
            self._renew_leases()
            self._serve_handoffs()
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
                if self.released:                    # stopped: the next instance owns the rooms
                    self._dirty.pop(room_id, None)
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
                    # Never over a newer copy, nor over a room another instance holds.
                    if self.lease:
                        mine = "(game_rooms.owner IS NULL OR game_rooms.owner = ? OR game_rooms.lease_until < ?)"
                        mine_args: tuple = (self.instance, now)
                    else:
                        mine, mine_args = "1 = 1", ()
                    if raw is None:
                        cur = conn.execute("DELETE FROM game_rooms WHERE room_id = ? AND version < ? AND "
                                           + mine.replace("game_rooms.", ""), (room_id, version) + mine_args)
                        refused = False
                    else:
                        cur = conn.execute(
                            "INSERT INTO game_rooms (room_id, blob, saved_at, expires_at, version, owner, lease_until) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?) "
                            "ON CONFLICT (room_id) DO UPDATE SET blob = excluded.blob, "
                            "saved_at = excluded.saved_at, expires_at = excluded.expires_at, "
                            "version = excluded.version, owner = excluded.owner, lease_until = excluded.lease_until, "
                            "wanted_at = CASE WHEN game_rooms.owner = excluded.owner THEN game_rooms.wanted_at "
                            "ELSE 0 END, "
                            "wanted_by = CASE WHEN game_rooms.owner = excluded.owner THEN game_rooms.wanted_by "
                            "ELSE NULL END "
                            "WHERE game_rooms.version < excluded.version AND " + mine,
                            (room_id, raw, now, now + max(60, int(ttl or 86400)), version,
                             self.instance, now + self.LEASE_S) + mine_args)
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
