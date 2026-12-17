"""Stale games: a live game where no person has been connected for
STALE_AFTER_S (15 minutes) is ended, so abandoned rooms cannot live forever.

Run at startup on the rooms restored from the database (ui/app.py, after
game_store.restore()) and every SWEEP_EVERY_S while the server runs.

"Someone is there":
  - 1v1 and vs-bot 1v1: a human player marked connected, or a socket in
    the room (ui/sockets._room_to_sids);
  - online 2v2: a human seat marked connected;
  - 2v2 against three bots: HTTP only, so its routes call touch().
The clock starts at the last time someone was seen; for a room restored
after a restart, at the time it was saved; otherwise when first checked.

Ending one:
  - vs bots: the player's game is recorded as "Abandoned" (history only,
    never counted), unless a bot had already taken over (nothing recorded);
  - online: no stats change, unless the forfeit rule had already applied
    (a reconnect window that ran out; for a restored room, before the
    server stopped), which is then recorded as the normal forfeit.
The room is deleted; the counts are logged and shown on the admin Games page,
and each game ended is written to the admin audit log (admin "system",
action "stale_end"), so the Games page lists it with the reason "stale".
"""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime

logger = logging.getLogger(__name__)

STALE_AFTER_S = 15 * 60
SWEEP_EVERY_S = 60

_seen: dict[str, float] = {}      # room_id -> last time a person was seen there
counts = {"startup": 0, "running": 0}
_sweeper = {"running": False}


def reset() -> None:
    """Tests: forget everything."""
    _seen.clear()
    counts.update(startup=0, running=0)


def total() -> int:
    return counts["startup"] + counts["running"]


def touch(room_id: str | None, now: float | None = None) -> None:
    """Someone is using the room now (the HTTP-only 2v2 table against bots)."""
    if room_id:
        _seen[room_id] = time.time() if now is None else now


def _ts(value) -> float | None:
    try:
        return datetime.fromisoformat(value).timestamp() if isinstance(value, str) else None
    except ValueError:
        return None


def someone_there(room_id: str, blob: dict) -> bool:
    if blob.get("kind") == "team2v2":
        return False                                       # touch() is its only sign
    if blob.get("mode") == "2v2":
        return any(s and not s.get("is_bot") and s.get("connected") for s in blob.get("seats") or [])
    from ui.sockets import _room_to_sids
    if _room_to_sids.get(room_id):
        return True
    return any(not p.get("is_bot") and p.get("connected") for p in blob.get("players") or [])


def _forfeit_due(blob: dict, now: float) -> bool:
    """The forfeit rule had already applied: the window ran out (before the
    server stopped, for a restored room: a restart is not the player's fault)."""
    restored = blob.get("_restored") or {}
    limit = float(restored["saved_at"]) if restored.get("saved_at") else now
    if blob.get("mode") == "2v2":
        return False                                       # per seat: see _end
    d = blob.get("disconnect") or {}
    deadline = _ts(d.get("deadline"))
    return deadline is not None and deadline <= limit


def _end(room_id: str, blob: dict, now: float) -> str:
    """Record what the rules say and delete the room. Returns what was recorded."""
    from ui.app import GameManager, RoomNotFoundError, TeamGame
    store = _store()
    recorded = "none"
    if blob.get("kind") == "team2v2":
        tg = TeamGame.load(room_id)
        if tg is not None and tg.state is not None and not tg.match_over:
            tg.record_stats("L", abandoned=True, uncounted=True)
            recorded = "abandoned"
    elif blob.get("mode") == "2v2":
        from ui import team_online as T
        g = T._game(blob)
        restored = blob.get("_restored") or {}
        limit = float(restored["saved_at"]) if restored.get("saved_at") else now
        if g is not None and not g.match_over:
            for seat in T._humans(blob):
                s = blob["seats"][seat]
                if (not s.get("connected") and s.get("disc_at")
                        and s["disc_at"] + T.reconnect_window(blob) <= limit):
                    T._record(blob, g, seat, s["guest_id"], "L", now, abandoned=True)
                    recorded = "forfeit"
    else:
        try:
            m = GameManager.load(room_id, store)
        except RoomNotFoundError:
            m = None
        if m is not None:
            if m.mode == "solo":
                if m.bot_replacement_seat is None:
                    m.record_abandon(m.human_id, uncounted=True)
                    recorded = "abandoned"
            elif _forfeit_due(blob, now):
                m.record_abandon(int(blob["disconnect"]["seat"]))
                recorded = "forfeit"
    store.delete(room_id)
    _seen.pop(room_id, None)
    _tell(room_id)
    return recorded


