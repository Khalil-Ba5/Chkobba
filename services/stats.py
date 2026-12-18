"""Player statistics: recorded on the server when a game ends, read by the UI.

Tables (models/migrations.py, 0001): ``player_matches`` (one row per player
per finished or abandoned game) and ``player_stats`` (running totals per
player, split into 'online' and 'bot').

Rules:
- Only the server records, and only when a game ends: a completed match, or
  a game a player left (abandoned = a loss for that player).
- Except a bot game left before its first round ended (both scores still 0):
  it counts for nothing (not in the totals, win rate, streaks, levels or first
  goals) and the history does not list it (the row is kept, uncounted = 1:
  see HIDDEN_FROM_HISTORY).
- Recording is idempotent per (player, match_key), so a retry or a second
  end event can never count a game twice.
- The pure helpers (apply_result, win_rate, streaks, level) carry the
  arithmetic and are unit-tested without a database.
"""
from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

CATEGORIES = ("online", "bot")
MODE_LABELS = {
    "1v1": "Online 1v1",
    "solo": "Vs bots",
    "2v2": "Online 2v2",
}


# ── Pure helpers ────────────────────────────────────────────────────────────

def label_key(mode: str, category: str) -> str:
    if category == "bot":
        return "mode.label.bot2v2" if mode == "2v2" else "mode.label.solo"
    return f"mode.label.{mode}" if mode in ("1v1", "2v2") else "mode.label.solo"


GOALS = ("win", "chkobba", "haya")
# Each first goal gives this much XP once, when it is reached (a goal is one
# row in player_goals, inserted once: the bonus can never be counted twice).
GOAL_XP = 50
# All three first goals: the "Café regular" badge on the profile.
BADGES = {"cafe_regular": GOALS}
# The reward for saving progress (services/accounts.py grant_founder): one
# player_goals row 'founder', once per account (its primary key; a merge keeps
# one), worth REWARD_XP and the "Founder" avatar frame.
FOUNDER = "founder"
REWARD_XP = 100
# The home page shows the first goals instead of the stats until this many
# games were played to the end.
GOALS_UNTIL_GAMES = 3


def round_feats(state, team: bool = False) -> list[dict]:
    """What each seat did in the round that just ended (*state* is the engine's
    GameState): Chkobbas made, the 7 of dinari taken (0/1), the bermila won by
    their side (0/1; 2v2: both partners). Read only, nothing in the rules changes."""
    from engine.game_state import Card, Rank, Suit, tunisian_barmila_points
    seven = Card(Suit.DENARI, Rank.SEVEN)
    if team:
        sides = [[], []]
        for p in state.players:
            sides[p.player_id % 2].extend(p.captured_cards)
    else:
        sides = [state.players[0].captured_cards, state.players[1].captured_cards]
    berm = tunisian_barmila_points(sides[0], sides[1])
    # The Karta (most cards) and the Dinari (most diamonds): a tie gives nobody the point.
    cards = [len(s) for s in sides]
    dinari = [sum(1 for c in s if c.suit == Suit.DENARI) for s in sides]
    out = []
    for i, p in enumerate(state.players):
        side = (p.player_id % 2) if team else i
        out.append({"chk": int(p.chkobbas), "haya": int(seven in p.captured_cards),
                    "berm": int(berm[side] > 0),
                    "karta": int(cards[side] > cards[1 - side]),
                    "dinari": int(dinari[side] > dinari[1 - side])})
    return out


def add_feats(total: list | None, rnd: list[dict]) -> list[dict]:
    """Running per-seat totals for the match."""
    total = [dict(t) for t in (total or [])]
    while len(total) < len(rnd):
        total.append({"chk": 0, "haya": 0, "berm": 0, "karta": 0, "dinari": 0})
    for t, r in zip(total, rnd):
        for k in ("chk", "haya", "berm", "karta", "dinari"):
            t[k] = int(t.get(k, 0)) + int(r.get(k, 0))
    return total


def is_uncounted(category: str, abandoned: bool, my_score, opp_score) -> bool:
    """A bot game left before the end of its first round (see the module doc).
    Online forfeits always count."""
    return category == "bot" and bool(abandoned) and not (my_score or 0) and not (opp_score or 0)


