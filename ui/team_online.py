"""Online 2v2: friends rooms, matchmaking and the server-run four-seat match.

Imported at the bottom of ui/app.py, after ui/sockets.py.

Rooms
-----
One store blob per room (``mode == "2v2"``), separate from 1v1 rooms:

    kind     "friends" (a private room with a host and a link) or
             "online"  (matchmaking; listed in the lobby while seats are open)
    status   waiting -> active <-> round_over -> match_over -> (waiting | active)
    seats    four entries, None when empty. Teams are opposite seats:
             0 & 2 against 1 & 3. Any seat can be a person or a bot.
    game     the match (TeamGame's stored dict): engine state, scores, table slots.

The server decides everything: moves, the turn clock, bots, scores, stats.
Each person gets their own view: their hand, and only a card count for the
three others (``view_for``). Seats in a view are relative to the viewer:
0 = you (bottom), 1 = left, 2 = partner (top), 3 = right, so the page
always draws the same table.

Time
----
``tick(room_id, now)`` does whatever is due: a bot's move, a move for a
player whose 12 s ran out, a disconnected player's seat going to a bot, the
next round, the rematch decision, the "fill with bots?" offer. A background
task calls it a few times a second (``ensure_driver``); tests call it with
their own clock.
"""
from __future__ import annotations

import logging
import os
import secrets
import time
from datetime import datetime, timezone

from flask import jsonify, render_template, request, session, url_for
from flask_socketio import emit, join_room

from engine.game_state import Card, Rank, Suit
from engine.heuristic_bot import get_greedy_move
from services import computer_move
from engine.utils import card_to_str
from ui.app import (
    _later,
    BOT_DIFFICULTIES,
    BOT_NAMES,
    CHKOBBA_PAUSE_SECONDS,
    HAYA_PAUSE_SECONDS,
    MP_TARGET_SCORES,
    QUICK_CHAT_EMOJIS,
    QUICK_CHAT_PHRASES,
    TeamGame,
    _bot_avatar_url,
    _ensure_guest_session,
    _guest_profile_kwargs,
    _json_csrf_ok,
    _merge_template_ctx,
    _move_to_indices,
    _player_presence_fields,
    _remember_target,
    _safe_int,
    rate_limited,
    _tslot_populate,
    _tslot_view,
    app,
    avatar_color,
    online_target,
    socketio,
    timeout_move,
)
from engine.game_state import create_team_initial_state, deal_rng

logger = logging.getLogger(__name__)

# ── Timing (seconds) ─────────────────────────────────────────────────────────
TURN_SECONDS = 12            # each player's turn
TURN_GRACE = 1.0             # network slack after the clock shows 0
# The reconnect window (30 s online, 90 s friends): services/reconnect.py.
DISCONNECT_NOTICE_AFTER = 3  # a page reload is not announced as a disconnect
BOT_OFFER_AFTER = int(os.environ.get("CHKOBBA_BOT_OFFER_AFTER", "20"))        # online: "Fill empty seats with bots?"
GHOST_SECONDS = 15           # online, before the start: a closed page frees its seat
WAITING_MAX = 600            # online: a table nobody filled in 10 minutes closes
BOT_THINK = 0.9              # a bot's pause before it plays
NEXT_ROUND_BACKSTOP = 15     # the next round starts even if a page never answers
REMATCH_SECONDS = 30         # time to answer "Play again?"
START_PAUSE = 1.5            # pages reload into the table
# How long pages take to show a move (the clock and bots wait for it).
_PLAY_ANIM, _CAPTURE_ANIM, _DEAL_ANIM, _OPEN_DEAL_ANIM = 1.4, 2.0, 2.2, 2.6

ROOM_TTL = 7200
GAME_TTL = 86400
REPLACEMENT_DIFFICULTY = "medium"
QUICK_COOLDOWN = 2.5
HAYA = Card(Suit.DENARI, Rank.SEVEN)

_sid_room: dict[str, str] = {}               # socket -> 2v2 room it joined
_drivers: set[str] = set()                   # rooms with a running tick loop
_quick_sent: dict[tuple[str, int], float] = {}


# ═══════════════════════════════════════════════════════════════════════════
# Room helpers
# ═══════════════════════════════════════════════════════════════════════════

def _store():
    return app.game_store


def _now() -> float:
    return time.time()


def reconnect_window(blob: dict) -> int:
    from services import reconnect
    return reconnect.window(blob)


def load_room(room_id: str | None) -> dict | None:
    blob = _store().get(room_id) if room_id else None
    return blob if blob and blob.get("mode") == "2v2" else None


def _save(blob: dict) -> None:
    ttl = ROOM_TTL if blob.get("status") == "waiting" else GAME_TTL
    blob["last_action_at"] = datetime.now(timezone.utc).isoformat()
    _store().set(blob["room_id"], blob, ttl_seconds=ttl)


def seat_of(blob: dict, guest_id: str | None) -> int | None:
    """The seat this person holds (bots and leavers hold none)."""
    if not guest_id:
        return None
    for i, s in enumerate(blob.get("seats") or []):
        if s and not s.get("is_bot") and s.get("guest_id") == guest_id:
            return i
    return None


def _humans(blob: dict) -> list[int]:
    return [i for i, s in enumerate(blob["seats"]) if s and not s.get("is_bot")]


def _human_seat(guest_id: str, name: str) -> dict:
    return {"guest_id": guest_id, "name": name, "is_bot": False, "connected": False,
            "sid": None, "joined_ts": _now(), **_player_presence_fields(guest_id)}


def _bot_seat(blob: dict, difficulty: str, replaced: str | None = None) -> dict:
    used = {s.get("name") for s in blob["seats"] if s}
    name = next((n for n in BOT_NAMES if n not in used), BOT_NAMES[0])
    seat = {"guest_id": "bot", "name": name, "is_bot": True,
            "difficulty": difficulty if difficulty in BOT_DIFFICULTIES else "medium",
            "connected": True, "sid": None, "avatar_url": _bot_avatar_url(name)}
    if replaced:
        seat["replaced"] = replaced
    return seat


def _next_seq(blob: dict) -> int:
    blob["seq"] = int(blob.get("seq") or 0) + 1
    return blob["seq"]


def new_room(kind: str, guest_id: str, name: str, target: int) -> dict:
    room_id = secrets.token_urlsafe(9)
    blob = {
        "room_id": room_id, "mode": "2v2", "kind": kind,
        "visibility": "public" if kind == "online" else "private",
        "status": "waiting", "host": guest_id if kind == "friends" else "",
        "target": target if target in MP_TARGET_SCORES else 11,
        "created_ts": _now(), "created_at": datetime.now(timezone.utc).isoformat(),
        "seats": [_human_seat(guest_id, name), None, None, None],
        "game": None, "match_no": 0, "seq": 0,
    }
    _save(blob)
    return blob


