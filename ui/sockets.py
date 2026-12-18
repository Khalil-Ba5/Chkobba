"""ui/sockets.py — Flask-SocketIO event handlers for Chkobba.

Imported at the bottom of ui/app.py (after all symbols are defined) to avoid
circular imports.

Solo bot turn (HTTP and socket share one pipeline)
--------------------------------------------------
1. Human move: ``GameManager._execute_human_move`` saves with ``BOT_MOVING``,
   then ``schedule_solo_bot_pipeline`` (never runs AI on the request thread).
2. Immediate client ack:
   - HTTP: ``POST /api/play`` returns ``view_data()`` with ``bot_computing``.
   - Socket: ``play_card`` emits ``state_snapshot`` to the room, then starts
     ``_bg_human_play`` for animation deltas only.
3. Background ``solo_bot_pipeline``: ``compute_bot_move()`` → pending snapshot.
4. Commit + delta emits:
   - Socket room with a live subscriber: pipeline commits and ``_emit_play_events``.
   - HTTP-only (no socket in room): pipeline stops; client commits via
     ``POST /api/bot_move`` after animations.

Per-process state
-----------------
_sid_to_room  : sid → room_id
_sid_to_seat  : sid → seat index (0 or 1; 0 for all solo clients)
_room_to_sids : room_id → {seat → sid}  (for private multiplayer snapshots)
_room_seqs    : room_id → monotonic sequence counter

Phase 4-Break2 additions
------------------------
* join_lobby / leave_lobby   — subscribe to real-time lobby_update events
* cancel_matchmaking         — remove player from matchmaking queue
* on_game_join updated       — tracks seat, handles multiplayer start
* on_play_card updated       — seat-aware, sends private state snapshots in 1v1
* _start_mp_game             — fires when both players are connected
* _emit_private_snapshots    — sends per-seat state to each player's sid
"""

from __future__ import annotations

import logging
import os
import random
from engine.game_state import deal_rng
import time

from flask import session, request
from flask_socketio import emit, join_room, leave_room

from ui.app import (
    _later,
    app,
    socketio,
    GameManager,
    RoomNotFoundError,
    GamePhase,
    card_from_data,
    IN_GAME_STATUSES,
    BOT_DEFAULT_NAME,
    _bot_avatar_url,
    _ensure_blob_player_avatars,
    _room_seat,
    _was_replaced,
    timeout_move,
    QUICK_CHAT_EMOJIS,
    QUICK_CHAT_PHRASES,
    free_chat_allowed,
)
from engine.utils import card_to_str
from models.db import record_match
from services import conn_health, presence, reconnect

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Per-process bookkeeping
# ---------------------------------------------------------------------------

_sid_to_room:      dict[str, str | None]         = {}
_sid_to_seat:      dict[str, int]                = {}   # seat per connected client
_room_to_sids:     dict[str, dict[int, str]]     = {}   # room_id → {seat → sid}
_room_seqs:        dict[str, int]                = {}
# Active disconnection timers: room_id → guest_id being waited on.
# A background task checks this before replacing the player with a bot.
# Setting it to "" cancels the pending replacement.
_disconnect_tasks: dict[str, str]                = {}
# guest_id → sid for direct friend / invite notifications (any page).
_guest_to_sid:     dict[str, str]                = {}
# Prevent duplicate bot pipelines for the same room (HTTP + socket, or double join).
_active_bot_pipelines: set[str] = set()
_bot_pipeline_rerun: set[str] = set()     # rooms whose bot turn was requested mid-run
# Rooms that already have a turn-clock watcher running.
_turn_watchers: set[str] = set()
_round_watchers: set[str] = set()
# (room_id, seat) → when that seat last sent a quick reaction.
_quick_chat_sent: dict[tuple[str, int], float] = {}
QUICK_CHAT_COOLDOWN_S = 2.5

BOT_THINKING_DELAY: float = (
    float(os.environ.get("BOT_THINKING_DELAY_MS", "400")) / 1000.0
)
# Solo: first bot move — wait for opening deal fly-in before pending/commit snapshots.
# Client also stashes pending play if commit arrives during deal.
SOLO_OPENING_BOT_DELAY_S: float = float(os.environ.get("SOLO_OPENING_BOT_DELAY_S", "1.5"))
SOLO_OPENING_POST_PENDING_S: float = float(os.environ.get("SOLO_OPENING_POST_PENDING_S", "0.8"))
# The computer answers like a person: between 0.7 and 1.3 s after the player's card
# (a different wait each time), never the same beat twice.
BOT_REPLY_MIN_S: float = 0.7
BOT_REPLY_MAX_S: float = 1.3
_PAUSE_RNG = random.SystemRandom()      # a pause is not a deal: nothing here shuffles
_BOT_FIXED_S = 0.15 + 0.3     # the "thinking" beat before the card is shown and the beat after the commit


def bot_reply_pause() -> float:
    """The wait between showing the computer's card and playing it, so that the whole
    reply (thinking beat, this wait, the beat after) lasts BOT_REPLY_MIN_S..BOT_REPLY_MAX_S."""
    return _PAUSE_RNG.uniform(BOT_REPLY_MIN_S - _BOT_FIXED_S, BOT_REPLY_MAX_S - _BOT_FIXED_S)


def _sanctioned(what: str) -> bool:
    """A ban (or, for chat, a mute) stops this event: the player is told why."""
    from services import moderation
    s = moderation.blocked(session.get("guest_id"), what)
    if not s:
        return False
    emit("sanction", moderation.public(s))
    emit("error", {"code": "banned" if s["kind"] == "ban" else "muted"})
    return True


def _too_fast(error_event: str = "error") -> bool:
    """Game actions over the rate limit (services/rate_limit.py): the page is
    told "rate_limited" and shows a friendly message; the action is dropped."""
    from services import rate_limit
    if rate_limit.hit("game", session.get("guest_id")):
        return False
    conn_health.move_rejected("rate_limited")
    emit(error_event, {"code": "rate_limited"})
    return True


def _draining(error_event: str = "error") -> bool:
    """This instance is stopping (a deploy): no move or new game is taken here.
    The page keeps its move and sends it again to the new instance."""
    from services import lifecycle
    if not lifecycle.draining:
        return False
    emit(error_event, {"code": "server_restarting"})
    return True


HANDOFF_RETRY_MS = 500


def _held(room_id: str | None, event: str = "room_handoff") -> bool:
    """Another instance still holds the room (a deploy: services/game_store
    "Handoff"): this one neither joins nor plays it until it is released.
    The page is told to show "Reconnexion…" and to ask again."""
    held = getattr(app.game_store, "held", None)
    if not room_id or held is None or not held(room_id):
        return False
    emit(event, {"room_id": room_id, "retry_ms": HANDOFF_RETRY_MS})
    return True


def _given_away(room_id: str) -> bool:
    """Checked again under the room lock: the room was handed to the new
    instance while this move waited for the lock (it is not played here)."""
    busy = getattr(app.game_store, "busy_elsewhere", None)
    return bool(busy and busy(room_id))


def _may_forfeit(room_id: str, store=None) -> bool:
    """A reconnect window ran out: not while the room is being handed over
    (the player may be waiting on the new instance; the server's fault)."""
    may = getattr(store or app.game_store, "may_forfeit", None)
    return may(room_id) if may else True


def _maintenance() -> bool:
    """Maintenance is on: a new game (a rematch) cannot start; the player is told."""
    if _draining():
        return True
    from services import notices
    if not notices.maintenance_active():
        return False
    emit("notices", notices.public())
    emit("error", {"code": "maintenance"})
    return True


def _next_seq(room_id: str) -> int:
    _room_seqs[room_id] = _room_seqs.get(room_id, 0) + 1
    return _room_seqs[room_id]


def _solo_room_has_live_socket(room_id: str, store) -> bool:
    """True if any client is joined to this solo room via Socket.IO."""
    for sid in _room_to_sids.get(room_id, {}).values():
        if sid:
            return True
    blob = store.get(room_id)
    if not blob:
        return False
    return any(p.get("sid") for p in blob.get("players", []) if not p.get("is_bot"))


def _rid(value) -> str | None:
    """A room id from a client payload, or None if it is not a plain short string."""
    return value if isinstance(value, str) and 0 < len(value) <= 64 else None


def _authorize(room_id: str | None) -> tuple[dict | None, int | None]:
    """(blob, seat) if the caller holds a seat in *room_id*; else emit an error.

    The seat comes from the room itself, never from what the client sent or from
    a different room this socket joined earlier.  In a 1v1 only the tab that
    joined last may act: an older tab of the same player is told the game moved.
    """
    blob = app.game_store.get(room_id) if room_id else None
    seat = _room_seat(blob, room_id) if blob else None
    if seat is None:
        conn_health.move_rejected("not_in_room")
        emit("error", {"code": "not_in_room"})
        return None, None
    if blob.get("mode") == "1v1":
        me = next((p for p in blob.get("players", []) if p.get("seat") == seat), None)
        if me and me.get("sid") and me["sid"] != request.sid:
            conn_health.move_rejected("session_moved")
            emit("session_moved", {"room_id": room_id})
            return None, None
    return blob, seat