def win_rate(wins: int, games: int) -> int:
    """Whole percent of games won (halves round up); 0 when nothing has been played."""
    return int(100 * wins / games + 0.5) if games else 0


def streaks(results_oldest_first: list[str]) -> tuple[int, int]:
    """(current, best) winning streak from 'W'/'L'/'D' results, oldest first.

    A loss or a draw ends a streak. The current streak is the run of wins that
    ends with the latest game (0 if the latest game was not a win).
    """
    t = None
    for r in results_oldest_first:
        t = apply_result(t, r)
    return (t["current_streak"], t["best_streak"]) if t else (0, 0)


def apply_result(totals: dict | None, result: str) -> dict:
    """Totals after one more game with *result* ('W', 'L' or 'D')."""
    if result not in ("W", "L", "D"):
        raise ValueError(f"bad result {result!r}")
    t = dict(totals or {"games": 0, "wins": 0, "losses": 0, "draws": 0,
                        "current_streak": 0, "best_streak": 0})
    t["games"] += 1
    if result == "W":
        t["wins"] += 1
        t["current_streak"] += 1
        t["best_streak"] = max(t["best_streak"], t["current_streak"])
    else:
        t["losses" if result == "L" else "draws"] += 1
        t["current_streak"] = 0
    return t


def level(games: int, wins: int, goals_done: int = 0, founder: bool = False, bonus_xp: int = 0) -> dict:
    """Experience: 10 per game played, 20 more per win, GOAL_XP per first goal
    reached, REWARD_XP for saving progress (*founder*), plus *bonus_xp* (the
    daily rewards, services/daily.py). Level n needs 25·(n-1)² XP."""
    xp = 10 * games + 20 * wins + GOAL_XP * goals_done + (REWARD_XP if founder else 0) + int(bonus_xp or 0)
    lvl = int(math.sqrt(xp / 25)) + 1
    floor_xp, next_xp = 25 * (lvl - 1) ** 2, 25 * lvl ** 2
    return {"level": lvl, "xp": xp, "next_xp": next_xp,
            "progress": round(100 * (xp - floor_xp) / (next_xp - floor_xp))}


def day_label(ended_at: str | None, today) -> str:
    """'today', 'yesterday' or '' for an ISO time (UTC) seen on *today* (a date).
    The page refines it in the player's own time zone (js/profile.js)."""
    try:
        d = datetime.fromisoformat(str(ended_at)).astimezone(timezone.utc).date()
    except (TypeError, ValueError):
        return ""
    gap = (today - d).days
    return {0: "today", 1: "yesterday"}.get(gap, "")


# ── Writing ─────────────────────────────────────────────────────────────────