# ═══════════════════════════════════════════════════════════════════════════
# Views (per viewer: never another person's hand)
# ═══════════════════════════════════════════════════════════════════════════

def _seat_public(blob: dict, abs_seat: int, viewer: int | None, now: float) -> dict:
    s = blob["seats"][abs_seat]
    if not s:
        return {"abs": abs_seat, "empty": True}
    name = s.get("name") or "?"
    # In a match a dropped socket shows only once it is announced (after
    # DISCONNECT_NOTICE_AFTER s): a page reload is not "away".
    in_match = blob.get("status") != "waiting"
    connected = bool(s.get("connected")) or bool(s.get("is_bot")) or (in_match and not s.get("disc_announced"))
    out = {
        "abs": abs_seat, "empty": False, "name": name,
        "initial": name[:1].upper(), "color": avatar_color(s.get("guest_id") or name),
        "avatar_url": s.get("avatar_url"), "is_bot": bool(s.get("is_bot")),
        "level": None if s.get("is_bot") else s.get("level"), "founder": bool(s.get("founder")),
        "difficulty": s.get("difficulty") if s.get("is_bot") else None,
        "connected": connected,
        "is_me": viewer is not None and abs_seat == viewer,
        "is_host": bool(blob.get("host")) and s.get("guest_id") == blob.get("host"),
        "guest_id": None if s.get("is_bot") else s.get("guest_id"),
        "replaced": bool(s.get("replaced")),
    }
    if s.get("disc_announced") and s.get("disc_at"):
        out["disc_left"] = max(0, round(s["disc_at"] + reconnect_window(blob) - now))
    return out


def room_view(blob: dict, viewer: int | None, now: float | None = None) -> dict:
    """The waiting room as *viewer* sees it (None: a visitor who has not joined)."""
    now = now or _now()
    base = viewer if viewer is not None else 0
    seats = [_seat_public(blob, (base + k) % 4, viewer, now) for k in range(4)]
    filled = sum(1 for s in blob["seats"] if s)
    host = blob.get("host")
    me = blob["seats"][viewer] if viewer is not None else None
    return {
        "room_id": blob["room_id"], "kind": blob["kind"], "status": blob["status"],
        "target": blob.get("target", 11), "seated": viewer is not None,
        "is_host": bool(host) and bool(me) and me.get("guest_id") == host,
        "seats": seats, "filled": filled, "full": filled == 4,
        "humans": len(_humans(blob)),
        "waited": int(now - (blob.get("created_ts") or now)),
        "offer_bots": bool(blob.get("offer_bots")) and blob["status"] == "waiting",
        "seq": blob.get("seq", 0),
    }


def _game(blob: dict) -> TeamGame | None:
    data = blob.get("game")
    return TeamGame.from_blob(blob["room_id"], data) if data else None


def _put_game(blob: dict, g: TeamGame) -> None:
    blob["game"] = g._blob()


def _rel(seat: int, viewer: int) -> int:
    return (seat - viewer) % 4


def _rel_action(action: dict | None, viewer: int) -> dict | None:
    if not action:
        return None
    return {**action, "seat": _rel(action["seat"], viewer)}


def _turn_view(blob: dict, viewer: int, now: float) -> dict | None:
    clock = blob.get("clock")
    if not clock or blob.get("status") != "active":
        return None
    seat = blob["seats"][clock["seat"]]
    if not seat or seat.get("is_bot"):
        return None
    return {"seat": _rel(clock["seat"], viewer), "mine": clock["seat"] == viewer,
            "remaining": round(max(0.0, clock["deadline"] - now), 1),
            # The deadline itself, in server time (epoch ms): pages count down
            # to it with their clock offset (js/server-clock.js).
            "deadline_ms": int(round(clock["deadline"] * 1000)),
            "total": TURN_SECONDS, "key": clock["key"],
            "paused": bool(seat.get("disc_announced"))}


def view_for(blob: dict, viewer: int, now: float | None = None) -> dict:
    """Everything the table page of *viewer* (an absolute seat) may know."""
    now = now or _now()
    g = _game(blob)
    v: dict = {"online": True, "room": room_view(blob, viewer, now),
               "status": blob["status"], "seq": blob.get("seq", 0)}
    if g is None or g.state is None:
        v["active"] = False
        return v
    st = g.state
    mine = viewer % 2

    def pair(x):
        return [x[mine], x[1 - mine]]

    team_cap, team_chk = [0, 0], [0, 0]
    for p in st.players:
        team_cap[p.player_id % 2] += len(p.captured_cards)
        team_chk[p.player_id % 2] += p.chkobbas
    playing = blob["status"] == "active" and not g.round_over and not g.match_over
    your_turn = playing and st.current_player == viewer
    capture_map: dict = {}
    if your_turn:
        for move in st.legal_moves():
            hi, ti = _move_to_indices(st, move, viewer)
            capture_map.setdefault(hi, []).append({"table_indices": ti, "is_capture": move.is_capture})
    breakdown = []
    if g.round_over:
        for row in g._team_breakdown():
            us, them = (row["us"], row["them"]) if mine == 0 else (row["them"], row["us"])
            label = dict(row["label"])
            if mine == 1 and label.get("params"):
                params = dict(label["params"])
                params["a"], params["b"] = params.get("b"), params.get("a")
                label["params"] = params
            breakdown.append({"label": label, "us": us, "them": them})
    rematch = blob.get("rematch") or {}
    answers = rematch.get("answers") or {}
    v.update({
        "active": True,
        "hand": [card_to_str(c) for c in st.players[viewer].hand],
        "table_slots": _tslot_view(g.table_slots, st.table_cards),
        "counts": {str(_rel(s, viewer)): len(st.players[s].hand) for s in range(4) if s != viewer},
        "team_captured": pair(team_cap), "team_chkobbas": pair(team_chk),
        "deck": len(st.deck),
        "your_turn": your_turn,
        "current_seat": _rel(st.current_player, viewer),
        "moves_played": g.moves_played,
        "capture_map": capture_map,
        "last_action": _rel_action(g.last_action, viewer),
        "match_scores": pair(g.match_scores), "target": g.target,
        "round_over": g.round_over,
        "round_points": pair(g.round_points_last) if g.round_points_last else None,
        "round_breakdown": breakdown,
        "match_over": g.match_over,
        "match_winner": None if g.match_winner is None else (0 if g.match_winner == mine else 1),
        # The results screen's highlights: this player's Chkobbas and 7aya in the match.
        "my_match_feats": (g.match_feats[viewer] if viewer < len(g.match_feats) else None) if g.match_over else None,
        "seats": v["room"]["seats"],
        "turn": _turn_view(blob, viewer, now),
        "round_ready": sorted(_rel(s, viewer) for s in (blob.get("round_ready") or [])),
        "rematch": {
            "me": answers.get(str(viewer)),
            "accepted": [_rel(int(s), viewer) for s, a in answers.items() if a],
            "secs": max(0, round(rematch.get("deadline", now) - now)) if rematch else 0,
        } if g.match_over else None,
        "moves": [_rel_action(m, viewer) for m in (blob.get("moves") or [])],
        "names": {str(k): v["room"]["seats"][k].get("name", "") for k in range(4)},
    })
    return v


