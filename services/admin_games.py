"""Games as the admin area sees them: one summary per room in the game store.

summary(blob) -> {room_id, mode, mode_label, players, created_at, score,
                  target, status, live}
  mode: 'online_1v1' (matchmaking or a public room), 'online_2v2',
        'friends' (1v1 or 2v2 friends rooms), 'bots' (vs bots: solo 1v1
        and the 2v2 table against three bots).
live_games() -> the summaries of games being played now.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

MODE_LABELS = {"online_1v1": "1v1 online", "online_2v2": "2v2 online", "friends": "Friends room",
               "bots": "Vs bots"}
LIVE_STATUSES = ("active", "round_over")


def _store():
    from ui.app import app
    return app.game_store


def _pair(v) -> list[int]:
    v = list(v or [0, 0])
    return [int(v[0] or 0), int(v[1] or 0)] if len(v) >= 2 else [0, 0]


def summary(blob: dict) -> dict | None:
    if not isinstance(blob, dict):
        return None
    rid = blob.get("room_id") or ""
    if blob.get("kind") == "team2v2":                      # 2v2 against three bots (one human)
        owner = blob.get("owner") or ""
        players = [{"guest_id": owner, "name": "Player", "is_bot": False, "seat": 0, "team": 0}] + [
            {"guest_id": None, "name": "Bot", "is_bot": True, "seat": i, "team": i % 2} for i in (1, 2, 3)]
        return {"room_id": rid, "mode": "bots", "mode_label": "Vs bots (2v2)", "players": players,
                "created_at": "", "score": _pair(blob.get("match_scores")), "target": blob.get("target"),
                "status": "match_over" if blob.get("match_over") else "active",
                "live": not blob.get("match_over") and blob.get("state") is not None, "teams": True}
    if blob.get("mode") == "2v2":
        g = blob.get("game") or {}
        players = []
        for i, s in enumerate(blob.get("seats") or []):
            if s:
                players.append({"guest_id": None if s.get("is_bot") else s.get("guest_id"),
                                "name": s.get("name") or "?", "is_bot": bool(s.get("is_bot")),
                                "seat": i, "team": i % 2})
        mode = "online_2v2" if blob.get("kind") == "online" else "friends"
        return {"room_id": rid, "mode": mode, "mode_label": MODE_LABELS[mode] + (" (2v2)" if mode == "friends" else ""),
                "players": players, "created_at": blob.get("created_at", ""), "score": _pair(g.get("match_scores")),
                "target": g.get("target") or blob.get("target"), "status": blob.get("status", ""),
                "live": blob.get("status") in LIVE_STATUSES, "teams": True}
    if blob.get("mode") in ("1v1", "solo"):
        g = blob.get("game") or {}
        players = [{"guest_id": None if p.get("is_bot") else p.get("guest_id"), "name": p.get("display_name") or "?",
                    "is_bot": bool(p.get("is_bot")), "seat": p.get("seat", 0), "team": p.get("seat", 0)}
                   for p in blob.get("players") or []]
        if blob.get("mode") == "solo":
            mode, label = "bots", "Vs bots"
        elif blob.get("source") in ("matchmaking", "lobby") or blob.get("visibility") == "public":
            mode, label = "online_1v1", MODE_LABELS["online_1v1"]
        else:
            mode, label = "friends", "Friends room (1v1)"
        return {"room_id": rid, "mode": mode, "mode_label": label, "players": players,
                "created_at": blob.get("created_at", ""), "score": _pair(g.get("match_scores")),
                "target": g.get("target_score") or blob.get("target_score_mp"), "status": blob.get("status", ""),
                "live": blob.get("status") in LIVE_STATUSES and bool(g), "teams": False}
    return None


def all_games() -> list[dict]:
    store = _store()
    out = []
    for rid in store.list_active():
        try:
            s = summary(store.get(rid))
        except Exception:
            logger.exception("admin: could not read room %s", rid[:8])
            continue
        if s:
            s["room_id"] = s["room_id"] or rid
            out.append(s)
    return out


def live_games() -> list[dict]:
    return sorted((s for s in all_games() if s["live"]), key=lambda s: s["created_at"] or "", reverse=True)


def humans(s: dict) -> list[str]:
    return [p["guest_id"] for p in s["players"] if not p["is_bot"] and p["guest_id"]]
