"""Asking players to save their progress, and our own numbers about it.

    record(event, moment)  -> one line in account_events (no guest id):
        prompt_shown | prompt_dismissed | linked, by moment
    counts(days=30)        -> {event: {moment: n}} for the admin dashboard
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from models.db import get_connection

logger = logging.getLogger(__name__)

EVENTS = ("prompt_shown", "prompt_dismissed", "linked")


def record(event: str, moment: str = "") -> None:
    if event not in EVENTS:
        return
    try:
        conn = get_connection()
        try:
            conn.execute("INSERT INTO account_events (at, event, moment) VALUES (?, ?, ?)",
                         (datetime.now(timezone.utc).isoformat(), event, (moment or "")[:24]))
            conn.commit()
        finally:
            conn.close()
    except Exception:
        logger.exception("[account] metric not recorded")


def counts(days: int = 30) -> dict:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    out: dict = {e: {} for e in EVENTS}
    conn = get_connection()
    try:
        for r in conn.execute("SELECT event, moment, COUNT(*) AS n FROM account_events WHERE at >= ? "
                              "GROUP BY event, moment", (since,)):
            out.setdefault(r["event"], {})[r["moment"] or "other"] = int(r["n"])
    finally:
        conn.close()
    return out