# ═══════════════════════════════════════════════════════════════════════════
# Sending
# ═══════════════════════════════════════════════════════════════════════════

def _to_seats(blob: dict, event: str, make, skip: int | None = None) -> None:
    """One private message per connected person: make(seat) -> payload."""
    for i in _humans(blob):
        s = blob["seats"][i]
        if i == skip or not s.get("sid"):
            continue
        socketio.emit(event, make(i), to=s["sid"])


def push_state(blob: dict, now: float | None = None) -> None:
    seq = _next_seq(blob)
    now = now or _now()
    _to_seats(blob, "t_state", lambda i: {"view": view_for(blob, i, now), "seq": seq})


def push_room(blob: dict, now: float | None = None) -> None:
    """The waiting room changed: everyone seated, and visitors of the link."""
    seq = _next_seq(blob)
    now = now or _now()
    _to_seats(blob, "t_room", lambda i: {"room": room_view(blob, i, now), "seq": seq})
    socketio.emit("t_room", {"room": room_view(blob, None, now), "seq": seq},
                  to=f"tw:{blob['room_id']}")


def _notice(blob: dict, kind: str, seat: int, name: str, **extra) -> None:
    _to_seats(blob, "t_notice", lambda i: {"kind": kind, "seat": _rel(seat, i), "name": name, **extra},
              skip=seat)


# ═══════════════════════════════════════════════════════════════════════════
# The match
# ═══════════════════════════════════════════════════════════════════════════

def _anim_seconds(ev: dict | None) -> float:
    """How long the pages take to show this move before the next one may start."""
    if ev is None:
        return 0.0
    s = _CAPTURE_ANIM if ev["captured"] else _PLAY_ANIM
    if ev["chkobba"]:
        s += CHKOBBA_PAUSE_SECONDS          # the clock waits during celebrations
    elif ev.get("haya"):
        s += HAYA_PAUSE_SECONDS
    if ev["dealt"]:
        s += _DEAL_ANIM
    return s


def _start_clock(blob: dict, g: TeamGame, ready_at: float) -> None:
    seat = g.state.current_player
    blob["clock"] = {"seat": seat, "ready_at": ready_at,
                     "deadline": ready_at + TURN_SECONDS, "key": secrets.token_hex(4)}


def _snapshot_lineup(blob: dict) -> None:
    """Who sat where when the match began (the stats rule reads it)."""
    blob["orig"] = [{"guest_id": s.get("guest_id"), "is_bot": bool(s.get("is_bot")),
                     "name": s.get("name")} for s in blob["seats"]]
    blob["left"] = {}


def start_match(blob: dict, now: float, *, shuffle: bool = False) -> None:
    """All four seats are filled: deal the first round (call under the room lock)."""
    if shuffle:
        deal_rng().shuffle(blob["seats"])
    blob["match_no"] = int(blob.get("match_no") or 0) + 1
    _snapshot_lineup(blob)
    g = TeamGame(blob["room_id"])
    g.target = blob.get("target", 11)
    g.opener = deal_rng().randrange(4)
    g.state = create_team_initial_state(opener=g.opener)
    g.table_slots = _tslot_populate(list(g.state.table_cards))
    g.started_at = now
    _put_game(blob, g)
    blob.update(status="active", offer_bots=False, moves=[], round_ready=[])
    blob.pop("rematch", None)
    _start_clock(blob, g, now + START_PAUSE + _OPEN_DEAL_ANIM)
    logger.info("[2v2] match %d started  room=%.8s", blob["match_no"], blob["room_id"])


def _apply(blob: dict, g: TeamGame, move, now: float, *, timed_out: bool = False) -> None:
    """Apply one move for the current seat, then tell everyone (call under the lock)."""
    st = g.state
    seat = st.current_player
    ev = g._apply_and_event(move)
    ev["haya"] = bool(move.is_capture and (move.played_card == HAYA or HAYA in move.captured_cards))
    ev["timed_out"] = timed_out
    ev["name"] = (blob["seats"][seat] or {}).get("name", "")
    moves = (blob.get("moves") or []) + [dict(g.last_action, name=ev["name"])]
    blob["moves"] = moves[-2:]
    ready = now + _anim_seconds(ev)
    if g.match_over:
        blob["status"] = "match_over"
        blob.pop("clock", None)
        _record_results(blob, g, now)
        from services import conn_health
        conn_health.game_over(blob)
        blob["rematch"] = {"answers": {}, "deadline": ready + REMATCH_SECONDS}
    elif g.round_over:
        blob["status"] = "round_over"
        blob.pop("clock", None)
        blob["round_ready"] = []
        blob["round_deadline"] = ready + NEXT_ROUND_BACKSTOP
    else:
        _start_clock(blob, g, ready)
    _put_game(blob, g)
    seq = _next_seq(blob)
    _save(blob)

    def make(i):
        rel = {
            **ev, "seat": _rel(seat, i),
            "your_hand": [card_to_str(c) for c in st.players[i].hand],
            "counts": {str(_rel(s, i)): len(st.players[s].hand) for s in range(4) if s != i},
            "last_action": _rel_action(ev["last_action"], i),
        }
        return {"event": rel, "view": view_for(blob, i, now), "seq": seq}
    _to_seats(blob, "t_event", make)


def play(blob: dict, seat: int, hand_index: int, table_indices: list[int], key: str | None,
         now: float) -> str | None:
    """A person's move. Returns an error code, or None when it was played."""
    if blob["status"] != "active":
        return "no_active_game"
    g = _game(blob)
    st = g.state if g else None
    if st is None or g.round_over or g.match_over:
        return "no_active_game"
    if st.current_player != seat:
        return "not_your_turn"
    clock = blob.get("clock") or {}
    if key is not None and clock.get("key") != key:
        return "stale_turn"
    hand = st.players[seat].hand
    if not (0 <= hand_index < len(hand)):
        return "invalid_hand_selection"
    try:
        want = sorted(str(st.table_cards[i]) for i in table_indices)
    except (IndexError, TypeError):
        return "invalid_table_selection"
    chosen = hand[hand_index]
    for m in st.legal_moves():
        if m.played_card == chosen and sorted(map(str, m.captured_cards)) == want:
            _apply(blob, g, m, now)
            return None
    return "illegal_move"