def _audit(room_id: str, s: dict, recorded: str, idle: float, startup: bool) -> None:
    """One audit entry per stale game ended (admin Games page: "stale")."""
    try:
        from models import admin as A
        A.audit("system", "stale_end", target_type="game", target_id=room_id, reason="stale",
                old={"mode": s["mode"], "score": s["score"], "players": [p["name"] for p in s["players"]]},
                new=recorded, detail={"idle_s": int(idle), "at": "startup" if startup else "running"})
    except Exception:
        logger.exception("[stale] could not audit room %.8s", room_id)


def _tell(room_id: str) -> None:
    """Any socket still in the room (none, normally) is told the game ended."""
    try:
        from ui.app import socketio
        from ui.sockets import _room_to_sids
        for sid in list((_room_to_sids.pop(room_id, None) or {}).values()):
            socketio.emit("admin_game_ended", {"room_id": room_id, "outcome": "cancel"}, to=sid)
    except Exception:
        logger.exception("[stale] could not tell room %.8s", room_id)


def _store():
    from ui.app import app
    return app.game_store


def sweep(now: float | None = None, *, startup: bool = False) -> int:
    """End every live game nobody has been at for STALE_AFTER_S. Returns how many."""
    from services.admin_games import summary
    now = time.time() if now is None else now
    store = _store()
    ended = 0
    for room_id in list(store.list_active()):
        try:
            busy = getattr(store, "busy_elsewhere", None)
            if busy and busy(room_id):
                continue                                   # another instance runs it (a deploy)
            with store.room_lock(room_id):
                blob = store.get(room_id)
                s = summary(blob)
                if not s or not s["live"]:
                    _seen.pop(room_id, None)               # waiting rooms: the lobby sweeper
                    continue
                if someone_there(room_id, blob):
                    _seen[room_id] = now
                    continue
                if room_id not in _seen:
                    saved = (blob.get("_restored") or {}).get("saved_at")
                    _seen[room_id] = float(saved) if saved else now
                idle = now - _seen[room_id]
                if idle < STALE_AFTER_S:
                    continue
                recorded = _end(room_id, blob, now)
            ended += 1
            _audit(room_id, s, recorded, idle, startup)
            logger.info("[stale] ended %s room=%.8s idle=%ds recorded=%s", s["mode"], room_id, int(idle), recorded)
        except Exception:
            logger.exception("[stale] could not check room %.8s", room_id)
    for rid in [r for r in _seen if r not in set(store.list_active())]:
        _seen.pop(rid, None)
    counts["startup" if startup else "running"] += ended
    if startup:
        logger.info("[stale] %d stale game(s) ended at startup", ended)
    elif ended:
        logger.info("[stale] %d stale game(s) ended (%d since start)", ended, total())
    return ended


def start() -> None:
    """At startup: sweep the restored rooms, then keep sweeping in the
    background. CHKOBBA_STALE_SWEEPER=0 turns both off (tests sweep by hand)."""
    if _sweeper["running"] or os.environ.get("CHKOBBA_STALE_SWEEPER") == "0":
        return
    try:
        sweep(startup=True)
    except Exception:
        logger.exception("[stale] startup sweep failed")
    from ui.app import socketio
    _sweeper["running"] = True

    def loop():
        try:
            while True:
                socketio.sleep(SWEEP_EVERY_S)
                try:
                    sweep()
                except Exception:
                    logger.exception("[stale] sweep failed")
        finally:
            _sweeper["running"] = False

    socketio.start_background_task(loop)