def _resync(manager: GameManager, room_id: str, seat: int) -> None:
    """Send the caller the room as it is now (after a rejected or stale action)."""
    vd = manager.view_data(viewer_seat=seat)
    vd["seq"] = _room_seqs.get(room_id, 0)
    emit("state_snapshot", vd)


ACTION_MEMORY = 32


def _action_id(data: dict) -> str | None:
    a = data.get("action_id")
    return a if isinstance(a, str) and 0 < len(a) <= 64 else None


def _seen_action(room_id: str, blob: dict, data: dict) -> bool:
    """True if this action id was already applied in this room (a resent move).

    Each page action carries a random ``action_id``, kept when the page sends
    it again after a reconnect.  The room keeps the ids of the last applied
    actions in its blob (saved with it, so a repeat is recognised after a
    restart or on another instance): a move whose answer was lost is never
    played twice.  A refused action is not remembered, so its resend gets
    the real answer again.  Call inside the room lock.  No id: never a repeat.
    """
    action_id = _action_id(data)
    if action_id and action_id in (blob.get("actions") or []):
        logger.info("[socket] repeated action ignored  room=%.8s", room_id)
        return True
    return False


def _remember_action(room_id: str, data: dict) -> None:
    """The action was applied: remember its id (inside the room lock)."""
    action_id = _action_id(data)
    if not action_id:
        return
    blob = app.game_store.get(room_id)
    if blob is None:
        return
    blob["actions"] = ((blob.get("actions") or []) + [action_id])[-ACTION_MEMORY:]
    app.game_store.set(room_id, blob)


def _stale_turn(manager: GameManager, data: dict) -> bool:
    """True if a 1v1 action names a turn that is no longer the running one.

    The page sends the key of the turn it showed when the player acted, so a
    move that arrives late (slow network, a retry) can never land on the next
    turn.  Clients that send no key are not checked.
    """
    key = data.get("turn_key")
    if manager.mode != "1v1" or not isinstance(key, str):
        return False
    blob = app.game_store.get(manager.room_id) or {}
    turn = blob.get("turn")
    return bool(turn) and turn.get("key") != key


def emit_to_guest(guest_id: str, event: str, payload: dict) -> bool:
    """Deliver a socket event to a guest if they are connected."""
    if not guest_id or guest_id in ("bot", "unknown"):
        return False
    sid = _guest_to_sid.get(guest_id)
    if sid:
        socketio.emit(event, payload, to=sid)
        return True
    socketio.emit(event, payload, room=f"guest:{guest_id}")
    return False


def _seat_to_sid(room_id: str, seat: int, blob: dict | None = None) -> str | None:
    """Return the active socket SID for a seat.

    Primary source is the in-process map (fast path).  When players connect on
    different workers, fall back to the shared room blob's player.sid field so
    private emits still reach both participants.
    """
    sid = _room_to_sids.get(room_id, {}).get(seat)
    if sid:
        return sid

    if blob is None:
        blob = app.game_store.get(room_id)
    if not blob:
        return None

    for p in blob.get("players", []):
        if p.get("seat") == seat and p.get("sid"):
            sid = str(p["sid"])
            _room_to_sids.setdefault(room_id, {})[seat] = sid
            return sid
    return None


def _sids_blocking(room_id: str, blob: dict, sender: str) -> list[str]:
    """The sockets, in this 1v1 room, of players who blocked *sender*."""
    from services import blocks
    players = blob.get("players") or []
    deaf = blocks.who_blocked(sender, [p.get("guest_id", "") for p in players])
    out = []
    for p in players:
        if p.get("guest_id") in deaf:
            sid = _seat_to_sid(room_id, p.get("seat", 0), blob)
            if sid:
                out.append(sid)
    return out


# ---------------------------------------------------------------------------
# Connection lifecycle
# ---------------------------------------------------------------------------


@socketio.on("connect")
def on_connect(_auth=None):                # Flask-SocketIO passes the auth data
    # The socket proves who it is with the same chk_id cookie as the pages;
    # the session copy is replaced with what the cookie says. No valid
    # cookie: the connection is refused (the page makes the guest first).
    from models import identity
    row = identity.lookup(request.cookies.get("chk_id"))
    if not row:
        session.pop("guest_id", None)
        logger.info("[socket] refused: no valid identity cookie  sid=%.8s", request.sid)
        return False
    guest_id = row["guest_id"]
    session["guest_id"] = guest_id
    _sid_to_room[request.sid] = None
    _sid_to_seat[request.sid] = 0
    if guest_id and guest_id not in ("unknown", "bot"):
        _guest_to_sid[guest_id] = request.sid
        join_room(f"guest:{guest_id}")
        presence.connected(guest_id)
        from services import sessions
        sessions.connected(guest_id)
        from services import activity
        activity.seen(guest_id)
    conn_health.socket_opened()
    logger.info("[socket] connect  sid=%.8s  guest=%s", request.sid, guest_id)


@socketio.on("clock_sync")
def on_clock_sync(_data=None):
    """The server's clock (epoch ms) for js/server-clock.js: pages work out
    their offset from the round trip and count turns down to the server's
    deadline (turn.deadline_ms)."""
    return {"t": time.time() * 1000.0}


@socketio.on("disconnect")
def on_disconnect(_reason=None):          # Flask-SocketIO 5.5 passes the reason
    sid     = request.sid
    guest_id = session.get("guest_id", "")
    from ui.app import _lobby_viewers
    _lobby_viewers.pop(sid, None)
    if sid in _sid_to_room:                    # an accepted socket (refused ones were never counted)
        from ui import team_online
        conn_health.socket_closed(_reason, bool(_sid_to_room.get(sid) or team_online.room_of_sid(sid)))
    if guest_id and _guest_to_sid.get(guest_id) == sid:
        _guest_to_sid.pop(guest_id, None)
    if guest_id and guest_id not in ("unknown", "bot"):
        presence.disconnected(guest_id)
        from services import sessions
        sessions.disconnected(guest_id)
    room_id = _sid_to_room.pop(sid, None)
    seat    = _sid_to_seat.pop(sid, 0)

    # Remove from room-to-sids mapping, unless a newer socket already took the seat.
    if room_id and _room_to_sids.get(room_id, {}).get(seat) == sid:
        _room_to_sids[room_id].pop(seat, None)
        if not _room_to_sids[room_id]:
            del _room_to_sids[room_id]

    if room_id:
        _mark_disconnected(room_id, sid, seat)

    from ui import team_online           # 2v2 rooms keep their own socket list
    team_online.socket_gone(sid)

    logger.info("[socket] disconnect  sid=%.8s  room=%s  seat=%s", sid, room_id, seat)


def _mark_disconnected(room_id: str, sid: str, seat: int) -> None:
    """Clear this socket's presence; in a live 1v1, start the reconnect window."""
    _start_away(room_id, seat, lambda p: p.get("sid") == sid)


def _start_away(room_id: str, seat: int, match) -> None:
    """The player *match* picks is gone: in a live 1v1, start the reconnect window."""
    with app.game_store.room_lock(room_id):
        blob = app.game_store.get(room_id)
        if not blob:
            return
        player = next((p for p in blob.get("players", []) if match(p)), None)
        if player is None:
            return
        player["connected"] = False
        player["sid"] = None
        if blob.get("status") in ("active", "round_over") and not player.get("gone_at"):
            player["gone_at"] = time.time()
            conn_health.seat_gone(blob)
        in_match = blob.get("mode") == "1v1" and blob.get("status") in ("active", "round_over")
        if blob.get("status") == "waiting":
            # Left the waiting screen: the table closes after a short grace
            # unless they come back (a reload does) - app.waiting_close_reason.
            from datetime import datetime, timezone
            player["disc_at"] = datetime.now(timezone.utc).isoformat()
        window = reconnect.window(blob)
        if in_match:
            from datetime import datetime, timezone, timedelta
            deadline = (datetime.now(timezone.utc) + timedelta(seconds=window)).isoformat()
            blob["disconnect"] = {
                "seat":     seat,
                "guest_id": player.get("guest_id", ""),
                "deadline": deadline,
            }
            blob.pop("turn", None)  # the clock waits for them
        app.game_store.set(room_id, blob)

    if not in_match:
        return
    guest_id = player.get("guest_id", "")
    _disconnect_tasks[room_id] = guest_id
    socketio.emit(
        "player_disconnected",
        {
            "seat":         seat,
            "display_name": player.get("display_name") or "",   # the page names a nameless one
            "deadline_secs": window,
            "seq":          _next_seq(room_id),
        },
        to=room_id,
    )
    socketio.start_background_task(_reconnect_timeout, room_id, seat, guest_id, app.game_store)