def _bot_move(state, difficulty: str):
    try:
        # Off the event loop, with a time cap (services/computer_move.py).
        return computer_move.choose(state, difficulty, where="2v2 online", fallback=get_greedy_move)
    except Exception:
        logger.exception("[2v2] PIMC failed; greedy fallback")
        return get_greedy_move(state)


def _next_round(blob: dict, g: TeamGame, now: float) -> None:
    g.opener = (g.opener + 1) % 4
    g.round_over = False
    g.round_points_last = None
    g.last_played_card = g.last_played_by = g.last_action = None
    g.moves_played = 0
    g.state = create_team_initial_state(opener=g.opener)
    g.table_slots = _tslot_populate(list(g.state.table_cards))
    _put_game(blob, g)
    blob.update(status="active", round_ready=[], moves=[])
    blob.pop("round_deadline", None)
    _start_clock(blob, g, now + _OPEN_DEAL_ANIM)
    seq = _next_seq(blob)
    _save(blob)
    _to_seats(blob, "t_round", lambda i: {"view": view_for(blob, i, now), "seq": seq})


def ready_next_round(blob: dict, seat: int, now: float) -> None:
    """*seat* pressed "Next round"; the round starts once every connected person has."""
    if blob["status"] != "round_over":
        return
    ready = set(blob.get("round_ready") or []) | {seat}
    blob["round_ready"] = sorted(ready)
    waiting = [i for i in _humans(blob) if blob["seats"][i].get("connected") and i not in ready]
    if not waiting:
        _next_round(blob, _game(blob), now)
        return
    _save(blob)
    push_state(blob, now)


# ── Stats ────────────────────────────────────────────────────────────────────

def counts_online(blob: dict, seat: int) -> bool:
    """The stats rule: online only when both opponents were people when the match began."""
    orig = blob.get("orig") or []
    opps = [(seat + 1) % 4, (seat + 3) % 4]
    return len(orig) == 4 and all(not orig[o]["is_bot"] for o in opps)


def _record(blob: dict, g: TeamGame, seat: int, guest_id: str, result: str, now: float, *,
            abandoned: bool = False, partner_left: bool = False, forfeit_win: bool = False) -> None:
    from services.stats import record_game
    team = seat % 2
    orig = blob.get("orig") or []
    opp_seats = ((seat + 1) % 4, (seat + 3) % 4) if len(orig) == 4 else ()
    opponents = [orig[o]["name"] for o in opp_seats]
    _later(record_game, guest_id, match_key=f"t2:{blob['room_id']}:{blob.get('match_no', 1)}", mode="2v2",
                category="online" if counts_online(blob, seat) else "bot",
                opponents=opponents, opponent_bots=[bool(orig[o]["is_bot"]) for o in opp_seats],
                my_score=g.match_scores[team], opp_score=g.match_scores[1 - team],
                result=result, duration_s=int(now - g.started_at) if g.started_at else None,
                abandoned=abandoned, partner_left=partner_left, forfeit_win=forfeit_win,
                feats=g.match_feats[seat] if seat < len(g.match_feats) else None,
                ranked=blob.get("kind") == "online" and counts_online(blob, seat),
                opp_ids=[orig[o].get("guest_id") or "" for o in opp_seats],
                friends=blob.get("kind") == "friends" and counts_online(blob, seat))


def _record_results(blob: dict, g: TeamGame, now: float) -> None:
    left = blob.get("left") or {}
    for seat in _humans(blob):
        team = seat % 2
        result = "W" if g.match_winner == team else "L"
        _record(blob, g, seat, blob["seats"][seat]["guest_id"], result, now,
                partner_left=str((seat + 2) % 4) in left)


# ── Leaving and disconnects ──────────────────────────────────────────────────

def replace_with_bot(blob: dict, seat: int, now: float, reason: str) -> None:
    """A person left a match: a bot plays their seat to the end; they lose by forfeit."""
    s = blob["seats"][seat]
    if not s or s.get("is_bot"):
        return
    g = _game(blob)
    if g is not None and not g.match_over:
        _record(blob, g, seat, s["guest_id"], "L", now, abandoned=True)
    blob.setdefault("left", {})[str(seat)] = s["guest_id"]
    name = s.get("name", "")
    if s.get("sid"):
        _sid_room.pop(s["sid"], None)
    blob["seats"][seat] = _bot_seat(blob, REPLACEMENT_DIFFICULTY, replaced=s["guest_id"])
    if blob.get("status") in ("active", "round_over"):
        from services import conn_health
        conn_health.bot_took_seat(blob)
    clock = blob.get("clock")
    if clock and clock["seat"] == seat:
        clock["ready_at"] = max(clock["ready_at"], now)
    rr = set(blob.get("round_ready") or [])
    if blob["status"] == "round_over":
        blob["round_ready"] = sorted(rr - {seat})
    _save(blob)
    _notice(blob, "replaced", seat, name, reason=reason, bot=blob["seats"][seat]["name"])
    push_state(blob, now)
    logger.info("[2v2] seat %d -> bot (%s)  room=%.8s", seat, reason, blob["room_id"])


def leave(blob: dict, guest_id: str, now: float) -> str:
    """A person leaves the room. Returns what happened: left | closed | forfeit | none."""
    seat = seat_of(blob, guest_id)
    if seat is None:
        return "none"
    status = blob["status"]
    if status == "waiting":
        if blob["kind"] == "friends" and guest_id == blob.get("host"):
            close_room(blob, "host_left")
            return "closed"
        blob["seats"][seat] = None
        if not _humans(blob):
            _store().delete(blob["room_id"])
            return "closed"
        _save(blob)
        push_room(blob, now)
        return "left"
    if status == "match_over":
        answer_rematch(blob, seat, False, now)
        return "left"
    replace_with_bot(blob, seat, now, "left")
    if not _humans(blob):
        _store().delete(blob["room_id"])
    return "forfeit"


def close_room(blob: dict, reason: str) -> None:
    blob["status"] = "closed"
    _to_seats(blob, "t_closed", lambda i: {"reason": reason})
    socketio.emit("t_closed", {"reason": reason}, to=f"tw:{blob['room_id']}")
    _store().delete(blob["room_id"])


def room_of_sid(sid: str) -> str | None:
    """The 2v2 room this socket joined, if any."""
    return _sid_room.get(sid)


def socket_gone(sid: str) -> None:
    """Called by ui/sockets.py when any socket disconnects."""
    room_id = _sid_room.pop(sid, None)
    if not room_id:
        return
    with _store().room_lock(room_id):
        blob = load_room(room_id)
        if not blob:
            return
        seat = next((i for i in _humans(blob) if blob["seats"][i].get("sid") == sid), None)
        if seat is None:
            return
        s = blob["seats"][seat]
        s["connected"] = False
        s["sid"] = None
        s["disc_at"] = _now()
        if blob["status"] in ("active", "round_over"):
            from services import conn_health
            conn_health.seat_gone(blob)
        if blob["status"] in ("active", "round_over", "match_over"):
            s["disc_announced"] = False
            _save(blob)
        else:
            _save(blob)
            push_room(blob)
    ensure_driver(room_id)


