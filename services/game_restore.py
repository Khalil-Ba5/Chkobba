"""Games that survive a server restart: what happens to a saved room's clocks.

services/game_store.PersistentGameStore saves every room after every change
and reloads the rooms at start (``mark_restored``).  Nobody is connected at
that point, so the room waits, untouched, for its first player to come back.
That first rejoin "resumes" the room (``resume_1v1`` / ``resume_2v2``):

- every absolute time in the room moves on by the downtime (now - saved_at),
  so the turn clock, the round wait and the rematch wait have exactly what
  they had left when the server stopped;
- the players who are not back yet are treated as just disconnected: the
  usual reconnect window (and, after it, a bot) applies to them;
- when the player whose turn it was is not back, their remaining time is kept
  aside and handed back when they return (``turn_held`` in 1v1, ``held`` on the
  2v2 clock), so nobody loses a turn because of the restart.

The functions here only change the blob; the socket code saves it and starts
the background tasks (ui/sockets.py, ui/team_online.py).
"""
from __future__ import annotations

from datetime import datetime, timedelta

MARK = "_restored"


def mark_restored(blob: dict, saved_at: float) -> None:
    """A room just loaded from the database: forget the old sockets."""
    mode = blob.get("mode")
    if mode == "2v2":
        for s in blob.get("seats") or []:
            if s and not s.get("is_bot"):
                if s.get("connected") and blob.get("status") == "waiting" and not s.get("disc_at"):
                    # A waiting table: the seat's grace to come back starts at
                    # the save (resume_2v2 moves it on by the downtime), not at
                    # the time they sat down, so nobody is dropped as a ghost.
                    s["disc_at"] = saved_at
                s["connected"] = False
                s["sid"] = None
        blob[MARK] = {"saved_at": saved_at}
        return
    from datetime import datetime, timezone
    now_iso = datetime.now(timezone.utc).isoformat()
    for p in blob.get("players") or []:
        if not p.get("is_bot"):
            if p.get("connected") and blob.get("status") in ("waiting", "starting"):
                # A waiting table: the host's grace to come back starts now
                # (they did not leave; the server restarted).
                p["disc_at"] = now_iso
            p["connected"] = False
            p["sid"] = None
    if mode == "1v1" and blob.get("status") == "starting":
        # The countdown task died with the server: start again when both are back.
        blob["status"] = "waiting"
    blob[MARK] = {"saved_at": saved_at}


def is_restored(blob: dict | None) -> bool:
    return bool(blob and blob.get(MARK))


def _shift_iso(value: str | None, d: float) -> str | None:
    try:
        return (datetime.fromisoformat(value) + timedelta(seconds=d)).isoformat() if value else value
    except (TypeError, ValueError):
        return value


def resume_1v1(blob: dict, now: float, joiner_seat: int | None) -> list[int]:
    """First player back in a restored 1v1 (or solo) room.

    Returns the seats of the human players still away; the caller starts their
    reconnect window (which stops the clock until they are back).
    """
    info = blob.pop(MARK, None)
    if not info:
        return []
    d = max(0.0, now - float(info.get("saved_at") or now))
    rw = blob.get("round_wait")
    if rw and rw.get("deadline"):
        rw["deadline"] += d
    disc = blob.get("disconnect")
    if disc:
        disc["deadline"] = _shift_iso(disc.get("deadline"), d)
    if blob.get("mode") != "1v1" or blob.get("status") not in ("active", "round_over"):
        return []
    away = [int(p.get("seat", i)) for i, p in enumerate(blob.get("players") or [])
            if not p.get("is_bot") and int(p.get("seat", i)) != joiner_seat and not p.get("connected")]
    turn = blob.get("turn")
    if turn:
        turn["deadline"] += d
        if away:
            # Someone is away: the clock stops (as for any disconnect), and the
            # time left is handed back when the game goes on.
            blob["turn_held"] = {"key": turn["key"], "seat": turn["seat"],
                                 "remaining": max(0.0, turn["deadline"] - now)}
            blob.pop("turn", None)
    return away


def resume_2v2(blob: dict, now: float, joiner_seat: int | None, notice_after: float) -> list[int]:
    """First player back in a restored 2v2 room. Returns the human seats still away."""
    info = blob.pop(MARK, None)
    if not info:
        return []
    d = max(0.0, now - float(info.get("saved_at") or now))
    for key in ("created_ts", "round_deadline"):
        if isinstance(blob.get(key), (int, float)):
            blob[key] += d
    rematch = blob.get("rematch")
    if isinstance(rematch, dict) and isinstance(rematch.get("deadline"), (int, float)):
        rematch["deadline"] += d
    clock = blob.get("clock")
    if clock:
        for key in ("ready_at", "deadline"):
            if isinstance(clock.get(key), (int, float)):
                clock[key] += d
    away = []
    for i, s in enumerate(blob.get("seats") or []):
        if not s or s.get("is_bot"):
            continue
        for key in ("joined_ts", "disc_at"):
            if isinstance(s.get(key), (int, float)):
                s[key] += d
        if i == joiner_seat or s.get("connected"):
            continue
        away.append(i)
        if not s.get("disc_at"):
            # Announced on the next tick; the usual reconnect window follows.
            s["disc_at"] = now - notice_after
    if clock and clock.get("seat") in away and blob.get("status") == "active":
        clock["held"] = max(0.0, clock["deadline"] - max(now, clock.get("ready_at") or now))
    return away