# ---------------------------------------------------------------------------
# Lobby subscription
# ---------------------------------------------------------------------------


@socketio.on("join_lobby")
def on_join_lobby(_data=None):
    join_room("lobby")
    from ui.app import _lobby_for, _lobby_base, _lobby_viewers
    _lobby_viewers[request.sid] = session.get("guest_id", "")
    emit("lobby_tables", {"tables": _lobby_for(_lobby_viewers[request.sid], _lobby_base())})
    logger.info("[socket] join_lobby  sid=%.8s", request.sid)


@socketio.on("leave_lobby")
def on_leave_lobby(_data=None):
    leave_room("lobby")
    from ui.app import _lobby_viewers
    _lobby_viewers.pop(request.sid, None)


# ---------------------------------------------------------------------------
# Matchmaking
# ---------------------------------------------------------------------------


@socketio.on("cancel_matchmaking")
def on_cancel_matchmaking(_data=None):
    guest_id = session.get("guest_id", "")
    if guest_id:
        app.matchmaking_queue.cancel(guest_id)
    logger.info("[socket] cancel_matchmaking  guest=%.8s", guest_id)


# ---------------------------------------------------------------------------
# Waiting-room chat
# ---------------------------------------------------------------------------


@socketio.on("room_chat")
def on_room_chat(data: dict):
    """A player sends a chat message in the waiting room (or in-game)."""
    data = data if isinstance(data, dict) else {}
    room_id = _rid(data.get("room_id")) or _sid_to_room.get(request.sid)
    if not room_id:
        return

    raw_msg = str(data.get("message", "")).strip()[:200]
    if not raw_msg or _sanctioned("chat"):
        return
    peek = app.game_store.get(room_id)
    if peek is not None and not free_chat_allowed(peek):
        # Random and public tables: quick phrases and emoji only (quick_chat).
        emit("error", {"code": "chat_friends_only"})
        return

    display_name = session.get("display_name", "Guest")

    from datetime import datetime, timezone
    with app.game_store.room_lock(room_id):
        blob, _seat = _authorize(room_id)
        if blob is None:
            return
        chat = blob.setdefault("chat", [])
        chat.append({
            "guest_id": session.get("guest_id", ""),     # for reports and account deletion
            "display_name": display_name,
            "message": raw_msg,
            "ts": datetime.now(timezone.utc).isoformat(),
        })
        blob["chat"] = chat[-50:]
        app.game_store.set(room_id, blob)

    # Not to the players who blocked the sender (services/blocks.py); the sender is not told.
    sender = session.get("guest_id", "")
    socketio.emit(
        "chat_message",
        {"display_name": display_name, "message": raw_msg, "guest_id": sender},
        to=room_id, skip_sid=_sids_blocking(room_id, blob, sender) or None,
    )
    logger.debug("[chat] room=%.8s  %s: %s", room_id, display_name, raw_msg[:40])


# ---------------------------------------------------------------------------
# Rematch
# ---------------------------------------------------------------------------


@socketio.on("rematch_offer")
def on_rematch_offer(data: dict):
    """Player who just finished a match offers a rematch."""
    data = data if isinstance(data, dict) else {}
    if _too_fast():
        return
    old_room_id = _rid(data.get("room_id")) or _sid_to_room.get(request.sid)
    if not old_room_id:
        return

    guest_id     = session.get("guest_id", "")
    display_name = session.get("display_name", "Guest")
    if _sanctioned("play") or _maintenance():
        return

    with app.game_store.room_lock(old_room_id):
        old_blob, _seat = _authorize(old_room_id)
        if old_blob is None:
            return
        if old_blob.get("mode") != "1v1" or old_blob.get("status") != "match_over":
            emit("error", {"code": "match_not_over"})
            return

        pending_id = old_blob.get("rematch_room")
        pending = app.game_store.get(pending_id) if pending_id else None
        if pending and pending.get("status") == "waiting":
            if pending.get("created_by") == guest_id:
                emit("rematch_offered_sent", {"new_room_id": pending_id})
            else:  # both players asked: that is an acceptance
                socketio.emit("rematch_accepted", {"room_id": pending_id}, to=old_room_id)
            return

        # A fresh room with the same two players, seats swapped for fairness.
        new_room_id = _new_room_id()
        new_players = sorted(
            (
                {
                    "guest_id":     p.get("guest_id", ""),
                    "display_name": p.get("display_name", "?"),
                    "seat":         1 - p.get("seat", 0),
                    "is_bot":       p.get("is_bot", False),
                    "connected":    False,
                    "sid":          None,
                    "avatar_key":   p.get("avatar_key"),
                    "avatar_url":   p.get("avatar_url"),
                }
                for p in old_blob.get("players", [])
            ),
            key=lambda p: p["seat"],
        )

        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        app.game_store.set(new_room_id, {
            "room_id":         new_room_id,
            "rematch_of":      old_room_id,
            "mode":            "1v1",
            "status":          "waiting",
            "visibility":      "private",
            "source":          old_blob.get("source") or "friends",   # same chat rules as before
            "created_by":      guest_id,
            "target_score_mp": old_blob.get("target_score_mp", 11),
            "created_at":      now,
            "last_action_at":  now,
            "players":         new_players,
            "chat":            [],
        })
        old_blob["rematch_room"] = new_room_id
        app.game_store.set(old_room_id, old_blob)

    # Both players are still in the *old* socket room, so rematch events go there.
    socketio.emit(
        "rematch_offered",
        {"from_player": display_name, "new_room_id": new_room_id, "old_room_id": old_room_id},
        to=old_room_id,
        skip_sid=request.sid,
    )
    emit("rematch_offered_sent", {"new_room_id": new_room_id})
    logger.info("[rematch] room=%.8s → new=%.8s  by=%s", old_room_id, new_room_id, display_name)


@socketio.on("rematch_response")
def on_rematch_response(data: dict):
    """Opponent responds to a rematch offer."""
    data     = data if isinstance(data, dict) else {}
    if _too_fast():
        return
    room_id  = _rid(data.get("room_id"))   # the NEW rematch room
    accepted = bool(data.get("accepted"))
    guest_id = session.get("guest_id", "")
    if accepted and (_sanctioned("play") or _maintenance()):
        return

    blob, _seat = _authorize(room_id)
    if blob is None:
        return
    old_room_id = blob.get("rematch_of")
    if not old_room_id or blob.get("status") != "waiting" or blob.get("created_by") == guest_id:
        emit("error", {"code": "no_rematch_offer"})
        return

    if accepted:
        socketio.emit("rematch_accepted", {"room_id": room_id}, to=old_room_id)
    else:
        app.game_store.delete(room_id)
        socketio.emit("rematch_declined", {}, to=old_room_id)

    logger.info("[rematch] response  room=%.8s  accepted=%s  guest=%.8s",
                room_id, accepted, guest_id)


def _new_room_id() -> str:
    """Generate a short random room ID (collision probability negligible at this scale)."""
    import secrets
    return secrets.token_urlsafe(9)   # 12-char URL-safe string


# ---------------------------------------------------------------------------
# Game lifecycle
# ---------------------------------------------------------------------------


def _resume_if_restored(room_id: str, blob: dict, my_seat: int) -> list[int]:
    """First player back after a server restart: clocks move on by the downtime
    (services/game_restore.py). Returns the human seats still away."""
    from services import game_restore
    if not game_restore.is_restored(blob):
        return []
    away = game_restore.resume_1v1(blob, time.time(), my_seat)
    # Pages drop events numbered below the last one they saw: start above it.
    _room_seqs[room_id] = max(_room_seqs.get(room_id, 0), int(time.time() * 1000))
    logger.info("[restore] room %.8s resumed  seat=%s  away=%s", room_id, my_seat, away)
    return away


def _came_back(blob: dict, player: dict) -> None:
    """The player's page rejoined: if it had dropped mid-game, count the reconnect."""
    gone = player.pop("gone_at", None)
    if gone and blob.get("status") in ("active", "round_over"):
        conn_health.seat_back(blob, time.time() - float(gone))


