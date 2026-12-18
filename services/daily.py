"""The daily reward: one claim per day (Tunis day), a 7-day cycle of growing
XP, and the streak of days in a row.

Storage: ``daily_claims`` (models/migrations.py 0029), one row per player per
claimed day with the XP it gave. The streak is not stored: it is worked out
from the claimed days (``walk``), so it can never drift from them, and a
merge of two progressions (services/accounts.merge) simply joins the days.
The XP joins the level (services/stats.level ``bonus_xp``).

Rules:
- One claim per Tunis day; the server's clock decides (services/weeks).
  The primary key (guest_id, day) makes a second claim impossible, even from
  two devices at once.
- Day n of the cycle gives XP[n-1]; after day 7 the cycle starts again at
  day 1 while the streak keeps counting.
- Missing a day resets the streak to day 1, except one missed day per
  calendar week (Monday to Sunday, the week of the missed day): the grace day.
- Day 7 also unlocks the mint avatar frame (a player_goals row FRAME, once),
  a cosmetic placeholder. Not the Founder frame.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

from services import weeks

logger = logging.getLogger(__name__)

XP = (20, 30, 40, 50, 60, 80, 120)
CYCLE = len(XP)
FRAME = "frame_mint"


# ── Pure rules ──────────────────────────────────────────────────────────────

def walk(days: list[date]) -> dict:
    """The streak after the claimed *days* (any order): {"streak", "best",
    "graced": set of week keys whose grace day is used}."""
    streak = best = 0
    graced: set[str] = set()
    prev = None
    for d in sorted(set(days)):
        gap = (d - prev).days if prev else None
        if gap == 1:
            streak += 1
        elif gap == 2 and weeks.week_key(d - timedelta(days=1)) not in graced:
            graced.add(weeks.week_key(d - timedelta(days=1)))
            streak += 1
        else:
            streak = 1
        best = max(best, streak)
        prev = d
    return {"streak": streak, "best": best, "graced": graced, "last": prev}


def cycle_day(streak: int) -> int:
    """1..7: where a streak of *streak* days stands in the cycle."""
    return (streak - 1) % CYCLE + 1 if streak > 0 else 0


def view(days: list[date], today: date) -> dict:
    """What the player sees today: the live streak, whether today can be
    claimed, which cycle day it would be and the XP it gives."""
    w = walk(days)
    last = w["last"]
    claimed = last == today
    alive = 0
    if last is not None:
        gap = (today - last).days
        if gap <= 1 or (gap == 2 and weeks.week_key(today - timedelta(days=1)) not in w["graced"]):
            alive = w["streak"]
    nxt = alive + 1 if not claimed else alive
    pos = cycle_day(nxt) if not claimed else cycle_day(alive)
    done = pos if claimed else pos - 1                    # cycle days already ticked
    return {"streak": alive, "best": w["best"], "claimed": claimed, "can_claim": not claimed,
            "day": pos, "xp": XP[pos - 1], "done": done, "today": today.isoformat(),
            "track": [{"n": i + 1, "xp": x, "done": i < done, "next": (not claimed) and i + 1 == pos}
                      for i, x in enumerate(XP)]}


# ── Storage ─────────────────────────────────────────────────────────────────

def _days(conn, guest_id: str) -> list[date]:
    return [date.fromisoformat(r[0]) for r in conn.execute(
        "SELECT day FROM daily_claims WHERE guest_id = ?", (guest_id,))]


def state(guest_id: str) -> dict:
    today = weeks.local_day()
    if not guest_id:
        return view([], today)
    from models.db import get_connection
    conn = get_connection()
    try:
        out = view(_days(conn, guest_id), today)
        out["frame"] = bool(conn.execute("SELECT 1 FROM player_goals WHERE guest_id = ? AND goal = ?",
                                         (guest_id, FRAME)).fetchone())
        return out
    except Exception:
        logger.exception("[daily] state failed")
        return view([], today)
    finally:
        conn.close()


def claim(guest_id: str) -> dict:
    """Claim today's reward. {"ok", "already", "xp", "day", "frame_new", ...state}."""
    if not guest_id or guest_id in ("bot", "unknown"):
        return {"ok": False}
    today = weeks.local_day()
    from models.db import get_connection
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        days = _days(conn, guest_id)
        v = view(days, today)
        if v["claimed"]:
            conn.rollback()
            return {**v, "ok": True, "already": True, "xp": 0}
        now = weeks.iso(weeks.now())
        cur = conn.execute("INSERT INTO daily_claims (guest_id, day, xp, claimed_at) VALUES (?, ?, ?, ?) "
                           "ON CONFLICT DO NOTHING", (guest_id, today.isoformat(), v["xp"], now))
        if cur.rowcount == 0:                         # the other device was faster
            conn.rollback()
            return {**view(days + [today], today), "ok": True, "already": True, "xp": 0}
        frame_new = False
        if v["day"] == CYCLE:
            frame_new = conn.execute("INSERT INTO player_goals (guest_id, goal, achieved_at) VALUES (?, ?, ?) "
                                     "ON CONFLICT DO NOTHING", (guest_id, FRAME, now)).rowcount > 0
        conn.commit()
    except Exception:
        conn.rollback()
        logger.exception("[daily] claim failed")
        return {"ok": False}
    finally:
        conn.close()
    logger.info("[daily] %.8s day %d +%d XP", guest_id, v["day"], v["xp"])
    return {"ok": True, "already": False, "frame_new": frame_new, **view(days + [today], today),
            "xp": v["xp"], "day": v["day"]}


def bonus_xp(conn, guest_ids: list[str]) -> dict:
    """{guest_id: XP from daily rewards, missions and chests} (for the level)."""
    ids = [g for g in guest_ids if g]
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    out = {r[0]: int(r[1] or 0) for r in conn.execute(
        f"SELECT guest_id, SUM(xp) FROM daily_claims WHERE guest_id IN ({marks}) GROUP BY guest_id", ids)}
    from services import missions                     # claimed missions and chests join the same bonus
    for gid, xp in missions.bonus_xp(conn, ids).items():
        out[gid] = out.get(gid, 0) + xp
    return out
