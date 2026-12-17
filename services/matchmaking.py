"""services/matchmaking.py — In-memory matchmaking queue.

Follows the same "dev-friendly, no external deps" philosophy as MemoryGameStore.
A Redis-backed implementation can be added later following the same interface.

Queue entry shape:
    {
        "guest_id":    str,
        "display_name": str,
        "room_id":     str,      # pre-created waiting room
        "enqueued_at": float,    # time.time(): the place in line
        "alive_from":  float,    # the TTL counts from here (a restart renews it)
    }

The queue lives in memory; the waiting rooms are saved with the rest
(``blob["queued_at"]``), so after a restart ui/app.py puts their players back
in line (``requeue_restored``) at their old place.
"""

from __future__ import annotations

import threading
import time
import logging
from typing import Optional

logger = logging.getLogger(__name__)

QUEUE_TTL_SECONDS: float = 60.0


class MatchmakingQueue:
    """Thread-safe FIFO matchmaking queue (in-process, no external deps)."""

    def __init__(self) -> None:
        self._queue: list[dict] = []
        self._lock = threading.Lock()
        self._seen: set[str] = set()   # rooms this process has queued (a restart starts empty)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def enqueue(self, guest_id: str, display_name: str, room_id: str,
                enqueued_at: float | None = None) -> None:
        """Add or update a player's entry in the queue.  *enqueued_at* puts a
        player back at their old place (after a restart); their wait goes on."""
        now = time.time()
        with self._lock:
            # Remove any stale entry for the same guest first.
            self._queue = [e for e in self._queue if e["guest_id"] != guest_id]
            self._queue.append(
                {
                    "guest_id": guest_id,
                    "display_name": display_name,
                    "room_id": room_id,
                    "enqueued_at": enqueued_at if enqueued_at is not None else now,
                    "alive_from": now,
                }
            )
            self._queue.sort(key=lambda e: e["enqueued_at"])
            self._seen.add(room_id)
        logger.info("[matchmaking] enqueued guest %.8s (queue len=%d)", guest_id, len(self._queue))

    def pop_opponent(self, exclude_guest_id: str = "", avoid=None) -> Optional[dict]:
        """Remove and return the oldest entry that isn't *exclude_guest_id*
        and for which ``avoid(guest_id)`` is not true (blocked players,
        services/blocks.py: they stay in the queue for someone else).

        Stale entries (> QUEUE_TTL_SECONDS) are discarded.  Returns None if
        no suitable opponent is waiting.
        """
        with self._lock:
            now = time.time()
            # Purge stale
            self._queue = [e for e in self._queue if now - _alive(e) < QUEUE_TTL_SECONDS]
            candidates = [(i, e) for i, e in enumerate(self._queue) if e["guest_id"] != exclude_guest_id]
        for i, entry in candidates:                    # outside the lock: avoid() reads the database
            if avoid is not None and avoid(entry["guest_id"]):
                continue
            with self._lock:
                if i < len(self._queue) and self._queue[i] is entry:
                    return self._queue.pop(i)
                if entry in self._queue:
                    self._queue.remove(entry)
                    return entry
        return None

    def cancel(self, guest_id: str) -> list[str]:
        """Remove a specific player from the queue.  Returns their rooms' ids."""
        with self._lock:
            gone = [e["room_id"] for e in self._queue if e["guest_id"] == guest_id]
            self._queue = [e for e in self._queue if e["guest_id"] != guest_id]
        logger.info("[matchmaking] cancelled guest %.8s (removed=%s)", guest_id, bool(gone))
        return gone

    def knows(self, room_id: str) -> bool:
        """This process queued the room once: whatever happened since (a
        match, the TTL, a cancel) is its own doing, not a restart's."""
        with self._lock:
            return room_id in self._seen

    def is_queued(self, guest_id: str) -> bool:
        with self._lock:
            now = time.time()
            return any(
                e["guest_id"] == guest_id
                and now - _alive(e) < QUEUE_TTL_SECONDS
                for e in self._queue
            )

    def cleanup_stale(self) -> list[str]:
        """Remove entries older than QUEUE_TTL_SECONDS. Returns removed guest_ids."""
        with self._lock:
            now = time.time()
            stale = [e["guest_id"] for e in self._queue if now - _alive(e) >= QUEUE_TTL_SECONDS]
            self._queue = [e for e in self._queue if now - _alive(e) < QUEUE_TTL_SECONDS]
        if stale:
            logger.info("[matchmaking] cleaned up %d stale entries: %s", len(stale), stale)
        return stale

    def snapshot(self) -> list[dict]:
        """Return a copy of the current queue (for introspection/admin)."""
        with self._lock:
            now = time.time()
            return [
                {**e, "waiting_for": round(now - e["enqueued_at"], 1)}
                for e in self._queue
                if now - _alive(e) < QUEUE_TTL_SECONDS
            ]


def _alive(entry: dict) -> float:
    return max(entry["enqueued_at"], entry.get("alive_from") or 0.0)


def get_matchmaking_queue() -> MatchmakingQueue:
    """Factory — returns a shared in-memory queue.

    Called once at app init and stored on app.matchmaking_queue.
    A future Redis implementation would return a RedisMatchmakingQueue here.
    """
    return MatchmakingQueue()