def record_game(guest_id: str, *, match_key: str, mode: str, category: str,
                opponents: list[str], my_score: int | None, opp_score: int | None,
                result: str, duration_s: int | None = None, abandoned: bool = False,
                forfeit_win: bool = False, partner_left: bool = False,
                feats: dict | None = None, uncounted: bool | None = None,
                opponent_bots: list[bool] | None = None, ranked: bool = False,
                opp_ids: list[str] | None = None, bot_level: str | None = None,
                friends: bool = False) -> bool:
    """Store one finished game for one player and update their totals.

    Both writes happen in one transaction. Returns False (and changes nothing)
    when this player's game was already recorded, or for bots/unknown players.
    *partner_left*: 2v2, this player's partner left and a bot finished for them.
    *feats*: {"chk", "haya", "berm"} this player made in the match (see
    round_feats); they also tick the first goals.
    *uncounted*: True forces "Abandoned" (history only), e.g. a stale game
    ended by the server (services/stale_games.py); None applies is_uncounted.
    *opponent_bots*: which of *opponents* were bots, in the same order.
    *ranked*: the game scores on the weekly leaderboard (services/leaderboard.py);
    *opp_ids*: the opponents' guest ids (the "same opponent" rule).
    *bot_level*: easy / medium / hard for a game against the computer; *friends*:
    a friends table. Both are read by the daily missions (services/missions.py).
    """
    if not guest_id or guest_id in ("bot", "unknown") or category not in CATEGORIES:
        return False
    from models.db import get_connection
    now = datetime.now(timezone.utc).isoformat()
    f = feats or {}
    if uncounted is None:
        uncounted = is_uncounted(category, abandoned, my_score, opp_score)
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            "INSERT INTO player_matches (guest_id, match_key, mode, category, opponents, "
            "my_score, opp_score, result, abandoned, forfeit_win, duration_s, ended_at, partner_left, "
            "chkobbas, haya, bermilas, uncounted, opp_bots, ranked, opp_ids, bot_level, friends, kartas, dinaris) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
            (guest_id, match_key, mode, category, json.dumps(opponents), my_score, opp_score,
             result, int(abandoned), int(forfeit_win),
             None if duration_s is None else max(0, int(duration_s)), now, int(partner_left),
             int(f.get("chk", 0)), int(f.get("haya", 0)), int(f.get("berm", 0)), int(uncounted),
             None if opponent_bots is None else json.dumps([int(bool(b)) for b in opponent_bots]),
             int(bool(ranked) and category == "online"), None if opp_ids is None else json.dumps(list(opp_ids)),
             bot_level if bot_level in ("easy", "medium", "hard") else None, int(bool(friends)),
             int(f.get("karta", 0)), int(f.get("dinari", 0))))
        if cur.rowcount == 0:
            conn.rollback()
            return False
        if uncounted:                                   # history only
            conn.commit()
            logger.info("[stats] %s %s %s abandoned early key=%s", guest_id[:8], category, mode, match_key[:24])
            return True
        row = conn.execute(
            "SELECT games, wins, losses, draws, current_streak, best_streak FROM player_stats "
            "WHERE guest_id = ? AND category = ?", (guest_id, category)).fetchone()
        t = apply_result(dict(row) if row else None, result)
        conn.execute(
            "INSERT INTO player_stats (guest_id, category, games, wins, losses, draws, "
            "current_streak, best_streak, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (guest_id, category) DO UPDATE SET games = excluded.games, wins = excluded.wins, "
            "losses = excluded.losses, draws = excluded.draws, current_streak = excluded.current_streak, "
            "best_streak = excluded.best_streak, updated_at = excluded.updated_at",
            (guest_id, category, t["games"], t["wins"], t["losses"], t["draws"],
             t["current_streak"], t["best_streak"], now))
        reached = [g for g, ok in (("win", result == "W"), ("chkobba", f.get("chk", 0) > 0),
                                   ("haya", f.get("haya", 0) > 0)) if ok]
        for g in reached:
            conn.execute("INSERT INTO player_goals (guest_id, goal, achieved_at) VALUES (?, ?, ?) "
                         "ON CONFLICT DO NOTHING", (guest_id, g, now))
        conn.commit()
        logger.info("[stats] %s %s %s %s key=%s", guest_id[:8], category, mode, result, match_key[:24])
        return True
    except Exception:
        conn.rollback()
        logger.exception("[stats] record_game failed  key=%s", match_key)
        return False
    finally:
        conn.close()


# ── Reading ─────────────────────────────────────────────────────────────────

def _empty() -> dict:
    return {"games": 0, "wins": 0, "losses": 0, "draws": 0, "win_rate": 0,
            "current_streak": 0, "best_streak": 0}


def _known_bot_names() -> set:
    try:
        from ui.app import BOT_NAMES, TEAM_SEAT_NAMES
        return set(BOT_NAMES) | {n for n in TEAM_SEAT_NAMES.values() if n}
    except Exception:
        return set()


def _opp_bots(r, names: list[str]) -> list[bool]:
    """Which opponents were bots. Rows recorded before 0018 have no flags:
    against bots (1v1) all are bots, online games only count people as
    opponents, and a 2v2 against bots goes by the bots' names."""
    raw = r["opp_bots"] if "opp_bots" in r.keys() else None
    if raw:
        flags = [bool(x) for x in json.loads(raw)]
        if len(flags) == len(names):
            return flags
    if r["category"] == "online":
        return [False] * len(names)
    if r["mode"] != "2v2":
        return [True] * len(names)
    known = _known_bot_names()
    return [n in known for n in names]