# ── Rematch ──────────────────────────────────────────────────────────────────

def answer_rematch(blob: dict, seat: int, accept: bool, now: float) -> None:
    if blob["status"] != "match_over":
        return
    rm = blob.setdefault("rematch", {"answers": {}, "deadline": now + REMATCH_SECONDS})
    rm["answers"][str(seat)] = bool(accept)
    if not accept:
        _resolve_rematch(blob, now, final=False)
        return
    if all(rm["answers"].get(str(i)) for i in _humans(blob)):
        _resolve_rematch(blob, now)
        return
    _save(blob)
    push_state(blob, now)


def _resolve_rematch(blob: dict, now: float, *, final: bool = True) -> None:
    """Everyone said yes: a new match. Someone declined: friends rooms go back
    to the room screen without them (the host can fill the seats with bots);
    online tables close. *final* (the time ran out): no answer counts as no;
    otherwise those still deciding keep their seats."""
    answers = (blob.get("rematch") or {}).get("answers") or {}
    if final:
        out = [i for i in _humans(blob) if not answers.get(str(i))]
    else:
        out = [i for i in _humans(blob) if answers.get(str(i)) is False]
    if not out:
        start_match(blob, now)
        seq = _next_seq(blob)
        _save(blob)
        _to_seats(blob, "t_round", lambda i: {"view": view_for(blob, i, now), "seq": seq})
        return
    names = [blob["seats"][i]["name"] for i in out]
    if blob["kind"] == "online" or blob.get("host") in {blob["seats"][i]["guest_id"] for i in out}:
        close_room(blob, "rematch_declined")
        return
    for i in out:
        s = blob["seats"][i]
        if s.get("sid"):
            socketio.emit("t_closed", {"reason": "you_declined"}, to=s["sid"])
            _sid_room.pop(s["sid"], None)
        blob["seats"][i] = None
    # Bots that stood in for leavers go too; the host chooses new ones.
    for i, s in enumerate(blob["seats"]):
        if s and s.get("replaced"):
            blob["seats"][i] = None
    blob.update(status="waiting", game=None, moves=[], round_ready=[])
    for k in ("rematch", "clock", "orig", "left"):
        blob.pop(k, None)
    _save(blob)
    _to_seats(blob, "t_back_to_room", lambda i: {"declined": names})
    push_room(blob, now)


# ── The clock ────────────────────────────────────────────────────────────────

def tick(room_id: str, now: float | None = None) -> bool:
    """Do whatever is due in this room. False when nothing will ever be due again."""
    now = now or _now()
    from ui.sockets import _given_away, _may_forfeit
    if _given_away(room_id):
        return True                    # another instance runs it (a deploy): nothing is due here
    with _store().room_lock(room_id):
        blob = load_room(room_id)
        if not blob:
            return False
        status = blob["status"]
        if status == "waiting":
            if blob["kind"] != "online":
                return False
            # A seat whose page closed is freed, so nobody waits for a ghost.
            ghosts = [i for i in _humans(blob) if not blob["seats"][i].get("connected")
                      and now - (blob["seats"][i].get("disc_at") or blob["seats"][i].get("joined_ts") or now)
                      >= GHOST_SECONDS]
            for i in ghosts:
                blob["seats"][i] = None
            if not _humans(blob):
                _store().delete(room_id)
                return False
            if now - blob["created_ts"] >= WAITING_MAX:
                _store().delete(room_id)
                _to_seats(blob, "t_closed", lambda i: {"reason": "expired"})
                socketio.emit("t_closed", {"reason": "expired"}, to=f"tw:{room_id}")
                logger.info("[2v2] waiting table %.8s closed after %d s", room_id, WAITING_MAX)
                return False
            changed = bool(ghosts)
            if not blob.get("offer_bots") and now - blob["created_ts"] >= BOT_OFFER_AFTER:
                blob["offer_bots"] = True
                changed = True
            if changed:
                _save(blob)
                push_room(blob, now)
            return True

        # Disconnects: announce after a moment, give the seat to a bot when the window ends.
        for i in _humans(blob):
            s = blob["seats"][i]
            if s.get("connected") or not s.get("disc_at"):
                continue
            if not s.get("disc_announced") and now - s["disc_at"] >= DISCONNECT_NOTICE_AFTER:
                s["disc_announced"] = True
                _save(blob)
                _notice(blob, "disconnected", i, s.get("name", ""), secs=reconnect_window(blob))
                push_state(blob, now)
            elif (now - s["disc_at"] >= reconnect_window(blob) and status != "match_over"
                  and _may_forfeit(room_id, _store())):
                replace_with_bot(blob, i, now, "disconnected")
                blob = load_room(room_id)
                if not blob:
                    return False
        if not _humans(blob):
            _store().delete(room_id)
            return False
        status = blob["status"]

        if status == "active":
            clock = blob.get("clock")
            g = _game(blob)
            if not clock or g is None or g.state is None:
                return True
            seat = blob["seats"][clock["seat"]]
            if now < clock["ready_at"]:
                return True
            if seat.get("is_bot"):
                if now >= clock["ready_at"] + BOT_THINK:
                    _apply(blob, g, _bot_move(g.state, seat.get("difficulty", "medium")), now)
                return True
            if seat.get("disc_announced"):
                return True     # the clock waits; a fresh one starts when they are back
            if now >= clock["deadline"] + TURN_GRACE:
                logger.info("[2v2] time up  room=%.8s  seat=%s", room_id, clock["seat"])
                _apply(blob, g, timeout_move(g.state), now, timed_out=True)
            return True

        if status == "round_over":
            ready = set(blob.get("round_ready") or [])
            waiting = [i for i in _humans(blob) if blob["seats"][i].get("connected") and i not in ready]
            if not waiting or now >= blob.get("round_deadline", now):
                _next_round(blob, _game(blob), now)
            return True

        if status == "match_over":
            if now >= (blob.get("rematch") or {}).get("deadline", now):
                _resolve_rematch(blob, now)
                return bool(load_room(room_id))
            return True
        return False


def ensure_driver(room_id: str) -> None:
    if room_id in _drivers:
        return
    _drivers.add(room_id)
    socketio.start_background_task(_drive, room_id)


def _drive(room_id: str) -> None:
    try:
        while True:
            try:
                alive = tick(room_id)
            except Exception:
                logger.exception("[2v2] tick failed  room=%.8s", room_id)
                alive = True
                socketio.sleep(1.0)
            if not alive:
                return
            socketio.sleep(0.25)
    finally:
        _drivers.discard(room_id)


# ═══════════════════════════════════════════════════════════════════════════
# Matchmaking
# ═══════════════════════════════════════════════════════════════════════════

