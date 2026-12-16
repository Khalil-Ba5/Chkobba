"""The player's city: optional, one of Tunisia's 24 governorates or
"diaspora" (abroad). Shown publicly on the weekly leaderboard (each
player's line, and the Cities tab); cleared when the account is deleted
(services/moderation.delete_account).

Changes: the first choice any time; after that at most one change per
leaderboard week (Monday to Monday, Africa/Tunis; services/weeks.py).
Removing the city counts as a change.

The city ranking (``ranking``): each city's points are the sum of its 10
best ranked players this week (TOP_PER_CITY), so a big city does not win just
by having more players and a small one is not left behind.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime

from services import weeks

logger = logging.getLogger(__name__)

CITIES = ("tunis", "ariana", "ben_arous", "manouba", "nabeul", "zaghouan", "bizerte", "beja", "jendouba",
          "kef", "siliana", "sousse", "monastir", "mahdia", "sfax", "kairouan", "kasserine", "sidi_bouzid",
          "gabes", "medenine", "tataouine", "gafsa", "tozeur", "kebili", "diaspora")
TOP_PER_CITY = 10


def get(guest_id: str) -> dict:
    """{"city": key or None, "can_change": bool, "next_change": week key or None}."""
    out = {"city": None, "can_change": True, "next_change": None}
    if not guest_id:
        return out
    from models.db import get_connection
    conn = get_connection()
    try:
        row = conn.execute("SELECT city, city_changed_at FROM guests WHERE guest_id = ?", (guest_id,)).fetchone()
    except Exception:
        logger.exception("[cities] read failed")
        row = None
    finally:
        conn.close()
    if row:
        out["city"] = row["city"] if row["city"] in CITIES else None
        out["can_change"], out["next_change"] = _can_change(row["city"], row["city_changed_at"])
    return out


def _can_change(city, changed_at) -> tuple[bool, str | None]:
    if not changed_at:
        return True, None
    week = weeks.week_key(weeks.local_day(datetime.fromisoformat(changed_at)))
    if week != weeks.week_key():
        return True, None
    return False, weeks.week_bounds(week)[1].astimezone(weeks.TZ).date().isoformat()


def set_city(guest_id: str, city: str | None) -> dict:
    """Choose, change or remove (None) the city. {"ok"} or {"error": "bad_city" | "city_wait", "next"}."""
    city = city or None
    if city is not None and city not in CITIES:
        return {"error": "bad_city"}
    from models.db import get_connection
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT city, city_changed_at FROM guests WHERE guest_id = ?", (guest_id,)).fetchone()
        if not row:
            conn.rollback()
            return {"error": "generic"}
        if row["city"] == city:
            conn.rollback()
            return {"ok": True, "city": city}
        first = row["city"] is None and row["city_changed_at"] is None
        if not first:
            ok, nxt = _can_change(row["city"], row["city_changed_at"])
            if not ok:
                conn.rollback()
                return {"error": "city_wait", "next": nxt}
        conn.execute("UPDATE guests SET city = ?, city_changed_at = ? WHERE guest_id = ?",
                     (city, None if first else weeks.iso(weeks.now()), guest_id))
        conn.commit()
        return {"ok": True, "city": city}
    except Exception:
        conn.rollback()
        logger.exception("[cities] set failed")
        return {"error": "generic"}
    finally:
        conn.close()


def of(conn, guest_ids: list[str]) -> dict:
    """{guest_id: city} for several players."""
    ids = [g for g in guest_ids if g]
    out = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        marks = ",".join("?" * len(chunk))
        out.update({r[0]: r[1] for r in conn.execute(
            f"SELECT guest_id, city FROM guests WHERE guest_id IN ({marks}) AND city IS NOT NULL", chunk)
            if r[1] in CITIES})
    return out


def ranking(ranked: list[dict], city_of: dict) -> list[dict]:
    """Cities by the points of their TOP_PER_CITY best ranked players:
    [{"city", "rank", "points", "players" (counted), "members" (ranked)}]."""
    by: dict = defaultdict(list)
    for r in ranked:                         # ranked is best first
        c = city_of.get(r["guest_id"])
        if c:
            by[c].append(r["points"])
    rows = [{"city": c, "points": sum(p[:TOP_PER_CITY]), "players": min(len(p), TOP_PER_CITY), "members": len(p)}
            for c, p in by.items()]
    rows.sort(key=lambda x: (-x["points"], -x["players"], CITIES.index(x["city"])))
    for i, r in enumerate(rows):
        r["rank"] = i + 1
    return rows