def _row_view(r) -> dict:
    names = json.loads(r["opponents"] or "[]")
    uncounted = bool(r["uncounted"]) if "uncounted" in r.keys() else False
    return {
        "result": r["result"],
        "mode": r["mode"],
        "mode_label": MODE_LABELS.get(r["mode"], r["mode"]),
        # Locale key for the mode shown in history (locales: mode.label.*):
        # every game against bots says "Vs bots", whatever its size.
        "label_key": label_key(r["mode"], r["category"]),
        "category": r["category"],
        "opponents": ", ".join(names) or "?",
        # Each opponent and whether it was a bot (shown with a 🤖).
        "opps": [{"name": n, "bot": b} for n, b in zip(names, _opp_bots(r, names))] or [{"name": "?", "bot": False}],
        # Ended by someone leaving: "Won by forfeit" / "Lost by forfeit"
        # instead of the score at that moment.
        "forfeit_result": ("W" if r["forfeit_win"] else "L" if r["abandoned"] and not uncounted else ""),
        "my_score": r["my_score"],
        "opp_score": r["opp_score"],
        "abandoned": bool(r["abandoned"]),
        "uncounted": uncounted,
        "forfeit": bool(r["forfeit_win"]),
        "partner_left": bool(r["partner_left"]) if "partner_left" in r.keys() else False,
        "duration_s": r["duration_s"],
        "duration": _fmt_duration(r["duration_s"]),
        "date": (r["ended_at"] or "")[:10],
        # 'today' / 'yesterday' / '' in UTC; js/dates.js redoes it in the player's time zone.
        "day": day_label(r["ended_at"], datetime.now(timezone.utc).date()),
        "ended_at": r["ended_at"],
    }


def _fmt_duration(s: int | None) -> str:
    if s is None:
        return "–"
    m, sec = divmod(int(s), 60)
    # Digits only, so every language shows it as is.
    return f"{m}:{sec:02d}" if m < 60 else f"{m // 60}:{m % 60:02d}:{sec:02d}"


# A computer game that ended before anyone scored (left at once, or closed by the
# server): nothing was played, so the history does not show it. The row stays.
HIDDEN_FROM_HISTORY = ("NOT (COALESCE(uncounted, 0) = 1 AND category = 'bot' "
                       "AND COALESCE(my_score, 0) = 0 AND COALESCE(opp_score, 0) = 0)")


def history(guest_id: str, limit: int = 50, category: str | None = None,
            include_hidden: bool = False) -> list[dict]:
    """Newest first. Games that ended before the first score are left out
    (include_hidden=True lists them too: tests, support)."""
    if not guest_id:
        return []
    from models.db import get_connection
    conn = get_connection()
    try:
        q = "SELECT * FROM player_matches WHERE guest_id = ?" + ("" if include_hidden else " AND " + HIDDEN_FROM_HISTORY)
        args: list = [guest_id]
        if category in CATEGORIES:
            q += " AND category = ?"
            args.append(category)
        q += " ORDER BY ended_at DESC, id DESC LIMIT ?"
        args.append(limit)
        return [_row_view(r) for r in conn.execute(q, args).fetchall()]
    finally:
        conn.close()


def finished_games(guest_id: str) -> int:
    """Games this player played to the end (any mode; leaving one does not count)."""
    if not guest_id:
        return 0
    try:
        from models.db import get_connection
        conn = get_connection()
        try:
            return int(conn.execute(
                "SELECT COUNT(*) FROM player_matches WHERE guest_id = ? AND abandoned = 0",
                (guest_id,)).fetchone()[0])
        finally:
            conn.close()
    except Exception:
        logger.exception("[stats] finished_games failed")
        return 0


