"""The weekly leaderboard: points from online games against real players.

Where the points come from: ``player_matches`` rows marked ``ranked``
(models/migrations.py 0030), written by services/stats.record_game for
- online 1v1 games from "Find a game" or an open lobby table (blob source
  matchmaking / lobby): never friends tables, never games against the computer;
- online 2v2 games (kind "online") where both opponents were people when the
  match began (team_online.counts_online).
Nothing is stored twice: the totals are worked out from those rows on read.

Points per game (finished games): win 3, draw 2, loss 1. A forfeit: the
player who left 0, the player who stayed 3.

Anti-farming:
- at most CAP counted games per week against the same opponent (2v2: the same
  two opponents); later games still play and count in the profile, not here;
- in the ranking only with a saved account (account_required "leaderboard")
  and at least MIN_GAMES counted games; test, banned, deleted and merged
  accounts never; an admin can exclude a player from the current week;
- suspicious pairs (``suspicious_pairs``) are listed for the admins: two
  accounts that play each other again and again with one side nearly always
  losing. Worked out from the games only: no IP address is stored or used.

The week: Monday 00:00 to Monday 00:00, Africa/Tunis (services/weeks.py).
At the first read after the reset the past week is closed once
(``close_week``): its top 10 is kept in ``weekly_awards`` (the badges
"Champion of the week" for rank 1 and "Top 10", and last week's podium).
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict

from services import weeks

logger = logging.getLogger(__name__)

CAP = 3                # counted games per week against the same opponent(s)
MIN_GAMES = 5          # counted games to appear in the ranking
TOP = 50               # rows on the page
AWARD_TOP = 10         # the "Top 10" badge
POINTS = {"W": 3, "D": 2, "L": 1}

# Suspicious pairs: at least this many games between the same two players in
# a week, one side winning at least this share of them.
PAIR_GAMES = 6
PAIR_SHARE = 0.85

CHAMPION = "week_champion"
TOP10 = "week_top10"


def points_for(result: str, abandoned: bool, forfeit_win: bool) -> int:
    if forfeit_win:
        return 3
    if abandoned:
        return 0
    return POINTS.get(result, 0)


def opp_key(opp_ids) -> str:
    """One key per opponent set (order does not matter)."""
    if isinstance(opp_ids, str):
        try:
            opp_ids = json.loads(opp_ids or "[]")
        except ValueError:
            opp_ids = []
    return ",".join(sorted(str(o) for o in (opp_ids or []) if o))


# ── Reading ─────────────────────────────────────────────────────────────────

def _rows(conn, week: str):
    start, end = weeks.week_bounds(week)
    return conn.execute(
        "SELECT guest_id, result, abandoned, forfeit_win, opp_ids FROM player_matches "
        "WHERE ranked = 1 AND uncounted = 0 AND ended_at >= ? AND ended_at < ? ORDER BY ended_at, id",
        (weeks.iso(start), weeks.iso(end))).fetchall()


def tally(rows) -> dict:
    """{guest_id: {"points", "games", "wins", "capped"}} with the CAP rule
    (the first CAP games against each opponent set count, in time order)."""
    out: dict = {}
    seen: dict = defaultdict(int)
    for r in rows:
        gid = r["guest_id"]
        t = out.setdefault(gid, {"points": 0, "games": 0, "wins": 0, "capped": 0})
        key = (gid, opp_key(r["opp_ids"]))
        seen[key] += 1
        if seen[key] > CAP:
            t["capped"] += 1
            continue
        t["games"] += 1
        t["points"] += points_for(r["result"], bool(r["abandoned"]), bool(r["forfeit_win"]))
        t["wins"] += 1 if (r["result"] == "W") else 0
    return out


def _eligible(conn, ids: list[str], week: str) -> set:
    """The players who may appear: saved, not test/banned/deleted/merged, not excluded."""
    if not ids:
        return set()
    now = weeks.iso(weeks.now())
    ok = set()
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        marks = ",".join("?" * len(chunk))
        ok |= {r[0] for r in conn.execute(
            f"SELECT g.guest_id FROM guests g WHERE g.guest_id IN ({marks}) "
            "AND COALESCE(g.is_test, 0) = 0 AND g.deleted_at IS NULL AND g.merged_into IS NULL "
            "AND (EXISTS (SELECT 1 FROM account_links a WHERE a.guest_id = g.guest_id) "
            "     OR EXISTS (SELECT 1 FROM recovery_codes c WHERE c.guest_id = g.guest_id)) "
            "AND NOT EXISTS (SELECT 1 FROM sanctions s WHERE s.guest_id = g.guest_id AND s.kind = 'ban' "
            "     AND s.lifted_at IS NULL AND s.starts_at <= ? AND (s.ends_at IS NULL OR s.ends_at > ?)) "
            "AND NOT EXISTS (SELECT 1 FROM leaderboard_exclusions x WHERE x.guest_id = g.guest_id AND x.week = ?)",
            (*chunk, now, now, week))}
    return ok


def _order(t: dict) -> tuple:
    gid, v = t
    return (-v["points"], -v["wins"], v["games"], gid)


def standings(week: str | None = None, conn=None) -> dict:
    """{"week", "ranked": [{guest_id, rank, points, games, wins}], "all": tally}.
    *ranked* holds only the qualified players, best first."""
    week = week or weeks.week_key()
    own = conn is None
    if own:
        from models.db import get_connection
        conn = get_connection()
    try:
        t = tally(_rows(conn, week))
        ok = _eligible(conn, list(t), week)
        from services.cities import of
        city = of(conn, [g for g in t if g in ok])
    finally:
        if own:
            conn.close()
    ranked = [{"guest_id": g, **v} for g, v in sorted(t.items(), key=_order)
              if g in ok and v["games"] >= MIN_GAMES]
    for i, r in enumerate(ranked):
        r["rank"] = i + 1
    return {"week": week, "ranked": ranked, "all": t, "eligible": ok, "city": city}


def me(board: dict, guest_id: str) -> dict:
    """The player's own line: rank (None when not ranked), points, games, and
    how many games are still needed."""
    for r in board["ranked"]:
        if r["guest_id"] == guest_id:
            return {**r, "need": 0}
    t = board["all"].get(guest_id) or {"points": 0, "games": 0, "wins": 0, "capped": 0}
    return {"guest_id": guest_id, "rank": None, **t, "need": max(0, MIN_GAMES - t["games"])}


# ── The weekly reset: awards ────────────────────────────────────────────────

def close_week(week: str | None = None) -> bool:
    """Keep the final top AWARD_TOP of *week* (default: last week) in
    weekly_awards, once. Only a week that is over. True when closed now."""
    week = week or weeks.previous_week()
    if week >= weeks.week_key():
        return False
    from models.db import get_connection
    conn = get_connection()
    try:
        if conn.execute("SELECT 1 FROM leaderboard_weeks WHERE week = ?", (week,)).fetchone():
            return False
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("INSERT INTO leaderboard_weeks (week, closed_at) VALUES (?, ?) ON CONFLICT DO NOTHING",
                        (week, weeks.iso(weeks.now()))).rowcount == 0:
            conn.rollback()                              # another worker closed it
            return False
        board = standings(week, conn=conn)
        for r in board["ranked"][:AWARD_TOP]:
            conn.execute("INSERT INTO weekly_awards (week, guest_id, rank, points, games) VALUES (?, ?, ?, ?, ?) "
                         "ON CONFLICT DO NOTHING", (week, r["guest_id"], r["rank"], r["points"], r["games"]))
        conn.commit()
        logger.info("[leaderboard] week %s closed: %d awarded", week, min(AWARD_TOP, len(board["ranked"])))
        return True
    except Exception:
        conn.rollback()
        logger.exception("[leaderboard] close_week failed")
        return False
    finally:
        conn.close()


def podium(week: str | None = None) -> list[dict]:
    """The top 3 of a closed week (default: last week), from weekly_awards."""
    week = week or weeks.previous_week()
    from models.db import get_connection
    conn = get_connection()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT guest_id, rank, points, games FROM weekly_awards WHERE week = ? AND rank <= 3 ORDER BY rank",
            (week,))]
    finally:
        conn.close()


def awards(conn, guest_id: str) -> dict:
    """{"champion": times ranked 1st, "top10": times in the top 10}."""
    row = conn.execute("SELECT SUM(CASE WHEN rank = 1 THEN 1 ELSE 0 END), COUNT(*) FROM weekly_awards "
                       "WHERE guest_id = ?", (guest_id,)).fetchone()
    return {"champion": int(row[0] or 0), "top10": int(row[1] or 0)} if row else {"champion": 0, "top10": 0}


# ── Admin ───────────────────────────────────────────────────────────────────

def exclude(guest_id: str, *, admin: str, reason: str, week: str | None = None) -> bool:
    week = week or weeks.week_key()
    from models.db import get_connection
    conn = get_connection()
    try:
        n = conn.execute("INSERT INTO leaderboard_exclusions (week, guest_id, admin, reason, created_at) "
                         "VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                         (week, guest_id, admin, reason[:500], weeks.iso(weeks.now()))).rowcount
        conn.commit()
        return n > 0
    finally:
        conn.close()


def excluded(week: str | None = None) -> list[dict]:
    week = week or weeks.week_key()
    from models.db import get_connection
    conn = get_connection()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT x.guest_id, x.admin, x.reason, x.created_at, g.display_name FROM leaderboard_exclusions x "
            "LEFT JOIN guests g ON g.guest_id = x.guest_id WHERE x.week = ? ORDER BY x.created_at", (week,))]
    finally:
        conn.close()


def suspicious_pairs(week: str | None = None) -> list[dict]:
    """Pairs of players (1v1, ranked games) who met at least PAIR_GAMES times
    this week, one of them winning at least PAIR_SHARE of those games."""
    week = week or weeks.week_key()
    from models.db import get_connection
    conn = get_connection()
    try:
        start, end = weeks.week_bounds(week)
        rows = conn.execute(
            "SELECT guest_id, opp_ids, result, abandoned FROM player_matches WHERE ranked = 1 AND mode = '1v1' "
            "AND ended_at >= ? AND ended_at < ?", (weeks.iso(start), weeks.iso(end))).fetchall()
        pairs: dict = {}
        for r in rows:
            opp = opp_key(r["opp_ids"])
            if not opp or "," in opp:
                continue
            a, b = sorted((r["guest_id"], opp))
            p = pairs.setdefault((a, b), {"a": a, "b": b, "games": 0, "a_wins": 0, "b_wins": 0, "_rows": 0})
            if r["guest_id"] != a:               # one row per game: count the games from a's side
                continue
            p["games"] += 1
            if r["result"] == "W":
                p["a_wins"] += 1
            elif r["result"] == "L":
                p["b_wins"] += 1
        out = []
        for p in pairs.values():
            if p["games"] >= PAIR_GAMES:
                top = max(p["a_wins"], p["b_wins"])
                if top / p["games"] >= PAIR_SHARE:
                    p["share"] = round(100 * top / p["games"])
                    p["winner"] = p["a"] if p["a_wins"] >= p["b_wins"] else p["b"]
                    p.pop("_rows", None)
                    out.append(p)
        names = {}
        ids = sorted({p["a"] for p in out} | {p["b"] for p in out})
        if ids:
            marks = ",".join("?" * len(ids))
            names = {r[0]: r[1] for r in conn.execute(
                f"SELECT guest_id, display_name FROM guests WHERE guest_id IN ({marks})", ids)}
        for p in out:
            p["a_name"], p["b_name"] = names.get(p["a"], "?"), names.get(p["b"], "?")
        return sorted(out, key=lambda p: (-p["games"], p["a"]))
    finally:
        conn.close()