@socketio.on("game_join")
def on_game_join(data: dict):
    data = data if isinstance(data, dict) else {}
    room_id = _rid(data.get("room_id")) or session.get("solo_room_id")
    if not room_id:
        emit("error", {"code": "start_new_game"})
        return

    refresh = getattr(app.game_store, "refresh", None)
    # A newer copy saved by another instance (a deploy) wins over memory's.
    blob = refresh(room_id) if refresh else app.game_store.get(room_id)
    if _held(room_id):
        return
    if blob is None:
        emit("error", {"code": "start_new_game"})
        return

    is_mp = (blob.get("mode") == "1v1")
    guest_id = session.get("guest_id", "")
    if is_mp and _sanctioned("play"):
        return

    if _was_replaced(blob, guest_id):
        emit("you_were_replaced", {
            "code": "replaced_by_bot",
        })
        return

    my_seat = _room_seat(blob, room_id)
    if my_seat is None:
        emit("error", {"code": "not_in_room"})
        logger.warning(
            "[socket] game_join rejected  room=%.8s  guest=%.8s  reason=guest-not-in-room",
            room_id,
            guest_id,
        )
        return

    # Update connection bookkeeping.
    _sid_to_room[request.sid]  = room_id
    _sid_to_seat[request.sid]  = my_seat
    _room_to_sids.setdefault(room_id, {})[my_seat] = request.sid

    join_room(room_id)

    logger.info(
        "[socket] game_join  room=%.8s  mode=%s  seat=%s",
        room_id, blob.get("mode"), my_seat,
    )

    # ── Multiplayer ────────────────────────────────────────────────────────
    if is_mp:
        # Update only this player's presence in the latest blob snapshot.
        # This avoids clobbering another worker's concurrent join write.
        with app.game_store.room_lock(room_id):
            latest_blob = app.game_store.get(room_id) or blob
            old_sid = None
            for p in latest_blob.get("players", []):
                if p.get("guest_id") == guest_id:
                    old_sid = p.get("sid")
                    p["connected"] = True
                    p["sid"] = request.sid
                    p.pop("disc_at", None)          # back within the grace: the table stays open
                    _came_back(latest_blob, p)
                    break
            away = _resume_if_restored(room_id, latest_blob, my_seat)
            app.game_store.set(room_id, latest_blob)
        for seat in away:
            _start_away(room_id, seat, lambda p, s=seat: p.get("seat") == s and not p.get("connected"))
        if latest_blob.get("round_wait"):
            ensure_round_wait(room_id)
        if old_sid and old_sid != request.sid:
            # Same player, another tab: this one takes over and the old one
            # stops receiving the game (its page offers "Play here").
            socketio.emit("session_moved", {"room_id": room_id}, to=old_sid)
            leave_room(room_id, sid=old_sid)
            if _sid_to_room.get(old_sid) == room_id:
                _sid_to_room[old_sid] = None
            logger.info("[socket] session moved  room=%.8s  seat=%s", room_id, my_seat)

        # Re-fetch (in case another worker modified it between our read and write).
        blob = app.game_store.get(room_id)

        all_present   = len(blob.get("players", [])) == 2
        all_connected = all(p.get("connected", False) for p in blob.get("players", []))

        if blob.get("status") in IN_GAME_STATUSES:
            # ── In-time reconnect: player returns within the 30-second window ─
            disc = blob.get("disconnect") or {}
            if disc.get("guest_id") == guest_id and disc.get("seat") == my_seat:
                # Clear the disconnect record and cancel the pending timeout.
                blob.pop("disconnect", None)
                for p in blob.get("players", []):
                    if p.get("guest_id") == guest_id:
                        p["connected"] = True
                        p["sid"]       = request.sid
                        break
                app.game_store.set(room_id, blob)
                _disconnect_tasks.pop(room_id, None)   # signal task to bail
                _restart_turn_clock(room_id)
                blob = app.game_store.get(room_id) or blob

                reconnect_name = ""
                for p in blob.get("players", []):
                    if p.get("guest_id") == guest_id:
                        reconnect_name = p.get("display_name", "Player")
                        break
                socketio.emit(
                    "player_reconnected",
                    {
                        "seat":         my_seat,
                        "display_name": reconnect_name,
                        "seq":          _next_seq(room_id),
                    },
                    to=room_id,
                )

            # A finished match is already rendered by the page, and a snapshot of
            # it makes the client reload (and rejoin) forever.
            if blob.get("status") == "match_over":
                return

            if blob.get("turn"):
                ensure_turn_watch(room_id)

            # Send the game state (both normal reconnect and mid-timeout rejoin).
            try:
                manager = GameManager.load(room_id, app.game_store)
                vd = manager.view_data(viewer_seat=my_seat)
                vd["seq"] = _room_seqs.get(room_id, 0)
                emit("state_snapshot", vd)
            except RoomNotFoundError:
                emit("error", {"code": "no_active_game"})
            return

        if blob.get("status") == "starting":
            # Countdown is already in progress — send a fast-forward match_starting
            # (countdown=0) to this client so it skips straight to the game reveal.
            emit(
                "match_starting",
                {
                    "room_id":      room_id,
                    "countdown":    0,
                    "player_names": [p.get("display_name", "?") for p in blob.get("players", [])],
                },
            )
            return

        if all_present and all_connected:
            # Both players just connected — kick off countdown + game creation.
            socketio.start_background_task(_start_mp_game, room_id, app.game_store)
        elif all_present:
            # Two players in the blob but one isn't connected via socket yet.
            # Tell the joining player to keep waiting; game will auto-start when
            # the other player's socket also fires game_join.
            emit(
                "waiting_state",
                {
                    "players": blob.get("players", []),
                    "status": "waiting",
                    "room_id": room_id,
                },
            )
        else:
            # Still waiting for the second player to claim a seat.
            emit(
                "waiting_state",
                {
                    "players": blob.get("players", []),
                    "status": "waiting",
                    "room_id": room_id,
                },
            )
        return

    # ── Solo (legacy index.html path) ──────────────────────────────────────
    # Also handles Phase-8 bot rooms created via /api/rooms/create-bot and
    # served via /play/{room_id}.  When the room is still "waiting" we start
    # the game immediately (no countdown needed for vs-bot).
    with app.game_store.room_lock(room_id):
        blob = app.game_store.get(room_id) or blob
        for p in blob.get("players", []):
            if p.get("seat") == my_seat and not p.get("is_bot"):
                p["connected"] = True
                p["sid"] = request.sid
                _came_back(blob, p)
                break
        _resume_if_restored(room_id, blob, my_seat)
        app.game_store.set(room_id, blob)

    if blob.get("status") == "waiting" and blob.get("mode") == "solo":
        # Auto-start the bot game now.
        socketio.start_background_task(_start_bot_game, room_id, app.game_store)
        return
    if blob.get("status") == "match_over":  # rendered by the page (see the 1v1 note)
        return

    try:
        manager = GameManager.load(room_id, app.game_store)
    except RoomNotFoundError:
        emit("error", {"code": "start_new_game"})
        return

    vd = manager.view_data()
    vd["seq"] = _room_seqs.get(room_id, 0)
    emit("state_snapshot", vd)

    if manager.phase == GamePhase.BOT_MOVING:
        socketio.start_background_task(solo_bot_pipeline, room_id, app.game_store)


# ---------------------------------------------------------------------------
# Player actions
# ---------------------------------------------------------------------------


@socketio.on("play_card")
def on_play_card(data: dict):
    """A tapped card.  The return value is the page's acknowledgement:
    {"ok": True} once the move is taken (or was already taken: a resent
    action id), else {"ok": False, "code": ...}; "retry": True means the move
    was not looked at (this instance is stopping) and should be sent again
    after the reconnect, with the same action id."""
    data = data if isinstance(data, dict) else {}
    if _too_fast():
        return {"ok": False, "code": "rate_limited"}
    if _draining():
        return {"ok": False, "code": "server_restarting", "retry": True}
    room_id = _rid(data.get("room_id")) or session.get("solo_room_id")
    if not room_id:
        emit("error", {"code": "room_not_found"})
        return {"ok": False, "code": "room_not_found"}

    if _held(room_id):
        return {"ok": False, "code": "server_restarting", "retry": True}

    played_raw   = data.get("card")
    captures_raw = data.get("captures") or []

    with app.game_store.room_lock(room_id):
        if _given_away(room_id):
            emit("room_handoff", {"room_id": room_id, "retry_ms": HANDOFF_RETRY_MS})
            return {"ok": False, "code": "server_restarting", "retry": True}
        blob, acting_seat = _authorize(room_id)
        if acting_seat is None:
            return {"ok": False, "code": "not_in_room"}
        if blob.get("mode") == "1v1" and _sanctioned("play"):
            return {"ok": False, "code": "banned"}
        if _seen_action(room_id, blob, data):
            return {"ok": True, "repeat": True}
        code = _play_card_locked(room_id, acting_seat, played_raw, captures_raw, data)
        if code is None:
            _remember_action(room_id, data)
    return {"ok": code is None, "code": code} if code else {"ok": True}


