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
import time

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


# ── One game, for its admin page ─────────────────────────────────────────────

def _started_epoch(blob: dict) -> float | None:
    if blob.get("kind") == "team2v2":
        return blob.get("started_at")
    g = blob.get("game") or {}
    return g.get("match_start_time") or g.get("started_at")


def detail(room_id: str) -> dict | None:
    """Everything the game page shows. ``state`` is the whole stored room
    (hands, deck, chat): it is rendered only into admin pages and the admin
    API, never sent on a socket."""
    import json
    blob = _store().get(room_id)
    s = summary(blob)
    if not s:
        return None
    s["room_id"] = s["room_id"] or room_id
    g = (blob.get("game") or {}) if blob.get("kind") != "team2v2" else blob
    started = _started_epoch(blob)
    rounds = [list(r) for r in (g.get("round_history") or [])]          # 1v1 and solo keep every round
    last_round = g.get("round_points_last")                              # 2v2 keeps only the last one
    return {
        **s,
        "duration_s": int(time.time() - started) if started else None,
        "rounds": rounds,
        "last_round": last_round,
        "phase": g.get("phase") or blob.get("status"),
        "chat": [{"name": c.get("display_name") or "?", "guest_id": c.get("guest_id"),
                  "message": c.get("message", ""), "ts": c.get("ts", "")} for c in (blob.get("chat") or [])],
        "state": json.dumps(blob, indent=1, sort_keys=True, default=str),
    }


# ── Finished games (from the stats table) ───────────────────────────────────

FINISHED_PER_PAGE = 25


def _room_of(match_key: str) -> str:
    parts = (match_key or "").split(":")
    return parts[1] if parts[0] == "t2" and len(parts) > 1 else parts[0]


def finished(q: str = "", page: int = 1, per_page: int = FINISHED_PER_PAGE) -> tuple[list[dict], int]:
    """Recently finished games, newest first; *q* keeps the games of players
    whose name contains it (or whose internal id starts with it)."""
    from models.db import get_connection
    from services.admin_players import _like
    q = (q or "").strip()[:64]
    where, args = "", []
    if q:
        where = ("WHERE pm.match_key IN (SELECT p2.match_key FROM player_matches p2 JOIN guests g2 "
                 "ON g2.guest_id = p2.guest_id WHERE LOWER(g2.display_name) LIKE LOWER(?) ESCAPE '\\' OR g2.guest_id LIKE ?)")
        args = [_like(q), q + "%"]
    conn = get_connection()
    try:
        total = conn.execute(f"SELECT COUNT(DISTINCT pm.match_key) FROM player_matches pm {where}", args).fetchone()[0]
        keys = conn.execute(
            f"SELECT pm.match_key, MAX(pm.ended_at) AS ended_at FROM player_matches pm {where} "
            f"GROUP BY pm.match_key ORDER BY MAX(pm.ended_at) DESC LIMIT ? OFFSET ?",
            args + [per_page, max(0, page - 1) * per_page]).fetchall()
        rows = _match_rows(conn, [k["match_key"] for k in keys])
    finally:
        conn.close()
    stale = _stale_rooms([_room_of(k["match_key"]) for k in keys])
    out = []
    for k in keys:
        players = rows.get(k["match_key"], [])
        facts = _match_facts(players)
        if _room_of(k["match_key"]) in stale:
            facts["end_reason"] = "stale"
        out.append({"match_key": k["match_key"], "ended_at": k["ended_at"], "players": players, **facts})
    return out, total


def _stale_rooms(rooms: list[str]) -> set[str]:
    """The rooms among *rooms* that were ended as stale (services/stale_games.py)."""
    rooms = sorted({r for r in rooms if r})
    if not rooms:
        return set()
    from models.db import get_connection
    conn = get_connection()
    try:
        return {r[0] for r in conn.execute(
            "SELECT target_id FROM admin_audit WHERE action = 'stale_end' AND target_id IN (%s)"
            % ",".join("?" * len(rooms)), rooms).fetchall()}
    finally:
        conn.close()