def summary(guest_id: str, recent: int = 5) -> dict:
    """Totals per category and overall, level, and the most recent games."""
    out = {c: _empty() for c in CATEGORIES}
    out.update(_empty())
    out.update(recent=[], **level(0, 0))
    out["streak"] = 0
    out["goals_done"] = []
    out["badges"] = []
    out["founder"] = False
    if not guest_id:
        return out
    try:
        from models.db import get_connection
        conn = get_connection()
        try:
            rows = conn.execute("SELECT * FROM player_stats WHERE guest_id = ?", (guest_id,)).fetchall()
            results = [r[0] for r in conn.execute(
                "SELECT result FROM player_matches WHERE guest_id = ? AND uncounted = 0 "
                "ORDER BY ended_at, id", (guest_id,))]
            done = {r[0] for r in conn.execute("SELECT goal FROM player_goals WHERE guest_id = ?", (guest_id,))}
            from services.daily import bonus_xp
            bonus = bonus_xp(conn, [guest_id]).get(guest_id, 0)
            from services.leaderboard import awards
            won = awards(conn, guest_id)
        finally:
            conn.close()
        for r in rows:
            d = {k: r[k] for k in ("games", "wins", "losses", "draws", "current_streak", "best_streak")}
            d["win_rate"] = win_rate(d["wins"], d["games"])
            out[r["category"]] = d
        for k in ("games", "wins", "losses", "draws"):
            out[k] = sum(out[c][k] for c in CATEGORIES)
        out["win_rate"] = win_rate(out["wins"], out["games"])
        # Overall streaks run across both categories, in time order.
        out["current_streak"], out["best_streak"] = streaks(results)
        out["streak"] = out["current_streak"]
        out["recent"] = history(guest_id, limit=recent)
        out["goals_done"] = [g for g in GOALS if g in done]
        out["badges"] = [b for b, need in BADGES.items() if all(g in done for g in need)]
        out["founder"] = FOUNDER in done
        if out["founder"]:
            out["badges"].append(FOUNDER)
        from services.daily import FRAME
        if FRAME in done:
            out["badges"].append(FRAME)
        from services.missions import CHEST_ITEMS                  # the weekly chest's cosmetics
        out["badges"].extend(i for i in CHEST_ITEMS if i in done)
        # The weekly leaderboard's badges (services/leaderboard.py), with how many times.
        out["awards"] = won
        if won["champion"]:
            out["badges"].append("week_champion")
        if won["top10"]:
            out["badges"].append("week_top10")
        out["daily_xp"] = bonus
        out.update(level(out["games"], out["wins"], len(out["goals_done"]), out["founder"], bonus))
    except Exception:
        logger.exception("[stats] summary failed")
    return out


def feats_summary(guest_id: str) -> dict:
    """Chkobba stats over the games that count: total Chkobbas, 7aya captured,
    bermilas won, most Chkobbas in one game, and the date the player joined.
    (Games recorded before these columns existed add nothing.)"""
    out = {"chkobbas": 0, "haya": 0, "bermilas": 0, "most_chkobbas": 0, "member_since": ""}
    if not guest_id:
        return out
    try:
        from models.db import get_connection
        conn = get_connection()
        try:
            r = conn.execute(
                "SELECT COALESCE(SUM(chkobbas), 0), COALESCE(SUM(haya), 0), COALESCE(SUM(bermilas), 0), "
                "COALESCE(MAX(chkobbas), 0) FROM player_matches WHERE guest_id = ? AND uncounted = 0",
                (guest_id,)).fetchone()
            g = conn.execute("SELECT created_at FROM guests WHERE guest_id = ?", (guest_id,)).fetchone()
        finally:
            conn.close()
        out.update(chkobbas=int(r[0]), haya=int(r[1]), bermilas=int(r[2]), most_chkobbas=int(r[3]))
        out["member_since"] = (g[0] or "")[:10] if g else ""
    except Exception:
        logger.exception("[stats] feats_summary failed")
    return out