def open_tables() -> list[dict]:
    """Online 2v2 tables still looking for players (the lobby lists them)."""
    out = []
    now = _now()
    for room_id in _store().list_active():
        blob = load_room(room_id)
        if not blob or blob["kind"] != "online" or blob["status"] != "waiting":
            continue
        if now - blob.get("created_ts", now) >= WAITING_MAX:
            continue                     # closing (see tick): never offered again
        free = sum(1 for s in blob["seats"] if not s)
        if not free:
            continue
        out.append({"room_id": room_id, "open_seats": free, "target": blob.get("target", 11),
                    "players": [s["name"] for s in blob["seats"] if s],
                    "created_ts": blob.get("created_ts", 0)})
    out.sort(key=lambda r: r["created_ts"])
    return out


def _take_seat(blob: dict, guest_id: str, name: str) -> int | None:
    seat = seat_of(blob, guest_id)
    if seat is not None:
        return seat
    order = (2, 1, 3, 0) if blob["kind"] == "friends" else (0, 1, 2, 3)
    for i in order:
        if blob["seats"][i] is None:
            blob["seats"][i] = _human_seat(guest_id, name)
            return i
    return None


def join(blob: dict, guest_id: str, name: str, now: float) -> tuple[int | None, str | None]:
    """Take a free seat (call under the lock). Four people at an online table start it."""
    if blob["status"] != "waiting":
        seat = seat_of(blob, guest_id)
        return (seat, None) if seat is not None else (None, "game_started")
    seat = _take_seat(blob, guest_id, name)
    if seat is None:
        return None, "room_full"
    if blob["kind"] == "online" and len(_humans(blob)) == 4:
        start_match(blob, now, shuffle=True)        # random teams
        _save(blob)
        _to_seats(blob, "t_started", lambda i: {"room_id": blob["room_id"]})
        ensure_driver(blob["room_id"])
        return seat_of(blob, guest_id), None
    _save(blob)
    push_room(blob, now)
    return seat, None


def fill_with_bots(blob: dict, difficulty: str, now: float) -> None:
    for i in range(4):
        if blob["seats"][i] is None:
            blob["seats"][i] = _bot_seat(blob, difficulty)


def _start_now(blob: dict, now: float, shuffle: bool) -> None:
    start_match(blob, now, shuffle=shuffle)
    _save(blob)
    _to_seats(blob, "t_started", lambda i: {"room_id": blob["room_id"]})
    socketio.emit("t_started", {"room_id": blob["room_id"]}, to=f"tw:{blob['room_id']}")
    ensure_driver(blob["room_id"])


# ═══════════════════════════════════════════════════════════════════════════
# HTTP
# ═══════════════════════════════════════════════════════════════════════════

def _me() -> tuple[str, str]:
    return session.get("guest_id", ""), session.get("display_name", "Guest")


def _bad_csrf():
    return jsonify({"error": "invalid_csrf"}), 403


@app.route("/api/t/create", methods=["POST"])
@rate_limited("room_create")
def api_t_create():
    """Play with friends, 2v2: a private room with a link to share."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return _bad_csrf()
    gid, name = _me()
    blob = new_room("friends", gid, name, _safe_int(data.get("target_score"), 11))
    _remember_target(gid, "friends_target", blob["target"])
    return jsonify({"room_id": blob["room_id"], "url": url_for("team_room", room_id=blob["room_id"])})


@app.route("/api/t/quickmatch", methods=["POST"])
@rate_limited("matchmaking")
def api_t_quickmatch():
    """Play online, 2v2: sit at the oldest table looking for players, or open one."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return _bad_csrf()
    gid, name = _me()
    now = _now()
    from services import blocks
    for t in open_tables():
        with _store().room_lock(t["room_id"]):
            blob = load_room(t["room_id"])
            if not blob or blob["status"] != "waiting":
                continue
            # Not a table with someone either player blocked (services/blocks.py).
            if any(blocks.either(gid, blob["seats"][i].get("guest_id")) for i in _humans(blob)):
                continue
            seat, err = join(blob, gid, name, now)
            if err is None:
                return jsonify({"room_id": blob["room_id"], "url": url_for("team_room", room_id=blob["room_id"])})
    blob = new_room("online", gid, name, online_target())
    ensure_driver(blob["room_id"])
    return jsonify({"room_id": blob["room_id"], "url": url_for("team_room", room_id=blob["room_id"])})


def lobby_rows(viewer_id: str) -> list[dict]:
    """Rows for the lobby list (app.lobby_tables): same fields as a 1v1 table."""
    rows = []
    now = _now()
    for t in open_tables():
        blob = load_room(t["room_id"])
        if not blob:
            continue
        humans = [blob["seats"][i] for i in _humans(blob)]
        host = humans[0] if humans else {}
        gid = host.get("guest_id", "")
        rows.append({
            "room_id": t["room_id"], "mode": "2v2", "target": blob.get("target", 11),
            "host_id": gid, "host_name": host.get("name") or "?",
            "host_avatar_url": host.get("avatar_url"), "host_color": avatar_color(gid or "?"),
            "seats_taken": 4 - t["open_seats"], "seats_total": 4,
            "waited_s": max(0, int(now - blob.get("created_ts", now))),
            "mine": seat_of(blob, viewer_id) is not None,
            "_members": [s.get("guest_id", "") for s in humans],
            "url": f"/t/{t['room_id']}",
        })
    return rows