def stale_ended(limit: int = 20) -> list[dict]:
    """The latest games ended as stale, newest first, recorded or not
    (an online game ended that way changes no stats, so it has no match)."""
    import json
    from models import admin as A
    rows, _n = A.audit_list(page=1, action="stale_end", per_page=limit)
    out = []
    for r in rows:
        try:
            old = json.loads(r["old_value"] or "{}")
        except ValueError:
            old = {}
        out.append({"at": r["at"], "room_id": r["target_id"] or "", "mode": old.get("mode", ""),
                    "players": old.get("players") or [], "score": old.get("score") or [0, 0],
                    "recorded": (r["new_value"] or "").strip('"'), "reason": r["reason"] or "stale"})
    return out


def _match_rows(conn, keys: list[str]) -> dict[str, list[dict]]:
    if not keys:
        return {}
    rows = conn.execute(
        "SELECT pm.match_key, pm.guest_id, g.display_name, pm.mode, pm.category, pm.opponents, pm.my_score, "
        "pm.opp_score, pm.result, pm.abandoned, pm.forfeit_win, pm.partner_left, pm.duration_s, pm.ended_at "
        "FROM player_matches pm LEFT JOIN guests g ON g.guest_id = pm.guest_id "
        "WHERE pm.match_key IN (%s) ORDER BY pm.id" % ",".join("?" * len(keys)), keys).fetchall()
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(r["match_key"], []).append(dict(r))
    return out


def _match_facts(players: list[dict]) -> dict:
    first = players[0] if players else {}
    if any(p["abandoned"] for p in players) or any(p["forfeit_win"] for p in players):
        end = "forfeit / left"
    else:
        end = "finished"
    return {"mode": first.get("mode", ""), "category": first.get("category", ""),
            "duration_s": max([p["duration_s"] or 0 for p in players] or [0]) or None, "end_reason": end}


def match(match_key: str) -> dict | None:
    from models import admin as A
    from models.db import get_connection
    conn = get_connection()
    try:
        players = _match_rows(conn, [match_key]).get(match_key)
    finally:
        conn.close()
    if not players:
        return None
    room = _room_of(match_key)
    ends, _n = A.audit_list(page=1, action="end_game", target_type="game", target_id=room, per_page=5)
    facts = _match_facts(players)
    if _stale_rooms([room]):
        facts["end_reason"] = "stale (no person connected for 15 minutes)"
    if ends:
        facts["end_reason"] = "ended by an admin (" + ends[0]["new_value"].strip('"') + ")"
    return {"match_key": match_key, "room_id": room, "players": players,
            "ended_at": max(p["ended_at"] for p in players), "admin_ends": ends, **facts}


# ── Ending a stuck game ──────────────────────────────────────────────────────

OUTCOMES = ("cancel", "forfeit")


def end_game(room_id: str, outcome: str, loser: str | None, *, admin: str, reason: str, ip: str) -> str:
    """End a live game. cancel: nobody's stats change. forfeit: *loser* (a
    person at the table) loses by forfeit, the other side wins. Then the room
    is closed and the people at the table are told. Returns ok | gone | bad."""
    from models import admin as A
    from ui import team_online as T
    from ui.app import GameManager, RoomNotFoundError, TeamGame
    store = _store()
    if outcome not in OUTCOMES:
        return "bad"
    with store.room_lock(room_id):
        blob = store.get(room_id)
        s = summary(blob)
        if not s or not s["live"]:
            return "gone"
        people = humans(s)
        if outcome == "forfeit" and loser not in people:
            return "bad"
        loser_name = next((p["name"] for p in s["players"] if p["guest_id"] == loser), "") if loser else ""
        now = time.time()
        lost: set[str] = set()
        if blob.get("kind") == "team2v2":
            if outcome == "forfeit":
                tg = TeamGame.load(room_id)
                if tg is not None:
                    tg.record_stats("L", abandoned=True)
                lost = {loser}
        elif blob.get("mode") == "2v2":
            g = T._game(blob)
            if outcome == "forfeit" and g is not None and not g.match_over:
                lseat = T.seat_of(blob, loser)
                for seat in T._humans(blob):
                    gid = blob["seats"][seat]["guest_id"]
                    beaten = seat % 2 == lseat % 2
                    if beaten:
                        lost.add(gid)
                    T._record(blob, g, seat, gid, "L" if beaten else "W", now,
                              abandoned=seat == lseat, forfeit_win=not beaten)
            blob["status"] = "closed"
        else:
            if outcome == "forfeit":
                try:
                    m = GameManager.load(room_id, store)
                    seat = next(p["seat"] for p in s["players"] if p["guest_id"] == loser)
                    if m.mode == "solo":
                        seat = m.human_id
                    m.record_abandon(seat)
                except (RoomNotFoundError, StopIteration):
                    return "gone"
                lost = {loser}
        store.delete(room_id)
    A.audit(admin, "end_game", target_type="game", target_id=room_id, reason=reason,
            old={"mode": s["mode"], "score": s["score"], "players": [p["name"] for p in s["players"]]},
            new=outcome, detail={"loser": loser} if loser else None, ip=ip)
    _tell_table(room_id, s, outcome, loser_name, lost)
    return "ok"