def period_stats(guest_id: str, st: dict | None = None, feats: dict | None = None) -> dict:
    """The profile's big tiles for "This week" and "All time":
    {"week": {...}, "all": {...}} with games, wins, win_rate, best_streak,
    current_streak, chkobbas, haya. Nothing new is stored: "all" comes from summary() and
    feats_summary(); "week" from the same player_matches rows (games that
    count) since Monday 00:00 Tunis time, the leaderboard's week
    (services/weeks.py), so it resets with the leaderboard."""
    keys = ("games", "wins", "win_rate", "best_streak", "current_streak", "chkobbas", "haya")
    st = st if st is not None else summary(guest_id)
    feats = feats if feats is not None else feats_summary(guest_id)
    out = {"all": {"games": st.get("games", 0), "wins": st.get("wins", 0), "win_rate": st.get("win_rate", 0),
                   "best_streak": st.get("best_streak", 0), "current_streak": st.get("current_streak", 0),
                   "chkobbas": feats.get("chkobbas", 0),
                   "haya": feats.get("haya", 0)},
           "week": {k: 0 for k in keys}}
    if not guest_id:
        return out
    from services import weeks
    start, end = weeks.week_bounds()
    try:
        from models.db import get_connection
        conn = get_connection()
        try:
            rows = conn.execute(
                "SELECT result, chkobbas, haya FROM player_matches WHERE guest_id = ? AND uncounted = 0 "
                "AND ended_at >= ? AND ended_at < ? ORDER BY ended_at, id",
                (guest_id, weeks.iso(start), weeks.iso(end))).fetchall()
        finally:
            conn.close()
    except Exception:
        logger.exception("[stats] period_stats failed")
        return out
    results = [r[0] for r in rows]
    w = out["week"]
    w["games"] = len(rows)
    w["wins"] = results.count("W")
    w["win_rate"] = win_rate(w["wins"], w["games"])
    w["current_streak"], w["best_streak"] = streaks(results)
    w["chkobbas"] = sum(int(r[1] or 0) for r in rows)
    w["haya"] = sum(int(r[2] or 0) for r in rows)
    return out


# ── First goals and per-player settings ─────────────────────────────────────

def goals(guest_id: str) -> dict:
    """{'win': bool, 'chkobba': bool, 'haya': bool} for this player."""
    out = {g: False for g in GOALS}
    if not guest_id:
        return out
    try:
        from models.db import get_connection
        conn = get_connection()
        try:
            for r in conn.execute("SELECT goal FROM player_goals WHERE guest_id = ?", (guest_id,)):
                if r[0] in out:
                    out[r[0]] = True
        finally:
            conn.close()
    except Exception:
        logger.exception("[stats] goals failed")
    return out


# Allowed values per setting; the first one is the default ("" = never set:
# the page then keeps the browser's own copy, e.g. on a first visit).
PREFS = {
    "score_help": ("auto", "on", "off"),
    # Sound: two switches, each with its own volume (percent). "sound" and
    # "volume" are the old single setting: still read, as the start value of
    # the new ones until they are saved (sound_pref), no longer written.
    "music": ("", "on", "off"),
    "effects": ("", "on", "off"),
    "music_volume": ("",) + tuple(str(v) for v in range(101)),
    "effects_volume": ("",) + tuple(str(v) for v in range(101)),
    "sound": ("", "on", "off"),
    "volume": ("",) + tuple(str(v) for v in range(101)),
    "turn_vibrate": ("on", "off"),        # a short vibration when my turn starts
    "turn_ticks": ("on", "off"),          # a tick in my last 3 seconds
    # The last target chosen for a friends table and for a game against bots
    # (home page sheets). Random online games have one fixed target instead
    # (ONLINE_TARGET_POINTS, ui/app.py online_target).
    "friends_target": ("11", "21", "31"),
    "bots_target": ("11", "21", "31"),
}


def get_prefs(guest_id: str) -> dict:
    """Every setting of this player in one query (defaults for the rest)."""
    out = {k: v[0] for k, v in PREFS.items()}
    if not guest_id:
        return out
    try:
        from models.db import get_connection
        conn = get_connection()
        try:
            for k, v in conn.execute("SELECT key, value FROM player_prefs WHERE guest_id = ?", (guest_id,)):
                if k in PREFS and v in PREFS[k]:
                    out[k] = v
        finally:
            conn.close()
    except Exception:
        logger.exception("[stats] get_prefs failed")
    return out