def _play_card_locked(room_id: str, acting_seat: int, played_raw, captures_raw,
                      data: dict | None = None) -> str | None:
    """Apply a tapped card (under the room lock).  None if taken, else why not."""
    try:
        manager = GameManager.load(room_id, app.game_store)
    except RoomNotFoundError:
        emit("error", {"code": "room_not_found"})
        return "room_not_found"

    if not manager.state:
        emit("error", {"code": "no_active_game"})
        return "no_active_game"

    if _stale_turn(manager, data or {}):
        conn_health.move_rejected("stale_turn")
        logger.info("[socket] stale play ignored  room=%.8s  seat=%s", room_id, acting_seat)
        _resync(manager, room_id, acting_seat)
        return "stale_turn"

    # ------------------------------------------------------------------
    # Convert card-data payloads → hand / table indices
    # ------------------------------------------------------------------
    try:
        played_card  = card_from_data(played_raw)
        player       = manager.state.players[acting_seat]
        hand_index   = player.hand.index(played_card)

        table_indices: list[int] = []
        for cap_raw in captures_raw:
            cap_card = card_from_data(cap_raw)
            for i, tc in enumerate(manager.state.table_cards):
                if tc == cap_card and i not in table_indices:
                    table_indices.append(i)
                    break
        if not isinstance(captures_raw, list) or len(table_indices) != len(captures_raw):
            raise ValueError("capture not on the table")
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        # Usually a card that already left the hand (a repeat or late tap):
        # say so plainly and show the real state.  Details stay in the log.
        logger.info("[socket] play rejected  room=%.8s  seat=%s  %s", room_id, acting_seat, exc)
        conn_health.move_rejected("not_possible")
        emit("error", {"code": "move_not_possible"})
        _resync(manager, room_id, acting_seat)
        return "move_not_possible"

    if not _perform_play(manager, room_id, acting_seat, hand_index, table_indices):
        why = ("not_your_turn" if manager.state and manager.state.current_player != acting_seat
               else "not_possible")
        conn_health.move_rejected(why)
        _resync(manager, room_id, acting_seat)
        return "not_your_turn" if why == "not_your_turn" else "move_not_possible"
    return None


def _perform_play(
    manager: GameManager,
    room_id: str,
    acting_seat: int,
    hand_index: int,
    table_indices: list[int],
    *,
    timed_out: bool = False,
) -> bool:
    """Apply one move and send its events.  False if the move was rejected."""
    is_mp = (manager.mode == "1v1")
    played_card = manager.state.players[acting_seat].hand[hand_index]

    # ------------------------------------------------------------------
    # Capture pre-move state for delta events
    # ------------------------------------------------------------------
    pre_chk         = manager.state.players[acting_seat].chkobbas
    played_card_str = card_to_str(played_card)
    captured_strs   = [
        card_to_str(manager.state.table_cards[i]) for i in table_indices
    ]
    is_raw_capture = len(table_indices) > 0
    sweeps_table = is_raw_capture and len(table_indices) == len(manager.state.table_cards)

    # ------------------------------------------------------------------
    # Execute the move (saves to store internally)
    # ------------------------------------------------------------------
    success = manager._apply_selected_move(hand_index, table_indices, seat=acting_seat)
    if not success:
        return False

    is_chkobba = manager.state.players[acting_seat].chkobbas > pre_chk

    if timed_out:
        # Sent first, so the idle player's page can set up the same animation
        # it runs for a tapped card.
        socketio.emit(
            "turn_timeout",
            {
                "kind":       "play",
                "seat":       acting_seat,
                "card":       played_card_str,
                "captured":   captured_strs,
                "is_chkobba": sweeps_table,
                "seq":        _next_seq(room_id),
            },
            to=room_id,
        )

    move_info = _make_move_info(
        played_card_str=played_card_str,
        captured_strs=captured_strs,
        is_capture=is_raw_capture,
        is_chkobba=is_chkobba,
        captured_count=len(manager.state.players[acting_seat].captured_cards),
        chkobbas=manager.state.players[acting_seat].chkobbas,
        next_seat=manager.state.current_player if manager.state else 0,
    )

    if is_mp:
        vd0 = manager.view_data(viewer_seat=0)
        vd1 = manager.view_data(viewer_seat=1)
        private_views: dict | None = {0: vd0, 1: vd1}
        broadcast_vd = vd0
        socketio.start_background_task(
            _bg_human_play,
            room_id,
            acting_seat,
            move_info,
            broadcast_vd,
            app.game_store,
            private_views,
        )
    else:
        broadcast_vd = manager.view_data()
        broadcast_vd["seq"] = _next_seq(room_id)
        # Immediate ack (same timing as /api/play); deltas run in background.
        _emit_immediate_solo_ack(room_id, broadcast_vd)
        socketio.start_background_task(
            _bg_human_play,
            room_id,
            acting_seat,
            move_info,
            broadcast_vd,
            app.game_store,
            None,
            skip_final_snapshot=True,
        )
    return True


# ---------------------------------------------------------------------------
# Turn clock (1v1)
# ---------------------------------------------------------------------------


def ensure_turn_watch(room_id: str) -> None:
    """Make sure one background task is watching this room's turn deadline."""
    if room_id in _turn_watchers:
        return
    _turn_watchers.add(room_id)
    socketio.start_background_task(_watch_turns, room_id, app.game_store)


def _watch_turns(room_id: str, store) -> None:
    try:
        while True:
            turn = (store.get(room_id) or {}).get("turn")
            if not turn:
                break
            wait = turn["deadline"] - time.time()
            if wait > 0:
                socketio.sleep(min(wait, 0.5))
                continue
            try:
                _expire_turn(room_id, store, turn["key"])
            except Exception:
                logger.exception("[turn] could not act for idle player  room=%.8s", room_id)
                _drop_turn(room_id, store)
            socketio.sleep(0.5)
    finally:
        _turn_watchers.discard(room_id)
    # A save may have started a new turn while this task was winding down.
    if (store.get(room_id) or {}).get("turn"):
        ensure_turn_watch(room_id)


def _drop_turn(room_id: str, store) -> None:
    with store.room_lock(room_id):
        blob = store.get(room_id)
        if blob and blob.pop("turn", None):
            store.set(room_id, blob)


def _expire_turn(room_id: str, store, key: str) -> None:
    """Time is up: make the cut choice or play a card for the idle player."""
    with store.room_lock(room_id):
        turn = (store.get(room_id) or {}).get("turn")
        if not turn or turn["key"] != key or turn["deadline"] > time.time():
            return  # they moved just in time
        manager = GameManager.load(room_id, store)
        if manager.mode != "1v1" or manager.state is None:
            blob = store.get(room_id)
            blob.pop("turn", None)
            store.set(room_id, blob)
            return
        seat = turn["seat"]
        logger.info("[turn] time up  room=%.8s  seat=%s", room_id, seat)

        if manager.phase == GamePhase.CUT_DECISION:
            cut = manager.state.deck[manager.opening_cut_index]
            if not manager.commit_opening_cut_choice(cut.value >= 6, acting_seat=seat):
                raise RuntimeError("automatic cut choice rejected")
            socketio.emit(
                "turn_timeout",
                {"kind": "cut", "seat": seat, "seq": _next_seq(room_id)},
                to=room_id,
            )
            _emit_private_snapshots(
                room_id, {s: manager.view_data(viewer_seat=s) for s in (0, 1)}
            )
            return

        move = timeout_move(manager.state)
        hand_index = manager.state.players[seat].hand.index(move.played_card)
        table_indices = [manager.state.table_cards.index(c) for c in move.captured_cards]
        if not _perform_play(manager, room_id, seat, hand_index, table_indices, timed_out=True):
            raise RuntimeError("automatic move rejected")


def _restart_turn_clock(room_id: str) -> None:
    """After a reconnect: give the current turn a fresh clock and show both players."""
    with app.game_store.room_lock(room_id):
        try:
            manager = GameManager.load(room_id, app.game_store)
        except RoomNotFoundError:
            return
        if manager.mode != "1v1" or manager.state is None:
            return
        manager.save()
    blob = app.game_store.get(room_id)
    for seat in (0, 1):
        sid = _seat_to_sid(room_id, seat, blob)
        if sid:
            socketio.emit("turn_timer", {"turn": manager.turn_view(seat, blob)}, to=sid)