@app.route("/api/t/public", methods=["POST"])
@rate_limited("room_create")
def api_t_public():
    """Create a table (lobby), 2v2: open to anyone, at the online target
    (2v2 matchmaking fills these tables too)."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return _bad_csrf()
    gid, name = _me()
    blob = new_room("online", gid, name, online_target())
    ensure_driver(blob["room_id"])
    socketio.emit("lobby_update", {"action": "refresh"}, to="lobby")
    from ui.app import lobby_changed
    lobby_changed()
    return jsonify({"room_id": blob["room_id"], "url": url_for("team_room", room_id=blob["room_id"])})


@app.route("/api/t/open")
def api_t_open():
    return jsonify({"tables": open_tables()})


@app.route("/api/t/<room_id>/join", methods=["POST"])
def api_t_join(room_id: str):
    _ensure_guest_session()
    if not _json_csrf_ok(request.get_json(force=True, silent=True) or {}):
        return _bad_csrf()
    gid, name = _me()
    with _store().room_lock(room_id):
        blob = load_room(room_id)
        if not blob:
            return jsonify({"error": "room_not_found"}), 404
        seat, err = join(blob, gid, name, _now())
    if err:
        return jsonify({"error": err}), 403 if err == "room_full" else 400
    return jsonify({"ok": True, "seat": seat})


@app.route("/api/t/<room_id>/seat", methods=["POST"])
def api_t_seat(room_id: str):
    """Host only, before the start: swap two seats, add a bot, remove a bot."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return _bad_csrf()
    gid, _name = _me()
    action = data.get("action")
    with _store().room_lock(room_id):
        blob = load_room(room_id)
        if not blob:
            return jsonify({"error": "room_not_found"}), 404
        if blob["kind"] != "friends" or blob.get("host") != gid:
            return jsonify({"error": "host_only"}), 403
        if blob["status"] != "waiting":
            return jsonify({"error": "game_started"}), 400
        try:
            if action == "swap":
                a, b = int(data["a"]), int(data["b"])
                if not (0 <= a < 4 and 0 <= b < 4) or a == b:
                    raise ValueError
                blob["seats"][a], blob["seats"][b] = blob["seats"][b], blob["seats"][a]
            elif action == "bot":
                i = int(data["seat"])
                if blob["seats"][i] is not None:
                    return jsonify({"error": "seat_taken"}), 400
                blob["seats"][i] = _bot_seat(blob, str(data.get("difficulty", "medium")))
            elif action == "remove_bot":
                i = int(data["seat"])
                if not (blob["seats"][i] or {}).get("is_bot"):
                    return jsonify({"error": "not_a_bot"}), 400
                blob["seats"][i] = None
            else:
                raise ValueError
        except (KeyError, ValueError, TypeError, IndexError):
            return jsonify({"error": "bad_request"}), 400
        _save(blob)
        push_room(blob)
    return jsonify({"ok": True})


@app.route("/api/t/<room_id>/start", methods=["POST"])
def api_t_start(room_id: str):
    _ensure_guest_session()
    if not _json_csrf_ok(request.get_json(force=True, silent=True) or {}):
        return _bad_csrf()
    gid, _name = _me()
    with _store().room_lock(room_id):
        blob = load_room(room_id)
        if not blob:
            return jsonify({"error": "room_not_found"}), 404
        if blob["kind"] != "friends" or blob.get("host") != gid:
            return jsonify({"error": "host_only"}), 403
        if blob["status"] != "waiting":
            return jsonify({"error": "game_started"}), 400
        if any(s is None for s in blob["seats"]):
            return jsonify({"error": "seats_empty"}), 400
        _start_now(blob, _now(), shuffle=False)
    return jsonify({"ok": True})


@app.route("/api/t/<room_id>/fill_bots", methods=["POST"])
def api_t_fill_bots(room_id: str):
    """Online table after the wait: anyone seated may fill the empty seats with bots."""
    _ensure_guest_session()
    if not _json_csrf_ok(request.get_json(force=True, silent=True) or {}):
        return _bad_csrf()
    gid, _name = _me()
    with _store().room_lock(room_id):
        blob = load_room(room_id)
        if not blob or seat_of(blob, gid) is None:
            return jsonify({"error": "not_in_room"}), 403
        if blob["kind"] != "online" or blob["status"] != "waiting" or not blob.get("offer_bots"):
            return jsonify({"error": "not_offered"}), 400
        fill_with_bots(blob, "medium", _now())
        _start_now(blob, _now(), shuffle=True)
    return jsonify({"ok": True})


@app.route("/api/t/<room_id>/leave", methods=["POST"])
def api_t_leave(room_id: str):
    _ensure_guest_session()
    if not _json_csrf_ok(request.get_json(force=True, silent=True) or {}):
        return _bad_csrf()
    gid, _name = _me()
    with _store().room_lock(room_id):
        blob = load_room(room_id)
        what = leave(blob, gid, _now()) if blob else "none"
    return jsonify({"ok": True, "result": what, "redirect": url_for("index")})


@app.route("/t/<room_id>")
def team_room(room_id: str):
    """The 2v2 room: the seats before the start, then the table."""
    _ensure_guest_session()
    gid = session.get("guest_id", "")
    blob = load_room(room_id)
    seat = seat_of(blob, gid) if blob else None
    gone = None
    if blob is None:
        gone = "room_not_found"
    elif seat is None and blob["status"] != "waiting":
        left = blob.get("left") or {}
        gone = "replaced_by_bot" if gid in left.values() else "game_started"
    view = None
    if blob is not None and not gone:
        view = view_for(blob, seat) if seat is not None else {"online": True, "active": False,
                                                              "room": room_view(blob, None),
                                                              "status": blob["status"]}
    in_game = bool(view and view.get("active") and not view.get("match_over"))
    from services.public_url import invite_url as invite_link
    invite_url = invite_link(url_for("team_room", room_id=room_id), request.host_url)
    return render_template(
        "team_online.html",
        **_merge_template_ctx(
            {"tview": view, "gone": gone, "room_id": room_id, "invite_url": invite_url,
             "turn_seconds": TURN_SECONDS, "bot_offer_after": BOT_OFFER_AFTER,
             "game_active": in_game, "match_over": bool(view and view.get("match_over"))},
            _guest_profile_kwargs(in_game=in_game),
        ),
    )


# ═══════════════════════════════════════════════════════════════════════════
# Sockets
# ═══════════════════════════════════════════════════════════════════════════

def _socket_seat(data) -> tuple[dict | None, int | None, str | None]:
    data = data if isinstance(data, dict) else {}
    room_id = data.get("room_id")
    if not isinstance(room_id, str) or not 0 < len(room_id) <= 64:
        return None, None, None
    blob = load_room(room_id)
    if not blob:
        return None, None, room_id
    return blob, seat_of(blob, session.get("guest_id")), room_id


