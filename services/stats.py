"""Player statistics: recorded on the server when a game ends, read by the UI.

Tables (models/migrations.py, 0001): ``player_matches`` (one row per player
per finished or abandoned game) and ``player_stats`` (running totals per
player, split into 'online' and 'bot').

Rules:
- Only the server records, and only when a game ends: a completed match, or
  a game a player left (abandoned = a loss for that player).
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


def level(games: int, wins: int) -> dict:
    """Experience: 10 per game played, 20 more per win. Level n needs 25·(n-1)² XP."""
    xp = 10 * games + 20 * wins
    lvl = int(math.sqrt(xp / 25)) + 1
    floor_xp, next_xp = 25 * (lvl - 1) ** 2, 25 * lvl ** 2
    return {"level": lvl, "xp": xp, "progress": round(100 * (xp - floor_xp) / (next_xp - floor_xp))}


# ── Writing ─────────────────────────────────────────────────────────────────

def record_game(guest_id: str, *, match_key: str, mode: str, category: str,
                opponents: list[str], my_score: int | None, opp_score: int | None,
                result: str, duration_s: int | None = None, abandoned: bool = False,
                forfeit_win: bool = False, partner_left: bool = False) -> bool:
    """Store one finished game for one player and update their totals.

    Both writes happen in one transaction. Returns False (and changes nothing)
    when this player's game was already recorded, or for bots/unknown players.
    *partner_left*: 2v2, this player's partner left and a bot finished for them.
    """
    if not guest_id or guest_id in ("bot", "unknown") or category not in CATEGORIES:
        return False
    from models.db import get_connection
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            "INSERT INTO player_matches (guest_id, match_key, mode, category, opponents, "
            "my_score, opp_score, result, abandoned, forfeit_win, duration_s, ended_at, partner_left) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
            (guest_id, match_key, mode, category, json.dumps(opponents), my_score, opp_score,
             result, int(abandoned), int(forfeit_win),
             None if duration_s is None else max(0, int(duration_s)), now, int(partner_left)))
        if cur.rowcount == 0:
            conn.rollback()
            return False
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


def _row_view(r) -> dict:
    return {
        "result": r["result"],
        "mode": r["mode"],
        "mode_label": MODE_LABELS.get(r["mode"], r["mode"]),
        # Locale key for the mode shown in history (locales: mode.label.*):
        # every game against bots says "Vs bots", whatever its size.
        "label_key": label_key(r["mode"], r["category"]),
        "category": r["category"],
        "opponents": ", ".join(json.loads(r["opponents"] or "[]")) or "?",
        "my_score": r["my_score"],
        "opp_score": r["opp_score"],
        "abandoned": bool(r["abandoned"]),
        "forfeit": bool(r["forfeit_win"]),
        "partner_left": bool(r["partner_left"]) if "partner_left" in r.keys() else False,
        "duration_s": r["duration_s"],
        "duration": _fmt_duration(r["duration_s"]),
        "date": (r["ended_at"] or "")[:10],
        "ended_at": r["ended_at"],
    }


def _fmt_duration(s: int | None) -> str:
    if s is None:
        return "–"
    m, sec = divmod(int(s), 60)
    # Digits only, so every language shows it as is.
    return f"{m}:{sec:02d}" if m < 60 else f"{m // 60}:{m % 60:02d}:{sec:02d}"


def history(guest_id: str, limit: int = 50, category: str | None = None) -> list[dict]:
    """Newest first."""
    if not guest_id:
        return []
    from models.db import get_connection
    conn = get_connection()
    try:
        q = "SELECT * FROM player_matches WHERE guest_id = ?"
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
    if not guest_id:
        return out
    try:
        from models.db import get_connection
        conn = get_connection()
        try:
            rows = conn.execute("SELECT * FROM player_stats WHERE guest_id = ?", (guest_id,)).fetchall()
            results = [r[0] for r in conn.execute(
                "SELECT result FROM player_matches WHERE guest_id = ? ORDER BY ended_at, id", (guest_id,))]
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
        out.update(level(out["games"], out["wins"]))
    except Exception:
        logger.exception("[stats] summary failed")
    return out