@socketio.on("quick_chat")
def on_quick_chat(data: dict):
    """A preset phrase or emoji from one 1v1 player to the table."""
    data = data if isinstance(data, dict) else {}
    room_id = _rid(data.get("room_id"))
    item = str(data.get("id", ""))
    if item not in QUICK_CHAT_EMOJIS and item not in QUICK_CHAT_PHRASES:
        return
    if _sanctioned("react"):
        return
    blob, seat = _authorize(room_id)
    if seat is None or blob.get("mode") != "1v1":
        return
    # At the table, and on the waiting screen once both players are there.
    waiting_together = blob.get("status") in ("waiting", "starting") and len(blob.get("players") or []) > 1
    if blob.get("status") not in IN_GAME_STATUSES and not waiting_together:
        return
    now = time.monotonic()
    if now - _quick_chat_sent.get((room_id, seat), float("-inf")) < QUICK_CHAT_COOLDOWN_S:
        return
    _quick_chat_sent[(room_id, seat)] = now
    # No "seq": a reaction must never make the client drop a game event.
    # Not to a player who blocked the sender (services/blocks.py).
    socketio.emit("quick_chat", {"seat": seat, "id": item}, to=room_id,
                  skip_sid=_sids_blocking(room_id, blob, session.get("guest_id", "")) or None)


@socketio.on("cut_choice")
def on_cut_choice(data: dict):
    """Opening round: cutter chooses keep (Path A) or discard to table (Path B)."""
    data = data if isinstance(data, dict) else {}
    if _too_fast() or _draining():
        return
    room_id = _rid(data.get("room_id")) or session.get("solo_room_id")
    if not room_id:
        emit("error", {"code": "room_not_found"})
        return

    if _held(room_id):
        return

    keep_raw = str(data.get("keep", "")).strip().lower()
    if keep_raw in ("1", "true", "yes", "keep"):
        keep_cut = True
    elif keep_raw in ("0", "false", "no", "discard", "table"):
        keep_cut = False
    else:
        emit("error", {"code": "invalid_cut_choice"})
        return

    with app.game_store.room_lock(room_id):
        blob, acting_seat = _authorize(room_id)
        if acting_seat is None or _seen_action(room_id, blob, data):
            return
        try:
            manager = GameManager.load(room_id, app.game_store)
        except RoomNotFoundError:
            emit("error", {"code": "room_not_found"})
            return

        if _stale_turn(manager, data):
            _resync(manager, room_id, acting_seat)
            return

        if not manager.commit_opening_cut_choice(keep_cut, acting_seat=acting_seat):
            vd = manager.view_data(viewer_seat=acting_seat)
            vd["seq"] = _room_seqs.get(room_id, 0)
            emit("state_snapshot", vd)
            emit("error", {"code": "invalid_cut_choice"})
            return
        _remember_action(room_id, data)

    if manager.mode == "1v1":
        vd0 = manager.view_data(viewer_seat=0)
        vd1 = manager.view_data(viewer_seat=1)
        _emit_private_snapshots(room_id, {0: vd0, 1: vd1})
    else:
        vd = manager.view_data()
        vd["seq"] = _next_seq(room_id)
        emit("state_snapshot", vd)


@socketio.on("request_resync")
def on_request_resync(data: dict):
    data = data if isinstance(data, dict) else {}
    if _too_fast():
        return
    room_id = _rid(data.get("room_id")) or session.get("solo_room_id")
    if not room_id:
        return

    _blob, my_seat = _authorize(room_id)
    if my_seat is None:
        return
    try:
        manager = GameManager.load(room_id, app.game_store)
    except RoomNotFoundError:
        return

    vd = manager.view_data(viewer_seat=my_seat)
    vd["seq"] = _room_seqs.get(room_id, 0)
    emit("state_snapshot", vd)
    logger.info("[socket] resync  room=%.8s  seat=%s", room_id, my_seat)


@socketio.on("request_next_round")
def on_request_next_round(data: dict):
    """Client requests the next round after round_over (multiplayer or solo bot)."""
    data = data if isinstance(data, dict) else {}
    if _too_fast() or _draining():
        return
    room_id = _rid(data.get("room_id")) or _sid_to_room.get(request.sid)
    if not room_id or _held(room_id):
        return

    with app.game_store.room_lock(room_id):
        _blob, seat = _authorize(room_id)
        if seat is None:
            return
        try:
            manager = GameManager.load(room_id, app.game_store)
        except RoomNotFoundError:
            emit("error", {"code": "room_not_found"})
            return
        if manager.phase != GamePhase.ROUND_OVER:
            if manager.phase in (GamePhase.CUT_DECISION, GamePhase.PLAYING_HUMAN):
                # A late "Next round": the round already started (both were
                # ready, or the wait ran out).  Nothing to say.
                return
            emit("error", {"code": "round_not_over"})
            return
        if manager.mode == "1v1" and not mark_round_ready(manager, room_id, seat):
            return  # waiting for the other player
        manager.next_round()

    broadcast_round_start(manager)
    logger.info("[socket] next_round  room=%.8s  mode=%s", room_id, manager.mode)


def mark_round_ready(manager: GameManager, room_id: str, seat: int) -> bool:
    """Record that *seat* pressed "Next round" (call under the room lock).

    Returns True when both seats are ready, so the caller starts the round.
    Otherwise tells both pages who is ready and returns False.  A seat a bot
    took over counts as ready.
    """
    store = app.game_store
    blob = store.get(room_id) or {}
    rw = blob.get("round_wait") or {}
    ready = set(rw.get("ready") or []) | {seat}
    if manager.bot_replacement_seat is not None:
        ready.add(manager.bot_replacement_seat)
    if ready >= {0, 1}:
        return True
    if rw:
        rw["ready"] = sorted(ready)
        blob["round_wait"] = rw
        store.set(room_id, blob)
    socketio.emit("round_ready", {"ready": sorted(ready)}, to=room_id)
    return False


def ensure_round_wait(room_id: str) -> None:
    """One background task per room starts the next round if the pages never do."""
    if room_id in _round_watchers:
        return
    _round_watchers.add(room_id)
    socketio.start_background_task(_watch_round_wait, room_id, app.game_store)


def _watch_round_wait(room_id: str, store) -> None:
    try:
        while True:
            rw = (store.get(room_id) or {}).get("round_wait")
            if not rw:
                return
            wait = rw["deadline"] - time.time()
            if wait > 0:
                socketio.sleep(min(wait, 0.5))
                continue
            manager = None
            try:
                with store.room_lock(room_id):
                    blob = store.get(room_id) or {}
                    cur = blob.get("round_wait")
                    if not cur or cur.get("key") != rw.get("key"):
                        continue        # replaced meanwhile: look again
                    m = GameManager.load(room_id, store)
                    if m.phase == GamePhase.ROUND_OVER and len(m.round_history) == rw["key"]:
                        logger.info("[round] wait over, next round  room=%.8s", room_id)
                        m.next_round()
                        manager = m
                    else:
                        blob.pop("round_wait", None)
                        store.set(room_id, blob)
            except RoomNotFoundError:
                return
            except Exception:
                logger.exception("[round] could not start the next round  room=%.8s", room_id)
                return
            if manager is not None:
                broadcast_round_start(manager)
            socketio.sleep(0.5)
    finally:
        _round_watchers.discard(room_id)


def broadcast_round_start(manager: GameManager) -> None:
    """Push a freshly started round to everyone connected to the room."""
    room_id = manager.room_id
    if manager.mode == "1v1":
        _emit_private_snapshots(
            room_id, {seat: manager.view_data(viewer_seat=seat) for seat in (0, 1)}
        )
    else:
        vd = manager.view_data()
        vd["seq"] = _next_seq(room_id)
        socketio.emit("state_snapshot", vd, to=room_id)

    if manager.phase == GamePhase.BOT_MOVING:
        from ui.app import schedule_solo_bot_pipeline

        schedule_solo_bot_pipeline(room_id)


# ---------------------------------------------------------------------------
# Background task helpers
# ---------------------------------------------------------------------------


def _record_match_result(room_id: str, view_data: dict, *, was_forfeit: bool) -> None:
    """Persist the completed match to mp_matches.  Best-effort — never raises."""
    try:
        blob = app.game_store.get(room_id)
        if blob is None or blob.get("mode") != "1v1":
            return
        players_raw = blob.get("players", [])
        mode        = blob.get("mode", "1v1")
        scores      = view_data.get("match_scores") or [0, 0]
        winner_seat = view_data.get("match_winner")  # None = draw

        winner_guest_id: str | None = None
        if winner_seat is not None and len(players_raw) > winner_seat:
            winner_guest_id = players_raw[winner_seat].get("guest_id")

        players_for_db = [
            {
                "guest_id":    p.get("guest_id", ""),
                "display_name": p.get("display_name", "?"),
                "seat":        p.get("seat", i),
            }
            for i, p in enumerate(players_raw)
        ]
        _later(record_match,
            room_id=room_id,
            mode=mode,
            players=players_for_db,
            scores=list(scores),
            winner_guest_id=winner_guest_id,
            was_forfeit=was_forfeit,
        )
        logger.info("[match] recorded  room=%.8s  winner=%s  forfeit=%s",
                    room_id, winner_guest_id, was_forfeit)
    except Exception as exc:
        logger.warning("[match] record_match failed  room=%.8s: %s", room_id, exc)


