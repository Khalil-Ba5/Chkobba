"""When players are around: guests.last_seen_at and one row per player per
active day (player_activity), for the admin dashboard and player pages.

Written at most every 5 minutes per player and process (a page load or a
socket connection calls seen()). Only the day is kept per day, never the
time or the IP. Rows older than KEEP_DAYS are removed.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

EVERY_S = 300
KEEP_DAYS = 35
_lock = threading.Lock()
_last: dict[str, float] = {}
_pruned_day = ""


def seen(guest_id: str | None, now: float | None = None) -> None:
    if not guest_id or guest_id in ("bot", "unknown"):
        return
    t = time.time() if now is None else now
    with _lock:
        if t - _last.get(guest_id, float("-inf")) < EVERY_S:
            return
        _last[guest_id] = t
        if len(_last) > 50_000:
            _last.clear()
    dt = datetime.fromtimestamp(t, timezone.utc)
    day = dt.strftime("%Y-%m-%d")
    from models.db import get_connection
    conn = get_connection()
    try:
        conn.execute("UPDATE guests SET last_seen_at = ? WHERE guest_id = ?",
                     (dt.isoformat(timespec="seconds"), guest_id))
        conn.execute("INSERT INTO player_activity (day, guest_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
                     (day, guest_id))
        global _pruned_day
        if _pruned_day != day:
            _pruned_day = day
            cutoff = (dt - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
            conn.execute("DELETE FROM player_activity WHERE day < ?", (cutoff,))
        conn.commit()
    except Exception:
        logger.exception("activity: could not record %s", guest_id[:8])
    finally:
        conn.close()


def forget(guest_id: str) -> None:
    with _lock:
        _last.pop(guest_id, None)
