"""Player summary for the top bar, home page and profile.

summary(guest_id) -> games, wins, losses, win rate, streaks, level and the most
recent games, newest first. Pure helpers (win_rate, streaks, level) are kept
separate so they can be unit-tested without a database.
"""
from __future__ import annotations

import math

MODE_LABELS = {
    "1v1": "Online 1v1",
    "solo": "Vs computer",
    "1v1_bot": "Bot room",
    "2v2": "2 vs 2",
}


def win_rate(wins: int, games: int) -> int:
    """Whole percent of games won; 0 when nothing has been played."""
    return round(100 * wins / games) if games else 0


def streaks(results_oldest_first: list[str]) -> tuple[int, int]:
    """(current, best) winning streak from 'W'/'L'/'D' results, oldest first.

    A loss or a draw ends a streak. The current streak is the run of wins that
    ends with the latest game (0 if the latest game was not a win).
    """
    current = best = 0
    for r in results_oldest_first:
        if r == "W":
            current += 1
            best = max(best, current)
        else:
            current = 0
    return current, best


def level(games: int, wins: int) -> dict:
    """Experience: 10 per game played, 20 more per win. Level n needs 25·(n-1)² XP."""
    xp = 10 * games + 20 * wins
    lvl = int(math.sqrt(xp / 25)) + 1
    floor_xp, next_xp = 25 * (lvl - 1) ** 2, 25 * lvl ** 2
    return {"level": lvl, "xp": xp, "progress": round(100 * (xp - floor_xp) / (next_xp - floor_xp))}


def _row_view(m: dict, guest_id: str) -> dict:
    me = next((p for p in m.get("players") or [] if p.get("guest_id") == guest_id), None) or {}
    my_seat = me.get("seat", 0)
    others = [p for p in m.get("players") or [] if p.get("guest_id") != guest_id]
    scores = m.get("scores") or []
    my_score = scores[my_seat % 2] if len(scores) > my_seat % 2 else None
    opp_score = scores[(my_seat + 1) % 2] if len(scores) > (my_seat + 1) % 2 else None
    if m.get("winner") is None:
        result = "D"
    elif m.get("winner") == guest_id:
        result = "W"
    else:
        result = "L"
    return {
        "result": result,
        "mode": m.get("mode", ""),
        "mode_label": MODE_LABELS.get(m.get("mode", ""), m.get("mode", "")),
        "opponents": ", ".join(p.get("display_name") or "?" for p in others) or "?",
        "my_score": my_score,
        "opp_score": opp_score,
        "date": (m.get("ended_at") or "")[:10],
        "forfeit": bool(m.get("was_forfeit")),
    }


def summary(guest_id: str, recent: int = 5) -> dict:
    """Everything the UI shows about a player's record."""
    empty = {"games": 0, "wins": 0, "losses": 0, "draws": 0, "win_rate": 0,
             "streak": 0, "best_streak": 0, "recent": [], **level(0, 0)}
    if not guest_id:
        return empty
    try:
        from models.db import get_user_matches
        rows = [_row_view(m, guest_id) for m in get_user_matches(guest_id, limit=500)]
    except Exception:
        return empty
    results = [r["result"] for r in rows]          # newest first
    wins, losses = results.count("W"), results.count("L")
    cur, best = streaks(list(reversed(results)))
    return {
        "games": len(rows), "wins": wins, "losses": losses, "draws": results.count("D"),
        "win_rate": win_rate(wins, len(rows)), "streak": cur, "best_streak": best,
        "recent": rows[:recent], **level(len(rows), wins),
    }