def _make_move_info(
    *,
    played_card_str: str,
    captured_strs: list[str],
    is_capture: bool,
    is_chkobba: bool,
    captured_count: int,
    chkobbas: int,
    next_seat: int,
) -> dict:
    return {
        "played_card":    played_card_str,
        "captured":       captured_strs,
        "is_capture":     is_capture,
        "is_chkobba":     is_chkobba,
        "captured_count": captured_count,
        "chkobbas":       chkobbas,
        "next_seat":      next_seat,
    }


def _emit_private_snapshots(room_id: str, private_views: dict) -> None:
    """Send a state_snapshot privately to each connected seat in a 1v1 room."""
    blob = app.game_store.get(room_id)
    seq = _next_seq(room_id)   # one update, one number: each seat sees the same seq
    for seat_idx, vd in private_views.items():
        sid = _seat_to_sid(room_id, seat_idx, blob)
        if sid:
            out = dict(vd)
            out["seq"] = seq
            socketio.emit("state_snapshot", out, to=sid)


def _emit_state_snapshot_after_move(
    room_id: str, view_data: dict, private_views: dict | None = None
) -> None:
    """Authoritative snapshot after a play (including round/match over).

    Clients rely on ``state_snapshot`` for ``round_end_sweep`` and scores; the
    ``round_over`` / ``match_over`` delta alone is not enough.
    """
    if private_views:
        _emit_private_snapshots(room_id, private_views)
        return
    out = dict(view_data)
    out["seq"] = _next_seq(room_id)
    socketio.emit("state_snapshot", out, to=room_id)


def _emit_play_events(
    room_id: str,
    seat: int,
    move_info: dict,
    view_data: dict,
    private_views: dict | None = None,
    *,
    emit_final_snapshot: bool = True,
) -> None:
    """Emit the ordered delta-event sequence for one completed play.

    Designed to run inside a background task where socketio.sleep() is safe.
    Uses socketio.emit() (not flask_socketio.emit()) — works outside request context.

    When *private_views* is provided (multiplayer), the final state_snapshot is
    sent privately per-seat instead of broadcast.
    """
    seq1 = _next_seq(room_id)
    if move_info["is_capture"]:
        socketio.emit(
            "cards_captured",
            {
                "seat":        seat,
                "played_card": move_info["played_card"],
                "captured":    move_info["captured"],
                "is_chkobba":  move_info["is_chkobba"],
                "seq":         seq1,
            },
            to=room_id,
        )
    else:
        socketio.emit(
            "card_played",
            {
                "seat": seat,
                "card": move_info["played_card"],
                "seq":  seq1,
            },
            to=room_id,
        )

    # Gap before score/turn/snapshot — client needs time for flip + capture fly / Chkobba FX.
    if move_info["is_capture"]:
        socketio.sleep(1.0 if move_info["is_chkobba"] else 0.5)
    else:
        socketio.sleep(0.05)

    if view_data.get("match_over"):
        seq2 = _next_seq(room_id)
        _record_match_result(room_id, view_data, was_forfeit=False)
        socketio.emit(
            "match_over",
            {
                "winner_seat":  view_data.get("match_winner"),
                "final_scores": view_data.get("match_scores"),
                "seq":          seq2,
            },
            to=room_id,
        )
        _emit_state_snapshot_after_move(room_id, view_data, private_views)
        return

    if view_data.get("round_over"):
        seq2 = _next_seq(room_id)
        socketio.emit(
            "round_over",
            {
                "breakdown": view_data.get("round_breakdown", []),
                "scores":    view_data.get("match_scores"),
                "seq":       seq2,
            },
            to=room_id,
        )
        _emit_state_snapshot_after_move(room_id, view_data, private_views)
        return

    seq2 = _next_seq(room_id)
    socketio.emit(
        "score_updated",
        {
            "seat":           seat,
            "captured_count": move_info["captured_count"],
            "chkobbas":       move_info["chkobbas"],
            "seq":            seq2,
        },
        to=room_id,
    )

    seq3 = _next_seq(room_id)
    socketio.emit(
        "turn_changed",
        {"next_seat": move_info["next_seat"], "seq": seq3},
        to=room_id,
    )

    # Full state snapshot — private per-seat in multiplayer, broadcast in solo.
    # IMPORTANT: use a fresh seq so the client doesn't dedupe-delta-drop this
    # authoritative snapshot (view_data.seq was set before the delta seqs above).
    if emit_final_snapshot:
        if private_views:
            _emit_private_snapshots(room_id, private_views)
        else:
            out = dict(view_data)
            out["seq"] = _next_seq(room_id)
            socketio.emit("state_snapshot", out, to=room_id)


def _emit_immediate_solo_ack(room_id: str, view_data: dict) -> None:
    """Push post-human state right away (parity with ``POST /api/play`` JSON)."""
    out = dict(view_data)
    out["seq"] = _next_seq(room_id)
    socketio.emit("state_snapshot", out, to=room_id)


def _bg_human_play(
    room_id: str,
    seat: int,
    move_info: dict,
    view_data: dict,
    store,
    private_views: dict | None = None,
    *,
    skip_final_snapshot: bool = False,
) -> None:
    """Background task: human-play animation deltas (bot AI runs in solo_bot_pipeline)."""
    _emit_play_events(
        room_id,
        seat,
        move_info,
        view_data,
        private_views,
        emit_final_snapshot=not skip_final_snapshot,
    )


def solo_bot_pipeline(room_id: str, store) -> None:
    """Background task: compute bot move, reveal pending card, commit, emit.

    Solo only.  Scheduled from GameManager after the human move is saved so
    ``get_heuristic_move()`` never blocks ``/api/play`` or ``play_card``.
    """
    if room_id in _active_bot_pipelines:
        # The running pipeline may already be past its checks (sending the
        # last move's animation events) while the human has played again.
        # Dropping this request froze the game, so ask it to run once more.
        _bot_pipeline_rerun.add(room_id)
        return
    _active_bot_pipelines.add(room_id)
    try:
        while True:
            _bot_pipeline_rerun.discard(room_id)
            _solo_bot_pipeline_impl(room_id, store)
            if room_id not in _bot_pipeline_rerun:
                break
    finally:
        _active_bot_pipelines.discard(room_id)
        _bot_pipeline_rerun.discard(room_id)


def _solo_bot_pipeline_impl(room_id: str, store) -> None:
    try:
        manager = GameManager.load(room_id, store)
    except RoomNotFoundError:
        logger.warning("[bot_turn] room %.8s gone from store", room_id)
        return

    if manager.mode != "solo" or manager.phase != GamePhase.BOT_MOVING:
        return
    if manager.state is None or manager.state.current_player != manager.bot_id:
        return

    had_pending = manager.pending_bot_move is not None

    if not had_pending:
        is_first_move = len(manager.state.move_history) == 0
        if is_first_move:
            socketio.sleep(SOLO_OPENING_BOT_DELAY_S)
        else:
            socketio.sleep(BOT_THINKING_DELAY)

        try:
            with store.room_lock(room_id):
                manager = GameManager.load(room_id, store)
                if manager.mode != "solo" or manager.phase != GamePhase.BOT_MOVING:
                    return
                if manager.pending_bot_move is not None:
                    had_pending = True
                elif not manager.compute_bot_move():
                    return
                else:
                    manager.save()
        except RoomNotFoundError:
            logger.warning("[bot_turn] room %.8s gone during compute", room_id)
            return

    try:
        manager = GameManager.load(room_id, store)
    except RoomNotFoundError:
        return

    if not manager.pending_bot_move:
        logger.warning("[bot_turn] no pending move in room %.8s", room_id)
        return

    seq = _next_seq(room_id)
    socketio.emit("bot_thinking", {"seat": manager.bot_id, "seq": seq}, to=room_id)
    socketio.sleep(0.15)

    vd_pending = manager.view_data()
    vd_pending["seq"] = _next_seq(room_id)
    socketio.emit("state_snapshot", vd_pending, to=room_id)

    # Opening bot lead: wait for client deal + flip (server cannot know when deal ends).
    is_opening_bot_play = manager.state and len(manager.state.move_history) == 0
    if is_opening_bot_play:
        socketio.sleep(max(SOLO_OPENING_POST_PENDING_S, 2.0))
    else:
        socketio.sleep(bot_reply_pause())

    # HTTP-only solo: client commits via POST /api/bot_move after animations.
    if not _solo_room_has_live_socket(room_id, store):
        return

    try:
        with store.room_lock(room_id):
            manager = GameManager.load(room_id, store)
            if not manager.pending_bot_move:
                return

            bot_move = manager.pending_bot_move
            pre_chk = manager.state.players[manager.bot_id].chkobbas
            played_card_str = card_to_str(bot_move.played_card)
            captured_strs = [card_to_str(c) for c in bot_move.captured_cards]

            manager.commit_bot_move()

            is_chkobba = manager.state.players[manager.bot_id].chkobbas > pre_chk
            vd = manager.view_data()
            move_info = _make_move_info(
                played_card_str=played_card_str,
                captured_strs=captured_strs,
                is_capture=bot_move.is_capture,
                is_chkobba=is_chkobba,
                captured_count=len(manager.state.players[manager.bot_id].captured_cards),
                chkobbas=manager.state.players[manager.bot_id].chkobbas,
                next_seat=manager.state.current_player if manager.state else 0,
            )
    except RoomNotFoundError:
        logger.warning("[bot_turn] room %.8s gone before commit", room_id)
        return

    socketio.sleep(0.3)
    _emit_play_events(room_id, manager.bot_id, move_info, vd)


