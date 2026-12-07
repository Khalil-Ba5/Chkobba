"""Play sessions, for the admin dashboard's "average session length".

A session runs from a player's first open connection (any page with a
socket) until their last one closes; a new connection within GAP_S of the
last close continues the same session (moving from page to page). Only a
per-day total is stored: player_sessions(day, guest_id, sessions, seconds),
never a time of day or an IP. Rows older than activity.KEEP_DAYS are removed.

Kept in memory per process: a restart loses the sessions still open (they
are not counted). One process serves the game (render.yaml).
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

GAP_S = 300                    # a reconnect within 5 minutes is the same session
MAX_S = 6 * 3600               # a longer one (a tab left open) counts as 6 hours
_lock = threading.Lock()
_open: dict[str, list] = {}    # guest -> [sockets open, session start]
_closed: dict[str, tuple] = {}  # guest -> (session start, last close): may still resume
_pruned_day = ""


def connected(guest_id: str, now: float | None = None) -> None:
    t = time.time() if now is None else now
    done = []
    with _lock:
        done = _take_expired(t)
        o = _open.get(guest_id)
        if o:
            o[0] += 1
        else:
            prev = _closed.pop(guest_id, None)
            _open[guest_id] = [1, prev[0] if prev and t - prev[1] <= GAP_S else t]
            if prev and t - prev[1] > GAP_S:
                done.append((guest_id, prev[0], prev[1]))
    _store(done)


def disconnected(guest_id: str, now: float | None = None) -> None:
    t = time.time() if now is None else now
    with _lock:
        o = _open.get(guest_id)
        if not o:
            return
        o[0] -= 1
        if o[0] <= 0:
            del _open[guest_id]
            _closed[guest_id] = (o[1], t)
        done = _take_expired(t)
    _store(done)


def flush(now: float | None = None) -> int:
    """Store the sessions that can no longer resume (also called by tests)."""
    t = time.time() if now is None else now
    with _lock:
        done = _take_expired(t)
    _store(done)
    return len(done)


def _take_expired(t: float) -> list:
    done = [(g, s, e) for g, (s, e) in _closed.items() if t - e > GAP_S]
    for g, _s, _e in done:
        _closed.pop(g, None)
    return done


def _store(done: list) -> None:
    if not done:
        return
    from services.activity import KEEP_DAYS
    from models.db import get_connection
    global _pruned_day
    conn = get_connection()
    try:
        for gid, start, end in done:
            secs = int(min(MAX_S, max(0, end - start)))
            day = datetime.fromtimestamp(start, timezone.utc).strftime("%Y-%m-%d")
            conn.execute(
                "INSERT INTO player_sessions (day, guest_id, sessions, seconds) VALUES (?, ?, 1, ?) "
                "ON CONFLICT (day, guest_id) DO UPDATE SET sessions = player_sessions.sessions + 1, "
                "seconds = player_sessions.seconds + excluded.seconds", (day, gid, secs))
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if _pruned_day != today:
            _pruned_day = today
            cutoff = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
            conn.execute("DELETE FROM player_sessions WHERE day < ?", (cutoff,))
        conn.commit()
    except Exception:
        conn.rollback()
        logger.exception("sessions: could not store %d session(s)", len(done))
    finally:
        conn.close()


def reset() -> None:
    """Tests: forget everything in memory."""
    with _lock:
        _open.clear()
        _closed.clear()
