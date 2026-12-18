"""Daily missions and the weekly chest.

Every Tunis day (services/weeks) a player has 3 missions drawn from POOL; ten
completed missions in a Monday-to-Monday week open one chest. No money, no
coins: the rewards are XP (the level's bonus XP, services/daily.bonus_xp) and,
from the chest, a cosmetic placeholder (a card back or a frame) kept as one
``player_goals`` row, shown as a badge like the mint frame.

Where things come from (nothing is counted twice):
- Progress is worked out on read from ``player_matches``, the one record of
  finished games: games that ended that Tunis day, not abandoned, not
  uncounted, not won by the opponent leaving. There is no progress counter.
  A win against the computer counts only on medium or hard (bot_level).
- ``daily_missions`` keeps which 3 missions a player has for a day (so the
  free change survives) and when each was reached, seen and claimed.
- The draw is a pure function of (player, day): the same player gets the same
  3 missions all day on every device; the missions of two days differ.
- Rewards are claimed once: the claim is one UPDATE that only succeeds while
  ``claimed_at`` is empty, and the weekly chest is one row per (player, week).

The draw: one easy mission that can be done against the computer, one other
mission of any tier, one medium mission, never two of the same family.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import date, datetime, time, timedelta

from services import weeks

logger = logging.getLogger(__name__)

CHEST_NEED = 10                  # completed missions in a week for the chest
CHEST_XP = 150
# The chest's cosmetic placeholders. Never the Founder frame, never the mint frame.
CHEST_ITEMS = ("back_zellige", "back_sidi", "frame_olive", "frame_henna")

# id: (family, tier, target, xp, doable against the computer)
POOL = {
    "play3":    ("play",    "easy",   3, 15, True),
    "play5":    ("play",    "medium", 5, 30, True),
    "chkobba1": ("chkobba", "easy",   1, 20, True),
    "chkobba2": ("chkobba", "medium", 2, 35, True),
    "haya1":    ("haya",    "easy",   1, 20, True),
    "karta1":   ("karta",   "easy",   1, 15, True),
    "win1":     ("win",     "medium", 1, 25, True),
    "win2":     ("win",     "medium", 2, 40, True),
    "win_online": ("online", "medium", 1, 35, False),
    "win_bot":  ("computer", "medium", 1, 30, True),
    "friends1": ("friends", "medium", 1, 25, False),
}


def spec(mid: str) -> dict:
    fam, tier, target, xp, bot = POOL[mid]
    return {"id": mid, "family": fam, "tier": tier, "target": target, "xp": xp, "bot_ok": bot}


# ── The draw (pure) ─────────────────────────────────────────────────────────

def _order(guest_id: str, day: date, ids) -> list[str]:
    """*ids* in an order that depends on the player and the day only."""
    return sorted(ids, key=lambda m: hashlib.sha256(f"{guest_id}|{day.isoformat()}|{m}".encode()).hexdigest())


def draw(guest_id: str, day: date) -> list[str]:
    """The 3 missions of *guest_id* on *day* (slots 0, 1, 2)."""
    ids = list(POOL)
    first = _order(guest_id, day, [m for m in ids if POOL[m][1] == "easy" and POOL[m][4]])[0]
    used = {POOL[first][0]}
    second = next(m for m in _order(guest_id, day, ids) if POOL[m][0] not in used)
    used.add(POOL[second][0])
    third = next(m for m in _order(guest_id, day, [m for m in ids if POOL[m][1] == "medium"])
                 if POOL[m][0] not in used)
    return [first, second, third]


def replacement(guest_id: str, day: date, current: list[str], slot: int) -> str | None:
    """The mission that takes the place of slot *slot* in a free change: the
    same tier, a family not already in the other slots, and the 3 keep at least
    one that can be done against the computer."""
    others = [m for i, m in enumerate(current) if i != slot]
    fams = {POOL[m][0] for m in others}
    tier = POOL[current[slot]][1]
    for m in _order(guest_id, day, POOL):
        if m == current[slot] or POOL[m][1] != tier or POOL[m][0] in fams:
            continue
        if not any(POOL[x][4] for x in others + [m]):
            continue
        return m
    return None


# ── Progress (from the games) ───────────────────────────────────────────────

def day_bounds(day: date) -> tuple[str, str]:
    """(start, end) of a Tunis day as player_matches.ended_at strings (UTC)."""
    start = datetime.combine(day, time(0), weeks.TZ)
    end = datetime.combine(day + timedelta(days=1), time(0), weeks.TZ)
    return weeks.iso(start), weeks.iso(end)


def measures(conn, guest_id: str, day: date) -> dict:
    """What the player did on *day*: the number each mission family counts."""
    lo, hi = day_bounds(day)
    r = conn.execute(
        "SELECT COUNT(*), "
        "SUM(CASE WHEN result = 'W' AND category = 'online' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN result = 'W' AND category = 'bot' AND bot_level IN ('medium', 'hard') THEN 1 ELSE 0 END), "
        "SUM(COALESCE(chkobbas, 0)), SUM(COALESCE(haya, 0)), SUM(COALESCE(friends, 0)), "
        "SUM(COALESCE(kartas, 0) + COALESCE(dinaris, 0)) "
        "FROM player_matches WHERE guest_id = ? AND abandoned = 0 AND uncounted = 0 AND forfeit_win = 0 "
        "AND ended_at >= ? AND ended_at < ?", (guest_id, lo, hi)).fetchone()
    n = [int(x or 0) for x in r]
    return {"play": n[0], "online": n[1], "computer": n[2], "win": n[1] + n[2],
            "chkobba": n[3], "haya": n[4], "friends": n[5], "karta": n[6]}


def progress(mid: str, m: dict) -> int:
    fam = POOL[mid][0]
    return min(POOL[mid][2], m.get(fam, 0))


# ── State ───────────────────────────────────────────────────────────────────

def _seconds_to_midnight() -> int:
    nxt = datetime.combine(weeks.local_day() + timedelta(days=1), time(0), weeks.TZ)
    return max(0, int((nxt - weeks.now()).total_seconds()))


def _rows(conn, guest_id: str, lo: date, hi: date) -> list:
    return conn.execute(
        "SELECT day, slot, mission, changed, done_at, seen_at, claimed_at, xp FROM daily_missions "
        "WHERE guest_id = ? AND day >= ? AND day <= ? ORDER BY day, slot",
        (guest_id, lo.isoformat(), hi.isoformat())).fetchall()


def _week_before(conn, guest_id: str, today: date, write: bool) -> int:
    """Missions completed this week before today. Past days that were never
    looked at again are settled once (closed = 1), so a game won late in the
    day still counts."""
    mon = weeks.monday(today)
    now = weeks.iso(weeks.now())
    for r in conn.execute("SELECT day, slot, mission FROM daily_missions WHERE guest_id = ? AND day >= ? AND day < ? "
                          "AND done_at IS NULL AND closed = 0", (guest_id, mon.isoformat(), today.isoformat())).fetchall():
        if not write:
            continue
        d = date.fromisoformat(r[0])
        if progress(r[2], measures(conn, guest_id, d)) >= POOL[r[2]][2]:
            conn.execute("UPDATE daily_missions SET done_at = ?, closed = 1 WHERE guest_id = ? AND day = ? AND slot = ?",
                         (now, guest_id, r[0], r[1]))
        else:
            conn.execute("UPDATE daily_missions SET closed = 1 WHERE guest_id = ? AND day = ? AND slot = ?",
                         (guest_id, r[0], r[1]))
    return int(conn.execute(
        "SELECT COUNT(*) FROM daily_missions WHERE guest_id = ? AND day >= ? AND day < ? AND done_at IS NOT NULL",
        (guest_id, mon.isoformat(), today.isoformat())).fetchone()[0])


def _state(conn, guest_id: str, write: bool, mark_seen: bool) -> dict:
    today = weeks.local_day()
    now = weeks.iso(weeks.now())
    d = today.isoformat()
    rows = {r[1]: r for r in _rows(conn, guest_id, today, today)}
    if write and len(rows) < 3:
        for slot, mid in enumerate(draw(guest_id, today)):
            conn.execute("INSERT INTO daily_missions (guest_id, day, slot, mission) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT DO NOTHING", (guest_id, d, slot, mid))
        rows = {r[1]: r for r in _rows(conn, guest_id, today, today)}
    drawn = draw(guest_id, today)
    m = measures(conn, guest_id, today)
    missions, any_changed = [], any(r[3] for r in rows.values())
    for slot in range(3):
        r = rows.get(slot)
        mid = r[2] if r else drawn[slot]
        s = spec(mid)
        have = progress(mid, m)
        done = have >= s["target"]
        done_at = r[4] if r else None
        if write and r and done and not done_at:
            conn.execute("UPDATE daily_missions SET done_at = ? WHERE guest_id = ? AND day = ? AND slot = ? "
                         "AND done_at IS NULL", (now, guest_id, d, slot))
        claimed = bool(r and r[6])
        seen = bool(r and r[5])
        missions.append({**s, "slot": slot, "progress": have, "done": done, "claimed": claimed, "seen": seen,
                         "xp_won": int(r[7]) if r else 0, "changed": bool(r and r[3])})
    unseen = any(x["done"] and not x["seen"] for x in missions)
    if write and mark_seen:
        conn.execute("UPDATE daily_missions SET seen_at = ? WHERE guest_id = ? AND day = ? AND done_at IS NOT NULL "
                     "AND seen_at IS NULL", (now, guest_id, d))
    for x in missions:
        x["can_change"] = (not any_changed) and not x["done"] and not x["claimed"] and replacement(
            guest_id, today, [y["id"] for y in missions], x["slot"]) is not None
    done_week = _week_before(conn, guest_id, today, write) + sum(1 for x in missions if x["done"])
    chest = conn.execute("SELECT xp, item FROM mission_chests WHERE guest_id = ? AND week = ?",
                         (guest_id, weeks.week_key(today))).fetchone()
    week = {"key": weeks.week_key(today), "done": min(done_week, CHEST_NEED), "count": done_week,
            "need": CHEST_NEED, "opened": bool(chest), "can_open": done_week >= CHEST_NEED and not chest,
            "xp": CHEST_XP, "item": chest[1] if chest else None,
            "resets_in": weeks.seconds_to_reset()}
    claimable = sum(1 for x in missions if x["done"] and not x["claimed"])
    return {"day": d, "missions": missions, "free_change": not any_changed, "resets_in": _seconds_to_midnight(),
            "week": week, "claimable": claimable, "unseen": unseen,
            "dot": (unseen and not mark_seen) or week["can_open"]}


def _blank() -> dict:
    return {"day": weeks.local_day().isoformat(), "missions": [], "free_change": False, "resets_in": 0,
            "week": {"key": weeks.week_key(), "done": 0, "count": 0, "need": CHEST_NEED, "opened": False,
                     "can_open": False, "xp": CHEST_XP, "item": None, "resets_in": weeks.seconds_to_reset()},
            "claimable": 0, "unseen": False, "dot": False}


def _ok(guest_id: str) -> bool:
    return bool(guest_id) and guest_id not in ("bot", "unknown")


def state(guest_id: str, mark_seen: bool = False) -> dict:
    """Today's missions and the week's chest. With *mark_seen* (the Goals
    page) the missions reached are written down and marked as seen; without it
    nothing is written (the tab dot, on every page)."""
    if not _ok(guest_id):
        return _blank()
    from models.db import get_connection
    conn = get_connection()
    try:
        out = _state(conn, guest_id, write=mark_seen, mark_seen=mark_seen)
        if mark_seen:
            conn.commit()
        return out
    except Exception:
        conn.rollback()
        logger.exception("[missions] state failed")
        return _blank()
    finally:
        conn.close()


# ── Actions ─────────────────────────────────────────────────────────────────

def claim(guest_id: str, slot: int) -> dict:
    """Take the XP of a completed mission of today. Once: {"ok", "already", "xp", ...}."""
    if not _ok(guest_id) or slot not in (0, 1, 2):
        return {"ok": False, "error": "bad_request"}
    from models.db import get_connection
    today = weeks.local_day()
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        _state(conn, guest_id, write=True, mark_seen=False)      # today's rows exist, done ones are marked
        row = conn.execute("SELECT mission, done_at, claimed_at FROM daily_missions WHERE guest_id = ? AND day = ? "
                           "AND slot = ?", (guest_id, today.isoformat(), slot)).fetchone()
        if row is None or not row[1]:
            conn.rollback()
            return {"ok": False, "error": "not_done"}
        if row[2]:
            conn.rollback()
            return {"ok": True, "already": True, "xp": 0}
        xp = POOL[row[0]][3]
        cur = conn.execute("UPDATE daily_missions SET claimed_at = ?, xp = ?, seen_at = COALESCE(seen_at, ?) "
                           "WHERE guest_id = ? AND day = ? AND slot = ? AND claimed_at IS NULL",
                           (weeks.iso(weeks.now()), xp, weeks.iso(weeks.now()), guest_id, today.isoformat(), slot))
        if cur.rowcount == 0:                       # another device was faster
            conn.rollback()
            return {"ok": True, "already": True, "xp": 0}
        conn.commit()
    except Exception:
        conn.rollback()
        logger.exception("[missions] claim failed")
        return {"ok": False, "error": "generic"}
    finally:
        conn.close()
    logger.info("[missions] %.8s %s +%d XP", guest_id, row[0], xp)
    return {"ok": True, "already": False, "xp": xp, "mission": row[0], "state": state(guest_id)}


def change(guest_id: str, slot: int) -> dict:
    """The free change of the day: another mission in place of one not reached yet."""
    if not _ok(guest_id) or slot not in (0, 1, 2):
        return {"ok": False, "error": "bad_request"}
    from models.db import get_connection
    today = weeks.local_day()
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur_state = _state(conn, guest_id, write=True, mark_seen=False)
        ids = [x["id"] for x in cur_state["missions"]]
        me = cur_state["missions"][slot]
        if not cur_state["free_change"]:
            conn.rollback()
            return {"ok": False, "error": "no_change_left"}
        if me["done"] or me["claimed"]:
            conn.rollback()
            return {"ok": False, "error": "mission_done"}
        new = replacement(guest_id, today, ids, slot)
        if new is None:
            conn.rollback()
            return {"ok": False, "error": "no_change_left"}
        cur = conn.execute("UPDATE daily_missions SET mission = ?, changed = 1 WHERE guest_id = ? AND day = ? AND slot = ? "
                           "AND claimed_at IS NULL AND done_at IS NULL "
                           "AND NOT EXISTS (SELECT 1 FROM daily_missions WHERE guest_id = ? AND day = ? AND changed = 1)",
                           (new, guest_id, today.isoformat(), slot, guest_id, today.isoformat()))
        if cur.rowcount == 0:
            conn.rollback()
            return {"ok": False, "error": "no_change_left"}
        conn.commit()
    except Exception:
        conn.rollback()
        logger.exception("[missions] change failed")
        return {"ok": False, "error": "generic"}
    finally:
        conn.close()
    return {"ok": True, "state": state(guest_id)}


def open_chest(guest_id: str) -> dict:
    """Open this week's chest (10 missions completed): XP and one cosmetic. Once a week."""
    if not _ok(guest_id):
        return {"ok": False, "error": "bad_request"}
    from models.db import get_connection
    today = weeks.local_day()
    wk = weeks.week_key(today)
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        st = _state(conn, guest_id, write=True, mark_seen=False)
        if st["week"]["opened"]:
            conn.rollback()
            return {"ok": True, "already": True, "xp": 0, "item": st["week"]["item"]}
        if not st["week"]["can_open"]:
            conn.rollback()
            return {"ok": False, "error": "chest_locked"}
        owned = {r[0] for r in conn.execute("SELECT goal FROM player_goals WHERE guest_id = ?", (guest_id,))}
        pick = [i for i in _order(guest_id, date.fromisoformat(wk), CHEST_ITEMS)]
        item = next((i for i in pick if i not in owned), pick[0])
        now = weeks.iso(weeks.now())
        cur = conn.execute("INSERT INTO mission_chests (guest_id, week, xp, item, opened_at) VALUES (?, ?, ?, ?, ?) "
                           "ON CONFLICT DO NOTHING", (guest_id, wk, CHEST_XP, item, now))
        if cur.rowcount == 0:
            conn.rollback()
            return {"ok": True, "already": True, "xp": 0, "item": item}
        new_item = conn.execute("INSERT INTO player_goals (guest_id, goal, achieved_at) VALUES (?, ?, ?) "
                                "ON CONFLICT DO NOTHING", (guest_id, item, now)).rowcount > 0
        conn.commit()
    except Exception:
        conn.rollback()
        logger.exception("[missions] chest failed")
        return {"ok": False, "error": "generic"}
    finally:
        conn.close()
    logger.info("[missions] %.8s chest %s +%d XP %s", guest_id, wk, CHEST_XP, item)
    return {"ok": True, "already": False, "xp": CHEST_XP, "item": item, "new_item": new_item,
            "state": state(guest_id)}