def _reconnect_timeout(room_id: str, seat: int, guest_id: str, store) -> None:
    """Background task: wait for the reconnect window (services/reconnect.py:
    30 s random, 90 s friends) then give the seat to the computer.

    The deadline is the room's (``blob["disconnect"]["deadline"]``, moved on
    by the downtime after a restart).  If the player reconnects before it,
    ``_disconnect_tasks[room_id]`` is cleared and this task bails out.
    """
    from datetime import datetime
    blob = store.get(room_id) or {}
    try:
        deadline = datetime.fromisoformat((blob.get("disconnect") or {}).get("deadline") or "").timestamp()
    except (TypeError, ValueError):
        deadline = time.time() + reconnect.window(blob)
    left = deadline - time.time()
    slept = 0.0
    while slept < left and time.time() < deadline:
        step = min(1.0, left - slept)
        socketio.sleep(step)
        slept += step
        if _disconnect_tasks.get(room_id) != guest_id:
            logger.info("[disc] player %.8s reconnected before timeout  room=%.8s", guest_id, room_id)
            return

    # Final check before replacing.
    if _disconnect_tasks.get(room_id) != guest_id:
        return

    with store.room_lock(room_id):
        blob = store.get(room_id)
        if blob is None or blob.get("status") not in ("active", "round_over"):
            _disconnect_tasks.pop(room_id, None)
            return

        disc = blob.get("disconnect") or {}
        if disc.get("guest_id") != guest_id or disc.get("seat") != seat:
            # Disconnect record was already cleared (reconnect happened between checks).
            _disconnect_tasks.pop(room_id, None)
            return
        if not _may_forfeit(room_id, store):
            # Handed (or being handed) to another instance: the player may be
            # waiting there; the new owner's clocks run from the handoff.
            _disconnect_tasks.pop(room_id, None)
            logger.info("[disc] room %.8s is being handed over: no forfeit here", room_id)
            return

        # ── Replace the disconnected seat with the bot engine ──────────────
        disc_name = ""
        for p in blob.get("players", []):
            if p.get("seat") == seat:
                disc_name = p.get("display_name") or ""
                break

        # Clear the disconnect record BEFORE loading the manager so save()
        # doesn't re-copy it via the "preserve extra keys" logic.
        blob.pop("disconnect", None)
        conn_health.bot_took_seat(blob)
        store.set(room_id, blob)
        _disconnect_tasks.pop(room_id, None)

        try:
            manager = GameManager.load(room_id, store)
            manager.record_abandon(seat)     # stats: loss for the leaver, win for the other
            manager.replace_with_bot(seat)   # sets mode=solo, queues bot move if needed
        except Exception as exc:
            logger.exception("[disc] replace_with_bot failed  room=%.8s: %s", room_id, exc)
            return

    socketio.emit(
        "player_replaced_with_bot",
        {
            "seat":         seat,
            "display_name": disc_name,
            "bot_name":     BOT_DEFAULT_NAME,
            "bot_avatar_url": _bot_avatar_url(BOT_DEFAULT_NAME),
            "seq":          _next_seq(room_id),
        },
        to=room_id,
    )

    if manager.phase == GamePhase.BOT_MOVING:
        from ui.app import schedule_solo_bot_pipeline

        schedule_solo_bot_pipeline(room_id)

    logger.info("[disc] seat %d replaced with bot  room=%.8s", seat, room_id)


def _start_bot_game(room_id: str, store) -> None:
    """Start a solo-vs-bot game immediately (Phase 8 — /play/{room_id} bot path).

    No countdown, no waiting — creates the game and sends the state snapshot.
    """
    socketio.sleep(0.15)

    blob = store.get(room_id)
    if blob is None or blob.get("status") != "waiting":
        # Already started or gone.
        if blob and blob.get("status") == "active":
            # Send snapshot to the rejoining client.
            sid = _seat_to_sid(room_id, 0, blob)
            if sid:
                try:
                    manager = GameManager.load(room_id, store)
                    vd = manager.view_data()
                    vd["seq"] = _room_seqs.get(room_id, 0)
                    socketio.emit("state_snapshot", vd, to=sid)
                    if manager.phase == GamePhase.BOT_MOVING:
                        socketio.start_background_task(solo_bot_pipeline, room_id, store)
                except RoomNotFoundError:
                    pass
        return

    target_score = blob.get("target_score_mp", 11)
    try:
        manager = GameManager.create(room_id, target_score, store)
    except Exception as exc:
        logger.exception("[bot_game] failed to create game  room=%.8s: %s", room_id, exc)
        return

    sid = _seat_to_sid(room_id, 0, blob)
    if sid:
        vd = manager.view_data()
        vd["seq"] = _room_seqs.get(room_id, 0)
        socketio.emit("state_snapshot", vd, to=sid)

    if manager.phase == GamePhase.BOT_MOVING:
        socketio.start_background_task(solo_bot_pipeline, room_id, store)

    logger.info("[bot_game] started  room=%.8s  target=%d", room_id, target_score)


def _start_mp_game(room_id: str, store) -> None:
    """Background task — called when both players are connected to a 1v1 room.

    Sequence:
      1. Verify two players are present and room is still *waiting*.
      2. Mark blob status → "starting"; broadcast ``match_starting`` countdown.
      3. Sleep for the countdown duration so animations can play on clients.
      4. Re-check the blob (guard against cancellation during countdown).
      5. Create the game with a random first seat.
      6. Send private ``state_snapshot`` to each player's socket.
      7. Broadcast ``turn_changed`` so clients know who acts first.
    """
    socketio.sleep(0.25)  # small pause for UI to settle after second player joins

    blob = store.get(room_id)
    if blob is None:
        return
    if len(blob.get("players", [])) < 2:
        return
    # Guard against duplicate task invocations.
    if blob.get("status") in ("active", "starting", "round_over", "match_over"):
        return

    # ── Mark as "starting" before broadcasting so concurrent tasks bail out ──
    blob["status"] = "starting"
    store.set(room_id, blob)

    countdown_secs = 3
    socketio.emit(
        "match_starting",
        {
            "room_id": room_id,
            "countdown": countdown_secs,
            "player_names": [p.get("display_name", "?") for p in blob.get("players", [])],
        },
        to=room_id,
    )

    # Wait for the client countdown to finish (add a small buffer).
    socketio.sleep(countdown_secs + 0.15)

    # Re-fetch: the room may have been cancelled during the countdown.
    blob = store.get(room_id)
    if blob is None or blob.get("status") != "starting":
        logger.info("[mp] game cancelled or status changed during countdown  room=%.8s", room_id)
        return

    if _ensure_blob_player_avatars(blob):
        store.set(room_id, blob)

    # ── Pick a random first player ──
    first_seat = deal_rng().randint(0, 1)
    target_score = blob.get("target_score_mp", 11)

    try:
        manager = GameManager.create_mp(room_id, target_score, store, starting_seat=first_seat)
    except Exception as exc:
        logger.exception("[mp] failed to start game in room %.8s: %s", room_id, exc)
        return

    # ── Send private state snapshots (each player sees their own hand) ──
    blob = store.get(room_id) or blob
    for seat_idx in (0, 1):
        sid = _seat_to_sid(room_id, seat_idx, blob)
        if sid:
            vd = manager.view_data(viewer_seat=seat_idx)
            vd["seq"] = _room_seqs.get(room_id, 0)
            socketio.emit("state_snapshot", vd, to=sid)

    # ── Broadcast whose turn it is ──
    socketio.sleep(0.1)
    socketio.emit(
        "turn_changed",
        {"next_seat": first_seat, "seq": _next_seq(room_id)},
        to=room_id,
    )

    logger.info(
        "[mp] game started  room=%.8s  target=%d  first_seat=%d  players=%s",
        room_id,
        target_score,
        first_seat,
        [p.get("display_name") for p in blob.get("players", [])],
    )