def sound_pref(guest_id: str) -> dict:
    """The sound settings saved on the server (js/audio.js):
    {"music": bool|None, "effects": bool|None, "music_volume": 0..1|None,
     "effects_volume": 0..1|None} (None: never saved), plus the turn cues
    {"vibrate": bool, "ticks": bool} (js/turn-ui.js).

    The old single setting becomes both new ones until they are saved: sound
    off -> Music and Effects both off, on -> both on; its volume -> both volumes."""
    p = get_prefs(guest_id)
    old_on = None if not p["sound"] else p["sound"] == "on"
    old_vol = None if not p["volume"] else int(p["volume"]) / 100

    def on(key):
        return old_on if not p[key] else p[key] == "on"

    def vol(key):
        return old_vol if not p[key] else int(p[key]) / 100
    return {"music": on("music"), "effects": on("effects"),
            "music_volume": vol("music_volume"), "effects_volume": vol("effects_volume"),
            "vibrate": p["turn_vibrate"] == "on", "ticks": p["turn_ticks"] == "on"}


def get_pref(guest_id: str, key: str) -> str:
    """A setting's value, or its default (the first allowed value)."""
    default = PREFS[key][0]
    if not guest_id:
        return default
    try:
        from models.db import get_connection
        conn = get_connection()
        try:
            r = conn.execute("SELECT value FROM player_prefs WHERE guest_id = ? AND key = ?",
                             (guest_id, key)).fetchone()
        finally:
            conn.close()
        return r[0] if r and r[0] in PREFS[key] else default
    except Exception:
        logger.exception("[stats] get_pref failed")
        return default


def set_pref(guest_id: str, key: str, value: str) -> bool:
    if not guest_id or key not in PREFS or not value or value not in PREFS[key]:
        return False
    from models.db import get_connection
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection()
    try:
        conn.execute("INSERT INTO player_prefs (guest_id, key, value, updated_at) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT (guest_id, key) DO UPDATE SET value = excluded.value, "
                     "updated_at = excluded.updated_at", (guest_id, key, value, now))
        conn.commit()
        return True
    finally:
        conn.close()


def levels_for(guest_ids: list[str]) -> dict:
    """{guest_id: level} for several players at once (lobby rows)."""
    return {g: v["level"] for g, v in badges_for(guest_ids).items()}


def badges_for(guest_ids: list[str]) -> dict:
    """{guest_id: {"level", "founder"}} for several players at once: what
    every avatar shows (the level badge, the Founder frame)."""
    ids = sorted({g for g in guest_ids if g})
    out = {g: {"level": 1, "founder": False} for g in ids}
    if not ids:
        return out
    try:
        from models.db import get_connection
        conn = get_connection()
        try:
            marks = ",".join("?" * len(ids))
            rows = conn.execute(
                f"SELECT guest_id, SUM(games), SUM(wins) FROM player_stats WHERE guest_id IN ({marks}) "
                "GROUP BY guest_id", ids).fetchall()
            goal_n = {g[0]: g[1] for g in conn.execute(
                f"SELECT guest_id, COUNT(*) FROM player_goals WHERE guest_id IN ({marks}) "
                f"AND goal IN ({','.join('?' * len(GOALS))}) GROUP BY guest_id", ids + list(GOALS)).fetchall()}
            founders = {g[0] for g in conn.execute(
                f"SELECT guest_id FROM player_goals WHERE guest_id IN ({marks}) AND goal = ?",
                ids + [FOUNDER]).fetchall()}
            from services.daily import bonus_xp
            bonus = bonus_xp(conn, ids)
        finally:
            conn.close()
        played = {r[0]: (int(r[1] or 0), int(r[2] or 0)) for r in rows}
        for gid in set(played) | founders | set(bonus) | set(goal_n):
            games, wins = played.get(gid, (0, 0))
            out[gid]["level"] = level(games, wins, int(goal_n.get(gid, 0)), gid in founders, bonus.get(gid, 0))["level"]
        for gid in founders:
            if gid in out:
                out[gid]["founder"] = True
    except Exception:
        logger.exception("[stats] badges_for failed")
    return out