# ── Reading for others ──────────────────────────────────────────────────────

def bonus_xp(conn, guest_ids: list[str]) -> dict:
    """{guest_id: XP from claimed missions and opened chests} (for the level)."""
    ids = [g for g in guest_ids if g]
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    out: dict = {}
    for sql in (f"SELECT guest_id, SUM(xp) FROM daily_missions WHERE guest_id IN ({marks}) GROUP BY guest_id",
                f"SELECT guest_id, SUM(xp) FROM mission_chests WHERE guest_id IN ({marks}) GROUP BY guest_id"):
        for r in conn.execute(sql, ids):
            out[r[0]] = out.get(r[0], 0) + int(r[1] or 0)
    return out


def merge(conn, src: str, dst: str) -> None:
    """Join two progressions (services/accounts.merge): *dst* keeps its own row where both have one."""
    conn.execute("INSERT INTO daily_missions (guest_id, day, slot, mission, changed, done_at, seen_at, claimed_at, xp, closed) "
                 "SELECT ?, day, slot, mission, changed, done_at, seen_at, claimed_at, xp, closed "
                 "FROM daily_missions WHERE guest_id = ? ON CONFLICT DO NOTHING", (dst, src))
    conn.execute("DELETE FROM daily_missions WHERE guest_id = ?", (src,))
    conn.execute("INSERT INTO mission_chests (guest_id, week, xp, item, opened_at) "
                 "SELECT ?, week, xp, item, opened_at FROM mission_chests WHERE guest_id = ? ON CONFLICT DO NOTHING",
                 (dst, src))
    conn.execute("DELETE FROM mission_chests WHERE guest_id = ?", (src,))


def forget(conn, guest_id: str) -> None:
    conn.execute("DELETE FROM daily_missions WHERE guest_id = ?", (guest_id,))
    conn.execute("DELETE FROM mission_chests WHERE guest_id = ?", (guest_id,))


def per_day(days: int = 14) -> list[dict]:
    """For the admins: missions reached and claimed per Tunis day, newest first."""
    from models.db import get_connection
    lo = (weeks.local_day() - timedelta(days=days - 1)).isoformat()
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT day, COUNT(*), SUM(CASE WHEN done_at IS NOT NULL THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN claimed_at IS NOT NULL THEN 1 ELSE 0 END), COUNT(DISTINCT guest_id) "
            "FROM daily_missions WHERE day >= ? GROUP BY day ORDER BY day DESC", (lo,)).fetchall()
        chests = {r[0]: int(r[1]) for r in conn.execute(
            "SELECT week, COUNT(*) FROM mission_chests GROUP BY week")}
    finally:
        conn.close()
    return [{"day": r[0], "given": int(r[1]), "done": int(r[2] or 0), "claimed": int(r[3] or 0),
             "players": int(r[4]), "chests": chests.get(weeks.week_key(date.fromisoformat(r[0])), 0)} for r in rows]