def _tell_table(room_id: str, s: dict, outcome: str, loser_name: str, lost: set[str]) -> None:
    """Every person at the table gets 'admin_game_ended' (js/notices.js shows it)."""
    from ui.sockets import emit_to_guest
    for gid in humans(s):
        payload = {"room_id": room_id, "outcome": outcome, "loser_name": loser_name,
                   "you": ("lost" if gid in lost else "won") if outcome == "forfeit" else None}
        try:
            emit_to_guest(gid, "admin_game_ended", payload)
        except Exception:
            logger.exception("admin: could not tell %s", gid[:8])


# ── A player banned during a game ────────────────────────────────────────────

def end_for_ban(guest_id: str, *, admin: str, ip: str) -> list[str]:
    """The player was just banned: their online games stop now.

    - 1v1 (online or friends): the game ends at once; the banned player loses by
      forfeit, the opponent wins. Both pages are told (js/notices.js).
    - 2v2: a bot takes the seat for the rest of the match (the banned player
      loses by forfeit); the others see a notice over the table.
    Games against the bots stay open, as the ban allows them. Returns the rooms.
    """
    from models import admin as A
    from ui import team_online as T
    from ui.app import GameManager, RoomNotFoundError, socketio
    from ui.sockets import emit_to_guest
    store = _store()
    done: list[str] = []
    for room_id in store.list_active():
        tell, what = None, "forfeit"
        with store.room_lock(room_id):
            blob = store.get(room_id)
            s = summary(blob)
            if not s or s["mode"] == "bots" or guest_id not in humans(s):
                continue
            if blob.get("mode") == "2v2":
                seat = T.seat_of(blob, guest_id)
                if seat is None:
                    continue
                now = T._now()
                sid = blob["seats"][seat].get("sid")
                if blob.get("status") in LIVE_STATUSES:
                    T.replace_with_bot(blob, seat, now, "banned")
                    what = "bot_takes_seat"
                elif blob.get("status") == "waiting":
                    T.leave(blob, guest_id, now)
                    what = "left_table"
                else:
                    continue
                if sid:
                    socketio.emit("t_closed", {"reason": "banned"}, to=sid)
            else:
                if not s["live"]:
                    continue
                try:
                    m = GameManager.load(room_id, store)
                    seat = next(p["seat"] for p in s["players"] if p["guest_id"] == guest_id)
                    m.record_abandon(seat)           # a loss for them, a win for the other
                except (RoomNotFoundError, StopIteration):
                    continue
                store.delete(room_id)
                tell = s
        done.append(room_id)
        A.audit(admin, "end_game", target_type="game", target_id=room_id, reason="player banned",
                old={"mode": s["mode"], "score": s["score"], "players": [p["name"] for p in s["players"]]},
                new=what, detail={"loser": guest_id}, ip=ip)
        if tell:
            name = next((p["name"] for p in s["players"] if p["guest_id"] == guest_id), "")
            for gid in humans(s):
                try:
                    emit_to_guest(gid, "admin_game_ended", {
                        "room_id": room_id, "outcome": "banned", "loser_name": name,
                        "you": "lost" if gid == guest_id else "won"})
                except Exception:
                    logger.exception("admin: could not tell %s", gid[:8])
        logger.info("[ban] %.8s removed from room %.8s", guest_id, room_id)
    return done