@socketio.on("t_join")
def on_t_join(data):
    """A 2v2 page connected: seated people get their view, visitors the room."""
    rid = (data or {}).get("room_id") if isinstance(data, dict) else None
    if isinstance(rid, str) and 0 < len(rid) <= 64 and hasattr(_store(), "refresh"):
        _store().refresh(rid)        # a newer copy saved by another instance (a deploy)
        from ui.sockets import _held
        if _held(rid):
            return                   # still held by the old instance: the page asks again
    blob, seat, room_id = _socket_seat(data)
    if not room_id:
        return
    from ui.sockets import _sanctioned
    if _sanctioned("play"):
        return
    if blob is None:
        emit("t_closed", {"reason": "room_not_found"})
        return
    if seat is None:
        gid = session.get("guest_id")
        if gid and gid in (blob.get("left") or {}).values():
            emit("t_closed", {"reason": "replaced_by_bot"})
            return
        join_room(f"tw:{room_id}")
        emit("t_room", {"room": room_view(blob, None), "seq": blob.get("seq", 0)})
        return
    now = _now()
    with _store().room_lock(room_id):
        blob = load_room(room_id)
        if not blob or seat_of(blob, session.get("guest_id")) != seat:
            return
        s = blob["seats"][seat]
        old_sid = s.get("sid")
        from services import game_restore
        if game_restore.is_restored(blob):
            # First one back after a server restart: clocks move on by the downtime.
            away = game_restore.resume_2v2(blob, now, seat, DISCONNECT_NOTICE_AFTER)
            logger.info("[restore] 2v2 room %.8s resumed  seat=%s  away=%s", room_id, seat, away)
        was_announced = bool(s.get("disc_announced"))
        if s.get("disc_at") and blob["status"] in ("active", "round_over") and not game_restore.is_restored(blob):
            from services import conn_health
            conn_health.seat_back(blob, now - float(s["disc_at"]))
        s.update(connected=True, sid=request.sid)
        s.pop("disc_at", None)
        s.pop("disc_announced", None)
        clock = blob.get("clock")
        if clock and clock["seat"] == seat and "held" in clock:
            # Back after a server restart: the time the turn had left.
            clock["deadline"] = max(now, clock.get("ready_at") or now) + clock.pop("held")
            clock["key"] = secrets.token_hex(4)
        elif was_announced and clock and clock["seat"] == seat:
            clock["deadline"] = now + TURN_SECONDS      # a fresh clock after a reconnect
            clock["key"] = secrets.token_hex(4)
        _sid_room[request.sid] = room_id
        _save(blob)
        if old_sid and old_sid != request.sid:
            _sid_room.pop(old_sid, None)
            socketio.emit("session_moved", {"room_id": room_id}, to=old_sid)
        if blob["status"] == "waiting":
            push_room(blob, now)
        else:
            emit("t_state", {"view": view_for(blob, seat, now), "seq": blob.get("seq", 0)})
            if was_announced:
                _notice(blob, "reconnected", seat, s.get("name", ""))
                push_state(blob, now)
    if blob["status"] != "waiting" or blob["kind"] == "online":
        ensure_driver(room_id)


@socketio.on("t_play")
def on_t_play(data):
    """A tapped card (2v2).  Returns the page's acknowledgement, as play_card."""
    from ui.sockets import _draining, _too_fast
    if _too_fast("t_error"):
        return {"ok": False, "code": "rate_limited"}
    if _draining("t_error"):
        return {"ok": False, "code": "server_restarting", "retry": True}
    data = data if isinstance(data, dict) else {}
    from ui.sockets import _held
    if _held(data.get("room_id") if isinstance(data.get("room_id"), str) else None):
        return {"ok": False, "code": "server_restarting", "retry": True}
    blob, seat, room_id = _socket_seat(data)
    if seat is None:
        emit("t_error", {"code": "not_in_room"})
        return {"ok": False, "code": "not_in_room"}
    from ui.sockets import _sanctioned
    if _sanctioned("play"):
        return {"ok": False, "code": "banned"}
    try:
        hand_index = int(data.get("hand_index"))
        table_indices = [int(i) for i in (data.get("table_indices") or [])]
    except (TypeError, ValueError):
        emit("t_error", {"code": "move_not_possible"})
        return {"ok": False, "code": "move_not_possible"}
    key = data.get("key") if isinstance(data.get("key"), str) else None
    err = None
    with _store().room_lock(room_id):
        from ui.sockets import HANDOFF_RETRY_MS, _given_away
        if _given_away(room_id):
            emit("room_handoff", {"room_id": room_id, "retry_ms": HANDOFF_RETRY_MS})
            return {"ok": False, "code": "server_restarting", "retry": True}
        blob = load_room(room_id)
        if not blob or seat_of(blob, session.get("guest_id")) != seat:
            return {"ok": False, "code": "not_in_room"}
        # A resent move (its answer was lost) is never played twice; only
        # applied moves are remembered, so a refused one gets its answer again.
        action_id = data.get("action_id")
        action_id = action_id if isinstance(action_id, str) and 0 < len(action_id) <= 64 else None
        seen = blob.get("actions") or []
        if action_id and action_id in seen:
            return {"ok": True, "repeat": True}
        if action_id:
            blob["actions"] = (seen + [action_id])[-32:]     # saved with the move
        err = play(blob, seat, hand_index, table_indices, key, _now())
        if err:
            from services import conn_health
            conn_health.move_rejected({"illegal_move": "not_possible", "invalid_hand_selection": "not_possible",
                                       "invalid_table_selection": "not_possible"}.get(err, err))
            blob["actions"] = seen                           # not applied: not remembered
            emit("t_error", {"code": err})
            emit("t_state", {"view": view_for(blob, seat), "seq": blob.get("seq", 0)})
    ensure_driver(room_id)
    return {"ok": False, "code": err} if err else {"ok": True}


@socketio.on("t_next_round")
def on_t_next_round(data):
    from ui.sockets import _draining, _too_fast
    if _too_fast("t_error") or _draining("t_error"):
        return
    blob, seat, room_id = _socket_seat(data)
    from ui.sockets import _sanctioned
    if seat is None or _sanctioned("play"):
        return
    with _store().room_lock(room_id):
        blob = load_room(room_id)
        if blob and seat_of(blob, session.get("guest_id")) == seat:
            ready_next_round(blob, seat, _now())


@socketio.on("t_rematch")
def on_t_rematch(data):
    from ui.sockets import _too_fast
    if _too_fast("t_error"):
        return
    blob, seat, room_id = _socket_seat(data)
    from ui.sockets import _maintenance, _sanctioned
    accept = bool((data or {}).get("accept"))
    if seat is None or _sanctioned("play") or (accept and _maintenance()):
        return
    with _store().room_lock(room_id):
        blob = load_room(room_id)
        if blob and seat_of(blob, session.get("guest_id")) == seat:
            answer_rematch(blob, seat, accept, _now())


@socketio.on("t_quick")
def on_t_quick(data):
    """A preset reaction to the whole table, with who sent it."""
    blob, seat, room_id = _socket_seat(data)
    item = str((data or {}).get("id", "")) if isinstance(data, dict) else ""
    if seat is None or (item not in QUICK_CHAT_EMOJIS and item not in QUICK_CHAT_PHRASES):
        return
    from ui.sockets import _sanctioned
    if blob["status"] == "waiting" or _sanctioned("react"):
        return
    t = time.monotonic()
    if t - _quick_sent.get((room_id, seat), float("-inf")) < QUICK_COOLDOWN:
        return
    _quick_sent[(room_id, seat)] = t
    name = blob["seats"][seat].get("name", "")
    # Not to the players who blocked the sender (services/blocks.py); the sender is not told.
    from services import blocks
    sender = blob["seats"][seat].get("guest_id", "")
    deaf = blocks.who_blocked(sender, [blob["seats"][i].get("guest_id", "") for i in _humans(blob)])
    for i in _humans(blob):
        s = blob["seats"][i]
        if s.get("sid") and s.get("guest_id") not in deaf:
            socketio.emit("t_quick", {"seat": _rel(seat, i), "name": name, "id": item}, to=s["sid"])
