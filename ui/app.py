from __future__ import annotations

# ---------------------------------------------------------------------------
# Async runtime — must be patched before any other stdlib imports so that
# eventlet's cooperative I/O replaces blocking sockets everywhere.
# Falls back gracefully to threading mode (e.g. when eventlet is not yet
# installed in the venv, which is common on a fresh checkout before
# `pip install -r requirements.txt`).
# ---------------------------------------------------------------------------
try:
    import eventlet
    eventlet.monkey_patch()
    _ASYNC_MODE = "eventlet"
except ImportError:
    _ASYNC_MODE = "threading"

import os
import sys
import json
import logging
import hmac
import re
import secrets
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from contextlib import contextmanager
from functools import wraps
from enum import Enum
from time import time

# Ensure project root is on path for engine imports
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from flask import Flask, render_template, redirect, url_for, flash, request, session, jsonify, g
from flask_socketio import SocketIO
from itsdangerous import BadSignature, URLSafeSerializer

from engine.game_state import (
    GameState,
    Move,
    Card,
    Suit,
    Rank,
    PlayerState,
    create_team_initial_state,
    tunisian_barmila_points,
    full_deck,
    apply_opening_deal_from_cut,
    choose_opening_cut_index,
    deal_rng,
    OPENING_CUT_MARGIN,
)
from engine.heuristic_bot import get_heuristic_move, get_greedy_move


BOT_DIFFICULTIES = ("easy", "medium", "hard")


# 1v1 turn clock: seconds a player has to act before the server acts for them
# (0 turns the clock off).  The grace covers deal and capture animations.
TURN_SECONDS = int(os.environ.get("TURN_SECONDS", "12"))
TURN_GRACE_SECONDS = 2
# The clock waits while both pages show a Chkobba or 7aya celebration: the
# next turn's deadline starts this much later (the page holds the bar full).
CHKOBBA_PAUSE_SECONDS = 1.8
HAYA_PAUSE_SECONDS = 1.0
# Deals go one card at a time, 0.3 s apart (about 2.1 s for new hands, 3.3 s
# for the opening deal): the first turn after a deal starts this much later,
# on top of the grace, so the clock does not run while cards fly.
HAND_DEAL_PAUSE_SECONDS = 0.5      # 3 cards each
OPENING_DEAL_PAUSE_SECONDS = 1.5   # both hands and the table
# After a 1v1 round the score page waits until both players press "Next round".
# Each page presses it by itself NEXT_ROUND_WAIT_SECONDS after showing the
# scores (the button counts down); the server starts the round anyway after
# NEXT_ROUND_BACKSTOP_SECONDS, for a page that is closed or asleep.
NEXT_ROUND_WAIT_SECONDS = 5
NEXT_ROUND_BACKSTOP_SECONDS = 15


def timeout_move(state):
    """The move made for a player whose time ran out: their lowest-value card.

    Capturing stays mandatory, so the move is one of the legal moves for that
    card; when it can take several groups, the one taking the most cards wins
    (then the first listed, so the choice is always the same)."""
    moves = state.legal_moves()
    low = min(m.played_card.value for m in moves)
    options = [m for m in moves if m.played_card.value == low]
    return max(options, key=lambda m: len(m.captured_cards))


def _choose_bot_move(state, difficulty: str | None = None):
    """Pick the bot's move. Defaults to the PIMC search bot; configurable per-game
    (difficulty) or via env (CHKOBBA_BOT=heuristic to fall back). Falls back to the
    heuristic on any unexpected error so a game never stalls."""
    engine = os.environ.get("CHKOBBA_BOT", "pimc").lower()
    if engine == "heuristic":
        return get_heuristic_move(state, verbose=app.config["DEBUG_MODE"])
    if difficulty not in BOT_DIFFICULTIES:
        difficulty = os.environ.get("CHKOBBA_BOT_DIFFICULTY", "hard").lower()
        if difficulty not in BOT_DIFFICULTIES:
            difficulty = "hard"
    try:
        # Off the event loop, with a time cap (services/computer_move.py).
        return computer_move.choose(state, difficulty, where="solo")
    except Exception:
        logger.exception("PIMC bot failed; falling back to heuristic")
        return get_heuristic_move(state)
from engine.utils import card_to_str

from services.game_store import GameStore, get_game_store
from services import computer_move
from services.public_url import invite_url as _invite_url


def invite_link(path: str) -> str:
    """A shareable link to *path*: always https (services/public_url.py)."""
    return _invite_url(path, request.host_url)
from services.names import ensure_default_display_name, avatar_color, is_clean, is_reserved
from services.avatars import (
    avatar_for_name,
    avatar_gender,
    bot_avatar_file_exists,
    bot_avatar_static_path,
    is_shown_avatar_key,
    is_valid_player_avatar_key,
    list_player_avatar_keys,
    random_avatar_key,
    photo_url_path,
    player_avatar_static_path,
    PLAYER_AVATAR_LABELS,
)
from services.matchmaking import MatchmakingQueue, get_matchmaking_queue

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Error tracking (Sentry): on only when SENTRY_DSN is set; never sends personal data.
from services import errors as _errors  # noqa: E402
from services import stale_games  # noqa: E402
SENTRY_ON = _errors.init_backend()

# Production keeps its data in Postgres (DATABASE_URL); refuse to start without it.
from models import dbapi as _dbapi  # noqa: E402
from ui import test_hooks as _test_hooks  # noqa: E402
_test_hooks.check_production()          # CHKOBBA_TEST_HOOKS=1 in production: refuse to start
_dbapi.check_production_config()
logger.info("database: %s", _dbapi.describe())

# Create the tables and apply new migrations (models/db.py, models/migrations.py)
from models.db import init_models as _init_models
from models.guests import (
    get_guest as _get_guest,
    update_display_name as _update_display_name,
    update_avatar_key as _update_avatar_key,
    get_guest_locale as _get_guest_locale,
    update_guest_locale as _update_guest_locale,
)
from ui import i18n
from ui import assets
_init_models()


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class RoomNotFoundError(Exception):
    """Raised by GameManager.load() when the room_id is absent from the store."""


# ---------------------------------------------------------------------------
# Game Phase State Machine
# ---------------------------------------------------------------------------

class GamePhase(Enum):
    """Explicit game phase for state machine."""
    MENU = "menu"              # Start screen, no game running
    CUT_DECISION = "cut_decision"  # Opening: cutter chooses keep vs table
    PLAYING_HUMAN = "playing_human"  # Human's turn to move
    PLAYING_BOT = "playing_bot"      # Bot is thinking and about to move
    BOT_MOVING = "bot_moving"  # Bot move animation in progress
    ROUND_OVER = "round_over"  # Round finished, show scores
    MATCH_OVER = "match_over"  # Match completed, show winner


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _move_to_indices(state: GameState, move: Move, human_id: int) -> tuple[int, list[int]]:
    """Convert a Move to (hand_index, [table_indices])."""
    human = state.players[human_id]
    hand_index = human.hand.index(move.played_card)

    table_indices = []
    used = set()
    for cap_card in move.captured_cards:
        for i, t_card in enumerate(state.table_cards):
            if t_card == cap_card and i not in used:
                table_indices.append(i)
                used.add(i)
                break

    return hand_index, table_indices

# ---------------------------------------------------------------------------
# Bot personality config
# ---------------------------------------------------------------------------
# Change BOT_DEFAULT_NAME to customise; add more names to BOT_NAMES for future use.
BOT_NAMES = [
    "Sidi Daoued",
    "Khalti Aïcha",
    "Houcine el-Kahwagi",
    "Brahim",
    "Youssef",
]
BOT_DEFAULT_NAME: str = BOT_NAMES[0]  # change index to pick a different persona

# Commentary toasts on notable game events: the page shows the text of
# "commentary.<event>" (locales/*.json).
_COMMENTARY_EVENTS = frozenset({"chkobba_mine", "chkobba_theirs", "round_won", "round_lost", "close_call"})

app = Flask(
    __name__,
    template_folder=str(Path(__file__).parent / "templates"),
    static_folder=str(Path(__file__).parent / "static"),
)

# Render sets RENDER=true; used to disable debug toggles and unsafe defaults in production.
IS_PRODUCTION = os.environ.get("RENDER", "").lower() == "true"
# Local development only: enables the reloader, the debugger and ?debug=1.
FLASK_DEBUG = os.environ.get("FLASK_DEBUG", "0").lower() in ("1", "true", "yes")


def _load_secret_key() -> str:
    """SECRET_KEY from the environment; locally, a random key kept in .secret_key."""
    key = os.environ.get("SECRET_KEY")
    if key:
        return key
    if IS_PRODUCTION:
        raise RuntimeError("SECRET_KEY must be set in production")
    path = project_root / ".secret_key"
    if path.is_file() and path.read_text().strip():
        return path.read_text().strip()
    key = secrets.token_hex(32)
    path.write_text(key)
    return key


app.config["SECRET_KEY"] = _load_secret_key()
app.config["DEBUG"] = False
app.config["DEBUG_MODE"] = False
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=365)
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = IS_PRODUCTION

# The guest's identity: a random token in this HttpOnly cookie, stored hashed
# (models/identity.py). guest_id is public (other players see it), so it never
# proves identity on its own.
IDENTITY_COOKIE = "chk_id"
# The old mechanism (a token signed with SECRET_KEY, also kept in
# localStorage): still read once, to move existing players to chk_id.
GUEST_TOKEN_COOKIE = "chk_guest_token"
LEGACY_GUEST_ID_COOKIE = "chk_guest_id"
GUEST_ID_COOKIE_MAX_AGE = 365 * 24 * 60 * 60

# Room statuses in which the board (not the waiting screen) is shown.
IN_GAME_STATUSES = ("active", "round_over", "match_over")


def solo_debug_bot_starts_first() -> bool:
    """Solo dev helper: force the bot to cut the deck and play first every round.

    Off by default everywhere — the normal opener is you for round 1, then it
    alternates each round. Set CHKOBBA_DEBUG_BOT_FIRST=1 to force bot-first
    (used for testing the bot-opening deal/animation flow).
    """
    raw = os.environ.get("CHKOBBA_DEBUG_BOT_FIRST", "")
    return raw.lower() in ("1", "true", "yes")


# ---------------------------------------------------------------------------
# Real-time layer (Flask-SocketIO + optional Redis message broker)
# ---------------------------------------------------------------------------
# REDIS_URL is optional for local dev (single worker) but required in
# production when running multiple gunicorn workers so they can all share
# room state via a pub/sub message queue.
# Set it in the Render dashboard → Environment → REDIS_URL=redis://<host>:6379
# ---------------------------------------------------------------------------
REDIS_URL: str | None = os.environ.get("REDIS_URL", None)

socketio = SocketIO(
    app,
    async_mode=_ASYNC_MODE,
    message_queue=REDIS_URL,   # None → in-process only (fine for 1 worker)
    # None = same origin only.  Comma-separate extra origins in CHKOBBA_CORS_ORIGINS.
    cors_allowed_origins=(
        os.environ["CHKOBBA_CORS_ORIGINS"].split(",")
        if os.environ.get("CHKOBBA_CORS_ORIGINS") else None
    ),
    logger=False,
    engineio_logger=False,
    # Heartbeat: a ping every 5 s, a socket that misses its pong for 5 s more is
    # dead.  A lost player is noticed in about 10 s (the default was 45 s), and
    # the page notices a lost server just as fast and starts reconnecting.
    ping_interval=5,
    ping_timeout=5,
)


@socketio.on_error_default
def _socket_error(exc):
    """An exception in a Socket.IO handler: logged, so it reaches the logs and,
    when SENTRY_DSN is set, Sentry (through its logging integration)."""
    logger.error("socket handler failed: %s", type(exc).__name__, exc_info=exc)

# Game-state store — must be created after app so _get_manager() can reference
# app.game_store.  The factory reads REDIS_URL; logs which backend is active.
app.game_store = get_game_store()
if hasattr(app.game_store, "restore"):
    app.game_store.restore()      # running games saved before a restart (services/game_restore.py)
app.matchmaking_queue = get_matchmaking_queue()

# Pending direct play invites between friends: invite_id → metadata.
_friend_play_invites: dict[str, dict] = {}

TARGET_SCORES = [11, 21, 31]
MP_TARGET_SCORES = [11, 21, 31]   # available target scores for multiplayer rooms


def online_target() -> int:
    """The one target of every random online game (1v1 and 2v2 matchmaking,
    and the lobby's public tables, which 2v2 matchmaking also fills). One
    value, no choice for players, so the queue is never split. Config:
    ONLINE_TARGET_POINTS (11, 21 or 31; anything else means 11)."""
    try:
        n = int(os.environ.get("ONLINE_TARGET_POINTS", "11"))
    except ValueError:
        return 11
    return n if n in MP_TARGET_SCORES else 11


def _remember_target(guest_id: str, key: str, target: int) -> None:
    """Keep the player's last chosen target (friends tables or bots) for next time."""
    from services.stats import set_pref
    try:
        set_pref(guest_id, key, str(target))
    except Exception:
        logger.exception("[prefs] could not save %s", key)

# ---------------------------------------------------------------------------
# Deployment note (Gunicorn / multi-worker / horizontal scale)
# ---------------------------------------------------------------------------
# Game state is now stored in app.game_store (MemoryGameStore or RedisGameStore),
# keyed by solo_room_id stored in each browser's session cookie.
# - MemoryGameStore: in-process dict, safe for single-worker dev.
# - RedisGameStore: safe for multiple Gunicorn workers; set REDIS_URL env var.
# - With -w 1 and no REDIS_URL, MemoryGameStore is used (zero extra deps).
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Guest-session middleware
# ---------------------------------------------------------------------------

def _hydrate_guest_profile_from_db(guest_id: str) -> None:
    """Load saved display name and avatar from SQLite into the Flask session."""
    from models.guests import sync_guest_identity

    guest = sync_guest_identity(guest_id) or _get_guest(guest_id)
    if not guest:
        return
    dn = (guest.get("display_name") or "").strip()
    if dn:
        session["display_name"] = dn
    _resolve_guest_avatar_key(guest_id)


def _player_ref(guest_id: str) -> str:
    """A signed stand-in for a guest id, for pages that must not show guest ids
    (the lobby): the player card, Block, Report and Add friend accept it."""
    return "r." + URLSafeSerializer(app.config["SECRET_KEY"], salt="chk-player-ref").dumps(guest_id)


def _resolve_player(value: object) -> str:
    """A guest id, or the guest id behind a _player_ref; "" when the ref is forged."""
    v = str(value or "").strip()
    if not v.startswith("r."):
        return v
    try:
        gid = URLSafeSerializer(app.config["SECRET_KEY"], salt="chk-player-ref").loads(v[2:])
    except BadSignature:
        return ""
    return gid if isinstance(gid, str) else ""


def _restore_serializer() -> URLSafeSerializer:
    return URLSafeSerializer(app.config["SECRET_KEY"], salt="chk-guest-restore")


def _make_restore_token(guest_id: str) -> str:
    return _restore_serializer().dumps(guest_id)


def _guest_id_from_restore_token(token: str | None) -> str | None:
    if not token:
        return None
    try:
        guest_id = _restore_serializer().loads(token)
    except BadSignature:
        return None
    return guest_id if isinstance(guest_id, str) else None


# Pages anyone (a crawler too) may open without a guest account being made.
_ANONYMOUS_GET_ENDPOINTS = frozenset({"static", "index", "i18n_bundle", "api_online", "api_bot_status", "player_photo",
                                      "accounts.facebook_deletion_status",
                                      "legal_page"})   # readable by anyone, never makes a guest
# Link previews, crawlers and scripts: never given a guest account on a GET.
_BOT_UA = re.compile(
    r"bot|crawl|spider|slurp|facebookexternalhit|embedly|preview|curl|wget|python-requests|"
    r"httpx|aiohttp|go-http|okhttp|java/|scrapy|lighthouse|pingdom|uptime", re.I)


def _looks_like_a_bot() -> bool:
    return bool(_BOT_UA.search(request.headers.get("User-Agent", "")))


def _request_csrf_ok() -> bool:
    """The request carries this session's CSRF token (form field or JSON body)."""
    token = session.get("_csrf_token")
    if not token:
        return False
    sent = request.form.get("_csrf_token", "") if request.form else ""
    if not sent and request.is_json:
        body = request.get_json(silent=True)
        sent = str(body.get("_csrf_token", "")) if isinstance(body, dict) else ""
    return bool(sent) and hmac.compare_digest(token, sent)


def _identity_from_cookie() -> str | None:
    """The guest this request's chk_id cookie proves, renewing it once a day.

    A visitor who has no chk_id yet but is known by the old mechanism (the
    signed Flask session, or the old chk_guest_token cookie) keeps the same
    guest: it is exchanged once for a chk_id, and the old cookie is removed.
    """
    from models import identity

    raw = request.cookies.get(IDENTITY_COOKIE)
    if raw:
        row = identity.lookup(raw)
        if row and _get_guest(row["guest_id"]):
            if identity.renew_if_due(row):
                g.identity_cookie = raw          # send it again: the browser's expiry slides too
            session["idv2"] = 1
            return row["guest_id"]
        g.clear_identity_cookie = True           # unknown, revoked or expired: a new guest
        session["idv2"] = 1
        return None
    if session.get("idv2"):
        return None                              # already moved to chk_id; the session no longer counts
    old = session.get("guest_id") or _guest_id_from_restore_token(request.cookies.get(GUEST_TOKEN_COOKIE))
    if old and _get_guest(old):
        g.identity_cookie = identity.issue(old)
        session["idv2"] = 1
        logger.info("guest %.8s moved to the identity cookie", old)
        return old
    return None


def _create_guest() -> str:
    """A new guest account, with its identity cookie."""
    from models import identity

    guest_id = secrets.token_hex(16)
    # The "#1234" the home page already showed this visitor, if any.
    name = ensure_default_display_name(guest_id, profile_setup_done=0,
                                       display_name=session.pop("pending_name", None))
    # The random picture the home page already showed, or a new one.
    key = session.pop("pending_avatar", None)
    if not is_valid_player_avatar_key(key):
        key = random_avatar_key()
    _update_avatar_key(guest_id, key)
    session["avatar_key"] = key
    session["display_name"] = name
    g.identity_cookie = identity.issue(guest_id)
    session["idv2"] = 1
    return guest_id


def _ensure_guest_session(create: bool = False) -> str | None:
    """Who this request is; make a guest account when *create* and there is none.

    Routes call it without arguments: it then only reads what the request
    hook (_identify_request) already decided.

    The chk_id cookie is the only proof of identity. session["guest_id"] is a
    copy of it for the rest of the code, rewritten on every request.
    """
    if not getattr(g, "identity_checked", False):
        g.identity_checked = True
        g.guest_id = _identity_from_cookie()
        g.hydrated = False
    if not g.guest_id and create:
        g.guest_id = _create_guest()
    if g.guest_id:
        session.permanent = True
        session["guest_id"] = g.guest_id
        if not g.hydrated:
            g.hydrated = True
            _hydrate_guest_profile_from_db(g.guest_id)
    else:
        session.pop("guest_id", None)
    return g.guest_id


# The installed app's files (ui/pwa.py): fetched by the browser on its own,
# never a guest, a session or "activity".
_PASSIVE_PWA_ENDPOINTS = frozenset({"pwa.manifest", "pwa.service_worker", "pwa.offline"})


@app.before_request
def _identify_request():
    """Find the guest; make one lazily, only when the request needs one.

    GET pages other than the home page need a guest (not for crawlers); a
    POST needs one only when it carries this session's CSRF token, so a bot
    posting blindly makes nothing.
    """
    if request.endpoint in ("static", "health") or request.endpoint in _PASSIVE_PWA_ENDPOINTS:
        return                     # /health: uptime monitors are never guests or "active players"
    if request.blueprint == "admin" or request.path.startswith("/admin"):
        return                     # the admin area has its own session (ui/admin.py), never a guest
    if request.method == "GET":
        create = request.endpoint not in _ANONYMOUS_GET_ENDPOINTS and request.endpoint is not None             and not _looks_like_a_bot()
    else:
        create = request.endpoint not in ("api_identity_migrate",) and _request_csrf_ok()
    if _ensure_guest_session(create=create):
        from services import activity
        activity.seen(g.guest_id)
        return None
    # No guest (a crawler, or a cookie-less script): the pages that need one
    # send it to the home page; the API answers 401.
    if request.method == "GET" and request.endpoint not in _ANONYMOUS_GET_ENDPOINTS             and request.endpoint is not None:
        if request.path.startswith("/api/"):
            return jsonify({"error": "no_session"}), 401
        return redirect(url_for("index"))
    return None


# Online play that a ban stops (services/moderation.py). Games against bots stay open.
_BAN_BLOCKED_ENDPOINTS = frozenset({
    "api_quickmatch", "api_create_invite", "api_create_public_room", "api_join_room",
    "api_friends_play_invite", "api_friends_play_invite_respond",
    "api_t_create", "api_t_quickmatch", "api_t_join", "api_t_seat", "api_t_start", "api_t_fill_bots",
})


# Maintenance (services/notices.py): nothing new starts; running games go on.
_MAINTENANCE_BLOCKED_ENDPOINTS = _BAN_BLOCKED_ENDPOINTS | frozenset({
    "start", "api_create_bot_room", "team_start",
})


@app.before_request
def _moderation_gate():
    if request.endpoint in _MAINTENANCE_BLOCKED_ENDPOINTS:
        from services import lifecycle, notices
        if lifecycle.draining and request.method == "POST":
            # This instance is stopping (a deploy); the page tries again in a moment.
            return jsonify({"error": "server_restarting", "retry_after": 3}), 503
        if notices.maintenance_active():
            if request.method == "POST" and not request.is_json and request.endpoint in ("start", "team_start"):
                return redirect(url_for("index"))          # the home page says why
            return jsonify({"error": "maintenance"}), 503
    if request.endpoint not in _BAN_BLOCKED_ENDPOINTS:
        return None
    from services import moderation
    s = moderation.blocked(g.get("guest_id"), "play")
    if s:
        return jsonify({"error": "banned", "sanction": moderation.public(s)}), 403
    return None


_send_static = app.view_functions["static"]


def _serve_static(filename: str):
    """Static files; a stylesheet is served with its url()s versioned (ui/assets.py)."""
    if filename.endswith(".css"):
        from flask import abort
        text = assets.css_text(filename)
        if text is None:
            abort(404)
        resp = app.response_class(text, mimetype="text/css")
        resp.set_etag(assets.version(filename) or "")
        return resp.make_conditional(request)
    return _send_static(filename=filename)


app.view_functions["static"] = _serve_static

YEAR_IMMUTABLE = "public, max-age=31536000, immutable"


@app.after_request
def _cache_headers(response):
    """Versioned static files (``?v=`` matching their content) are kept a year;
    everything else, pages and API answers included, is revalidated."""
    if request.endpoint == "static":
        v = request.args.get("v")
        name = request.view_args.get("filename", "") if request.view_args else ""
        fresh = (v and v == assets.version(name)) or (not v and assets.HASHED_FONT.fullmatch(name))
        response.headers["Cache-Control"] = YEAR_IMMUTABLE if fresh else "no-cache"
    elif "Cache-Control" not in response.headers:
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.after_request
def _persist_guest_cookie(response):
    """Set, renew or clear chk_id, and drop the old identity cookies."""
    if request.endpoint == "static":
        return response
    raw = g.get("identity_cookie")
    if raw:
        response.set_cookie(
            IDENTITY_COOKIE, raw, max_age=GUEST_ID_COOKIE_MAX_AGE, path="/",
            samesite="Lax", secure=IS_PRODUCTION, httponly=True)
    elif g.get("clear_identity_cookie"):
        response.delete_cookie(IDENTITY_COOKIE, path="/")
    for old in (GUEST_TOKEN_COOKIE, LEGACY_GUEST_ID_COOKIE):
        if old in request.cookies:
            response.delete_cookie(old)
    return response


def csrf_protect(f):
    """Decorator to validate CSRF tokens on POST requests."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if request.method == 'POST':
            token = session.get('_csrf_token', None)
            if not token or not hmac.compare_digest(token, request.form.get('_csrf_token', '')):
                logger.warning("CSRF validation failed for request to %s", request.path)
                flash("invalid_csrf")
                return redirect(url_for('index'))
        return f(*args, **kwargs)
    return decorated_function


def generate_csrf_token():
    """Generate CSRF token for session."""
    if '_csrf_token' not in session:
        import secrets
        session['_csrf_token'] = secrets.token_hex(32)
    return session['_csrf_token']


def rate_limited(bucket: str):
    """Route decorator: at most services.rate_limit.LIMITS[bucket] calls per player.
    Over it, a 429 with the error code "rate_limited" (shown localized by the page)."""
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            from services import rate_limit
            key = session.get("guest_id")
            if not rate_limit.hit(bucket, key):
                logger.info("[rate] %s limit hit  guest=%.8s", bucket, key or "")
                return jsonify({"error": "rate_limited",
                                "retry_after": rate_limit.retry_after(bucket, key)}), 429
            return fn(*args, **kwargs)
        return wrapper
    return deco


def _reconnect_window(blob: dict | None) -> int:
    from services import reconnect
    return reconnect.window(blob)


def _later(fn, *args, **kwargs):
    """Run a stats/DB write off the game path (ordered worker; inline in tests)."""
    from services import lifecycle
    lifecycle.later(fn, *args, **kwargs)


def _json_csrf_ok(data: dict) -> bool:
    token = session.get("_csrf_token")
    return bool(token) and isinstance(data, dict) and hmac.compare_digest(token, str(data.get("_csrf_token", "")))


def _safe_int(value: object, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _room_seat(blob: dict, room_id: str) -> int | None:
    """Seat the current session holds in this room, or None if it holds none."""
    guest_id = session.get("guest_id", "")
    for p in blob.get("players", []):
        if guest_id and p.get("guest_id") == guest_id and not p.get("is_bot"):
            return p.get("seat", 0)
    # A solo game started from the home page is also owned through the session.
    if (
        blob.get("mode") == "solo"
        and blob.get("bot_replacement_seat") is None
        and session.get("solo_room_id") == room_id
    ):
        return 0
    return None


def _was_replaced(blob: dict, guest_id: str) -> bool:
    return bool(guest_id) and any(
        p.get("replaced_guest_id") == guest_id for p in blob.get("players", [])
    )


app.jinja_env.globals['csrf_token'] = generate_csrf_token
app.jinja_env.filters['avatar_color_filter'] = avatar_color

# In-match reactions.  Players pick from this list only (no free text at the
# table), so the server accepts an id and both pages render the text.
QUICK_CHAT_EMOJIS = {
    "clap": "👏", "laugh": "😂", "wow": "😮",
    "sweat": "😅", "cool": "😎", "fire": "🔥",
}
# Phrase ids; the text is "chat.phrase.<id>" in locales/*.json.
QUICK_CHAT_PHRASES = ("salam", "ya3tik", "mabrouk", "fisa3", "malich", "gg")
app.jinja_env.globals["QUICK_CHAT_EMOJIS"] = QUICK_CHAT_EMOJIS
app.jinja_env.globals["QUICK_CHAT_PHRASES"] = QUICK_CHAT_PHRASES
app.jinja_env.globals["online_target"] = online_target


def _static_url(filename: str) -> str:
    """The URL of a static file with a hash of its content (``?v=``), so the
    browser may keep it for a year and a changed file gets a new URL.

    A missing file gets the plain URL. Works outside a request (background tasks).
    """
    return assets.url(filename)


def _asset_urls() -> dict[str, str]:
    """Versioned URLs for page scripts: picture cards (built from rank and suit)
    and the card back decoded before the first deal (ChkAnim.prepare)."""
    return {f: assets.url(f) for f in assets.PAGE_ASSET_FILES}


app.jinja_env.globals["asset_urls"] = _asset_urls
app.jinja_env.globals["static_url"] = _static_url

from services import brand as _brand  # noqa: E402
app.jinja_env.globals["brand"] = _brand
app.jinja_env.globals["home_art"] = assets.home_art      # the home page art (ui/assets.py)
from ui.pwa import SPLASH as _PWA_SPLASH  # noqa: E402
app.jinja_env.globals["pwa_splash"] = _PWA_SPLASH


def _emoji_urls() -> dict[str, str]:
    """window.CHK_EMOJI: the 3D icons' versioned URLs, for scripts (reward moment)."""
    from services.emoji import EMOJI, path
    return {k: assets.url(path(k)) for k in EMOJI}


def _emoji_path(key: str) -> str:
    from services.emoji import path
    return path(key)


def _avatar_set_urls() -> list[str]:
    """window.CHK_AVATARS: the avatar set's versioned URLs (scripts' fallback
    picture for a player or bot with none, picked from the name)."""
    from services.avatars import AVATAR_SET, player_avatar_static_path
    return [assets.url(player_avatar_static_path(k)) for k, _ in AVATAR_SET]


app.jinja_env.globals["avatar_set_urls"] = _avatar_set_urls
app.jinja_env.globals["emoji_urls"] = _emoji_urls
app.jinja_env.globals["emoji_path"] = _emoji_path


@app.context_processor
def _inject_player_summary():
    """me_stats(): the signed-in player's record for the top bar and home page.
    Computed at most once per request, and only by templates that ask."""
    from flask import g

    def me_stats():
        if "me_stats" not in g:
            from services.stats import GOAL_XP, GOALS_UNTIL_GAMES, REWARD_XP, finished_games, goals, summary
            gid = session.get("guest_id", "")
            st = summary(gid)
            st["goal_xp"] = GOAL_XP
            st["reward_xp"] = REWARD_XP
            st["finished"] = finished_games(gid)
            # New players see their first goals instead of empty stats (home page).
            st["show_goals"] = st["finished"] < GOALS_UNTIL_GAMES
            st["goals"] = goals(gid) if st["show_goals"] else {}
            g.me_stats = st
        return g.me_stats

    def players_online():
        from services.presence import online_count
        return online_count()

    def show_online(n: int) -> bool:
        from services.settings import min_online_to_show
        return n >= min_online_to_show()

    def app_version() -> str:
        """"a1b2c3d · 2026-12-10" (services/version.py)."""
        from services.version import label
        return label()

    def my_blocked_ids() -> set:
        """Players this one blocked: their chat lines are left out of the page."""
        from services import blocks
        return blocks.blocked_ids(session.get("guest_id"))

    def my_player_number() -> str:
        """This player's public number, "48 213 907" (services/player_numbers.py)."""
        from services import player_numbers
        return player_numbers.fmt(player_numbers.for_guest(session.get("guest_id")))

    def score_help_open() -> bool:
        """The "How to score" panel: open during the first 3 finished games,
        then folded behind its Rules button; the player's own choice wins."""
        from services.stats import GOALS_UNTIL_GAMES, finished_games, get_pref
        gid = session.get("guest_id", "")
        pref = get_pref(gid, "score_help")
        if pref != "auto":
            return pref == "on"
        return finished_games(gid) < GOALS_UNTIL_GAMES

    def sound_pref():
        """The player's sound settings saved on the server (partials/sound_urls.html)."""
        if not session.get("guest_id"):
            return {"music": None, "effects": None, "music_volume": None, "effects_volume": None,
                    "vibrate": True, "ticks": True}
        if "sound_pref" not in g:
            from services.stats import sound_pref as _sp
            g.sound_pref = _sp(session["guest_id"])
        return g.sound_pref

    def footer_info():
        """Footer: contact address and social links (shown only once configured)."""
        social = []
        for name, env in (("Instagram", "SOCIAL_INSTAGRAM"), ("Facebook", "SOCIAL_FACEBOOK"),
                          ("TikTok", "SOCIAL_TIKTOK"), ("X", "SOCIAL_X")):
            url = os.environ.get(env, "").strip()
            if url.startswith("https://"):
                social.append({"name": name, "url": url})
        return {"contact": os.environ.get("CONTACT_EMAIL", "").strip() or "contact@example.com",
                "social": social, "year": datetime.now().year}

    def player_notices():
        """For js/notices.js: what this player must be told on every page."""
        from services import moderation
        gid = session.get("guest_id")
        from services import notices
        return {"sanction": moderation.public(moderation.active(gid)["ban"]) if gid else None,
                **notices.public()}

    def friend_requests_count() -> int:
        """Pending friend requests for this player: the red badge on the Friends icon."""
        if "friend_requests_count" not in g:
            from models.social import count_incoming_friend_requests
            g.friend_requests_count = count_incoming_friend_requests(session.get("guest_id", ""))
        return g.friend_requests_count

    def running_game():
        """The game this player is still seated in, for "Continue your game"
        on the home page: {url, label_key, opps, score} or None."""
        if "running_game" not in g:
            g.running_game = _running_game(session.get("guest_id", ""))
        return g.running_game

    def daily_state():
        """The daily reward today (services/daily.py), once per request."""
        if "daily_state" not in g:
            from services.daily import state
            g.daily_state = state(session.get("guest_id", ""))
        return g.daily_state

    def missions_state():
        """Today's missions and the weekly chest (services/missions.py), read only, once per request."""
        if "missions_state" not in g:
            from services.missions import state
            g.missions_state = state(session.get("guest_id", ""))
        return g.missions_state

    return {"me_stats": me_stats, "players_online": players_online, "show_online": show_online,
            "running_game": running_game, "daily_state": daily_state, "missions_state": missions_state,
            "player_notices": player_notices, "footer_info": footer_info,
            "score_help_open": score_help_open, "sound_pref": sound_pref,
            "my_player_number": my_player_number, "my_blocked_ids": my_blocked_ids,
            "app_version": app_version, "friend_requests_count": friend_requests_count,
            "felt_text": _brand.FELT_TEXT}


# ---------------------------------------------------------------------------
# Language (ui/i18n.py; texts in /locales/*.json)
# ---------------------------------------------------------------------------

def get_locale() -> str:
    """This request's language: the player's saved choice, then the
    language cookie (guests), then the browser's languages."""
    from flask import g, has_request_context
    if not has_request_context():
        return i18n.DEFAULT_LOCALE
    if "locale" in g:
        return g.locale
    lang = None
    gid = session.get("guest_id")
    if gid:
        lang = i18n.normalize(_get_guest_locale(gid))
    if not lang:
        lang = i18n.normalize(request.cookies.get(i18n.COOKIE))
    if not lang:
        lang = i18n.negotiate(request.accept_languages)
    g.locale = lang
    return lang


def _t(key: str, **params) -> str:
    return i18n.translate(get_locale(), key, **params)


app.jinja_env.globals["_"] = _t


@app.context_processor
def _inject_i18n():
    lang = get_locale()
    return {
        "lang": lang,
        "brand_name": _brand.display_name(lang),     # services/brand.py
        "text_dir": i18n.text_dir(lang),
        "LOCALES": i18n.LOCALES,
        "LOCALE_NAMES": i18n.LOCALE_NAMES,
        "i18n_version": i18n.version(),
        "error_tracking": _errors.browser_config(),
    }


OG_LOCALES = {"en": "en_US", "fr": "fr_FR", "ar-TN": "ar_TN"}
OG_IMAGE = "img/og/og-home.jpg"                         # tools/make_og_image.py


@app.context_processor
def _inject_og():
    """Open Graph tags (partials/og_meta.html): absolute https URLs for the picture and the page, and
    the texts in the language of the request, or of a "?l=" hint on a shared link (a crawler has no cookie)."""
    from ui import assets
    lang = i18n.normalize(request.args.get("l")) or get_locale()

    def og(key: str, **params) -> str:
        return i18n.translate(lang, key, name=_brand.display_name(lang), **params)

    return {"og": og, "og_locale": OG_LOCALES.get(lang, "en_US"),
            "og_image_url": invite_link(assets.url(OG_IMAGE)),
            "og_page_url": invite_link(request.path)}


@app.route("/avatar/p/<photo_id>.webp")
def player_photo(photo_id):
    """A provider photo a player chose (services/accounts.py): stored by us,
    never fetched from the provider when shown."""
    from flask import abort
    from services import accounts
    ok_id = re.fullmatch(r"[0-9a-f]{16}", photo_id or "")
    found = accounts.photo_bytes(photo_id, g.get("guest_id")) if ok_id else None   # g: _identify_request
    if not found:
        abort(404)
    data, shown = found
    if accounts.is_initials_picture(data):          # a letter, not a photo: a drawn picture instead
        resp = redirect(_avatar_fallback_url(photo_id))
        resp.headers["Cache-Control"] = "public, max-age=600" if shown else "private, no-store"
        return resp
    resp = app.response_class(data, mimetype="image/webp")
    resp.headers["Cache-Control"] = "public, max-age=600" if shown else "private, no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@app.route("/sentry-test/<test_id>")
def sentry_test_page(test_id):
    """The browser half of the admin's Sentry test: works once, for the id the
    owner's button made (ui/admin.py sentry_test); 404 otherwise."""
    from flask import abort, make_response
    if not re.fullmatch(r"[0-9a-f]{8}", test_id or ""):
        abort(404)
    valid, server_sent = _errors.take_test(test_id)
    if not valid:
        abort(404)
    resp = make_response(render_template("sentry_test.html", test_id=test_id, server_sent=server_sent))
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp


@app.route("/api/prefs", methods=["POST"])
def api_set_pref():
    """Save one small per-player setting (services/stats.py PREFS)."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    from services.stats import set_pref
    items = data.get("prefs") if isinstance(data.get("prefs"), dict) else {data.get("key", ""): data.get("value", "")}
    if not items or len(items) > 5:
        return jsonify({"error": "bad_pref"}), 400
    for key, value in items.items():
        if not set_pref(session.get("guest_id", ""), str(key), str(value)):
            return jsonify({"error": "bad_pref"}), 400
    return jsonify({"ok": True})


LEGAL_PAGES = ("impressum", "privacy", "terms")


@app.route("/rules")
def rules_page():
    """The rules, on their own page (also linked from the footer)."""
    _ensure_guest_session()
    return render_template("rules.html", **_guest_profile_kwargs())


@app.route("/<any(impressum, privacy, terms):kind>")
def legal_page(kind: str):
    """Impressum, privacy policy and terms (texts: templates/legal/, facts:
    docs/LEGAL-FACTS.md). Anyone can read them: no guest is made, no script
    is needed. ?lang=en|fr|ar shows another language (links on the page)."""
    from services import legal
    asked = i18n.normalize(request.args.get("lang"))
    if asked:
        g.locale = asked
    _ensure_guest_session()
    lang = get_locale()
    return render_template("legal.html", kind=kind, op=legal.operator(), updated=legal.LAST_UPDATED,
                           text_lang=legal.TEXT_LANG.get(lang, "en"), **_guest_profile_kwargs())


@app.route("/i18n/<lang>.js")
def i18n_bundle(lang: str):
    """The page's texts for i18next: this language plus English as fallback."""
    from flask import Response, abort
    if lang not in i18n.LOCALES:
        abort(404)
    res = {lang: i18n.resources(lang)}
    if lang != i18n.DEFAULT_LOCALE:
        res[i18n.DEFAULT_LOCALE] = i18n.resources(i18n.DEFAULT_LOCALE)
    payload = {"lng": lang, "dir": i18n.text_dir(lang), "res": res}
    resp = Response("window.CHK_I18N=" + json.dumps(payload, ensure_ascii=False) + ";",
                    mimetype="application/javascript")
    if request.args.get("v"):
        resp.headers["Cache-Control"] = YEAR_IMMUTABLE if request.args.get("v") == i18n.version() else "no-cache"
    return resp


@app.route("/api/profile/locale", methods=["POST"])
def api_update_locale():
    """Save the language: on the player's profile and in a cookie."""
    data = request.get_json(force=True, silent=True) or {}
    token = session.get("_csrf_token")
    if not token or not hmac.compare_digest(token, str(data.get("_csrf_token", ""))):
        return jsonify({"error": "invalid_csrf"}), 403
    lang = data.get("locale")
    if lang not in i18n.LOCALES:
        return jsonify({"error": "invalid_locale"}), 400
    gid = session.get("guest_id")
    if gid:
        _update_guest_locale(gid, lang)
    resp = jsonify({"ok": True, "locale": lang})
    resp.set_cookie(i18n.COOKIE, lang, max_age=365 * 24 * 3600, samesite="Lax")
    return resp


@app.route("/api/profile/city", methods=["POST"])
def api_update_city():
    """Choose, change or remove the player's city (services/cities.py): once a week."""
    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    gid = _ensure_guest_session(create=True)
    from services import cities
    out = cities.set_city(gid, data.get("city") or None)
    if out.get("error"):
        return jsonify(out), 409 if out["error"] == "city_wait" else 400
    return jsonify(out)


@app.route("/api/online")
def api_online():
    from services.presence import online_count
    from services.settings import min_online_to_show
    n = online_count()
    return jsonify({"online": n, "show": n >= min_online_to_show()})


def _bot_avatar_url(display_name: str) -> str | None:
    """Versioned URL for a bot portrait, or ``None`` if none configured."""
    rel = bot_avatar_static_path(display_name)
    if not rel or not bot_avatar_file_exists(display_name):
        # No portrait of its own: a picture of the set, fixed for the name.
        return _player_avatar_url(avatar_for_name(display_name or BOT_DEFAULT_NAME))
    return _static_url(rel)


app.jinja_env.filters["bot_avatar_url_filter"] = _bot_avatar_url


def _player_avatar_url(avatar_key: str | None, seed: str = "") -> str:
    """The picture to show: the provider photo the player chose, their
    picture, or (no usable key) a picture of the set fixed by *seed* (the
    guest id or the name). Never None: no letter avatar anywhere."""
    photo = photo_url_path(avatar_key)                 # a provider photo the player chose
    if photo:
        return photo
    rel = player_avatar_static_path(avatar_key) or player_avatar_static_path(avatar_for_name(seed or ""))
    return _static_url(rel)


def _avatar_fallback_url(seed) -> str:
    """For templates: a set picture fixed by *seed* (guest id or name)."""
    return _player_avatar_url(None, str(seed or ""))


app.jinja_env.globals["avatar_fallback_url"] = _avatar_fallback_url


def _avatar_key_for_guest(guest_id: str) -> str | None:
    """Resolve avatar key for any guest (session, DB, or default male)."""
    if not guest_id:
        return None
    if guest_id == session.get("guest_id"):
        key = session.get("avatar_key")
        if key and is_shown_avatar_key(key):
            return key
    guest = _get_guest(guest_id)
    if guest:
        db_key = guest.get("avatar_key")
        if db_key and is_shown_avatar_key(db_key):
            return db_key
    # No picture stored (an old row, a test account): one of the set, the
    # same each time for this guest.
    return avatar_for_name(guest_id)


def _player_presence_fields(guest_id: str) -> dict:
    """Avatar fields stored on room player blobs."""
    from services.stats import badges_for
    key = _avatar_key_for_guest(guest_id)
    b = badges_for([guest_id]).get(guest_id, {"level": 1, "founder": False}) if guest_id else {}
    # level / founder: the avatar's badge and frame at the table (as of joining).
    return {"avatar_key": key, "avatar_url": _player_avatar_url(key, guest_id),
            "level": b.get("level", 1), "founder": bool(b.get("founder"))}


def _resolve_guest_avatar_key(guest_id: str) -> str | None:
    if guest_id != session.get("guest_id"):
        return _avatar_key_for_guest(guest_id)
    key = session.get("avatar_key")
    if key and is_shown_avatar_key(key):
        return key
    guest = _get_guest(guest_id) if guest_id else None
    if guest:
        db_key = guest.get("avatar_key")
        if db_key and is_shown_avatar_key(db_key):
            session["avatar_key"] = db_key
            return db_key
    key = random_avatar_key()
    session["avatar_key"] = key
    if guest_id:
        _update_avatar_key(guest_id, key)
    return key


def _player_at_seat(blob: dict | None, seat: int) -> dict | None:
    """Return the room player dict for *seat* (not raw list index)."""
    if not blob:
        return None
    players = blob.get("players", [])
    for p in players:
        if p.get("seat") == seat:
            return p
    if 0 <= seat < len(players):
        return players[seat]
    return None


def _opponent_avatar_url(
    blob: dict | None,
    opp_id: int,
    *,
    is_solo: bool,
    opp_name: str,
) -> str | None:
    if is_solo:
        return _bot_avatar_url(opp_name)
    p = _player_at_seat(blob, opp_id)
    if p is None:
        return None
    if p.get("is_bot"):
        return _bot_avatar_url(BOT_DEFAULT_NAME)
    url = p.get("avatar_url")
    if url:
        return url
    key = p.get("avatar_key") or _avatar_key_for_guest(p.get("guest_id", ""))
    return _player_avatar_url(key)


def _ensure_blob_player_avatars(blob: dict) -> bool:
    """Backfill avatar_key/url on human players; return True if blob was updated."""
    changed = False
    for p in blob.get("players", []):
        if p.get("is_bot"):
            continue
        if p.get("avatar_url"):
            continue
        fields = _player_presence_fields(p.get("guest_id", ""))
        p.update(fields)
        changed = True
    return changed


def _human_opponent_from_blob(blob: dict | None, my_seat: int) -> dict | None:
    """Return the other human player in a 1v1 blob, or None (bot / missing)."""
    if not blob or blob.get("mode") != "1v1":
        return None
    for p in blob.get("players", []):
        if p.get("is_bot"):
            continue
        if p.get("seat") == my_seat:
            continue
        gid = p.get("guest_id") or ""
        if gid and gid != "bot":
            return p
    return None


def _opponent_profile_fields(
    blob: dict | None,
    opp_id: int,
    *,
    is_solo: bool,
) -> dict:
    """guest_id + is_human for the opponent (MP human only)."""
    if is_solo or not blob:
        return {"opponent_guest_id": None, "opponent_is_human": False}
    p = _player_at_seat(blob, opp_id)
    if p is None:
        return {"opponent_guest_id": None, "opponent_is_human": False}
    if p.get("is_bot"):
        return {"opponent_guest_id": None, "opponent_is_human": False}
    gid = p.get("guest_id") or ""
    if not gid or gid == "bot":
        return {"opponent_guest_id": None, "opponent_is_human": False}
    return {"opponent_guest_id": gid, "opponent_is_human": True}


def _opponent_avatar_extras(opp_name: str, guest_id: str | None) -> dict:
    """Fallback avatar dot fields when opponent has no image URL."""
    if not guest_id:
        return {"opponent_avatar_color": None, "opponent_avatar_initial": None}
    initial = opp_name[0].upper() if opp_name else "?"
    return {
        "opponent_avatar_color": avatar_color(guest_id),
        "opponent_avatar_initial": initial,
    }


def _opponent_ui_fields(
    blob: dict | None,
    opp_id: int,
    *,
    is_solo: bool,
    opp_name: str,
) -> dict:
    """Profile id, human flag, and fallback avatar dot for view_data / sockets."""
    profile = _opponent_profile_fields(blob, opp_id, is_solo=is_solo)
    p = _player_at_seat(blob, opp_id) if profile.get("opponent_is_human") else None
    return {
        **profile,
        **_opponent_avatar_extras(opp_name, profile.get("opponent_guest_id")),
        # The avatar's level badge and Founder frame (as of joining; none for bots).
        "opponent_level": (p or {}).get("level"),
        "opponent_founder": bool((p or {}).get("founder")),
    }


def _opp_ui_context(blob: dict | None, my_seat: int) -> dict:
    """Opponent name, avatar URL, profile ids for play.html (lobby + in-game)."""
    opp = _human_opponent_from_blob(blob, my_seat)
    if not opp:
        return {
            "opponent_guest_id": None,
            "opponent_is_human": False,
            "opponent_avatar_color": None,
            "opponent_avatar_initial": None,
            "bot_name": "",          # the page says "Opponent" in its language
            "bot_avatar_url": None,
            "opponent_level": None,
            "opponent_founder": False,
        }
    gid = opp.get("guest_id") or ""
    name = opp.get("display_name") or ""
    opp_seat = opp.get("seat", 1 - my_seat)
    profile = {"opponent_guest_id": gid, "opponent_is_human": True}
    return {
        **profile,
        "bot_name": name,
        "bot_avatar_url": _opponent_avatar_url(
            blob, opp_seat, is_solo=False, opp_name=name
        ),
        **_opponent_avatar_extras(name, gid),
        "opponent_level": opp.get("level"),
        "opponent_founder": bool(opp.get("founder")),
    }


def _sync_guest_profile_to_rooms(
    guest_id: str,
    display_name: str,
    avatar_key: str | None,
) -> None:
    avatar_url = _player_avatar_url(avatar_key)
    for room_id in app.game_store.list_active():
        blob = app.game_store.get(room_id)
        if not blob:
            continue
        changed = False
        for p in blob.get("players", []):
            if p.get("guest_id") == guest_id:
                p["display_name"] = display_name
                p["avatar_key"] = avatar_key
                p["avatar_url"] = avatar_url
                changed = True
        for s in blob.get("seats") or []:          # 2v2 rooms (ui/team_online.py)
            if s and not s.get("is_bot") and s.get("guest_id") == guest_id:
                s.update(name=display_name, avatar_key=avatar_key, avatar_url=avatar_url)
                changed = True
        if changed:
            app.game_store.set(room_id, blob)
            socketio.emit(
                "player_profile_updated",
                {
                    "guest_id": guest_id,
                    "display_name": display_name,
                    "avatar_key": avatar_key,
                    "avatar_url": avatar_url,
                    "avatar_initial": display_name[0].upper() if display_name else "?",
                    "avatar_color": avatar_color(guest_id),
                },
                to=room_id,
            )


def _player_avatar_options() -> list[dict]:
    opts: list[dict] = []
    for key in list_player_avatar_keys():
        rel = player_avatar_static_path(key)
        if not rel:
            continue
        opts.append({
            "key": key,
            "label": PLAYER_AVATAR_LABELS.get(key, key.title()),
            "url": _static_url(rel),
        })
    return opts


def _apply_guest_profile(ctx: dict, in_game: bool | None = None) -> None:
    """Merge display name + avatar fields into a template context dict.

    *in_game*: a game is being played on this page (no popup over it);
    None = read it from ctx (game_active and not match_over).
    """
    from models.guests import player_id_label, sync_guest_identity

    gid = session.get("guest_id", "")
    guest = sync_guest_identity(gid) if gid else None
    if guest:
        dn = (guest.get("display_name") or "").strip() or "Guest"
        session["display_name"] = dn
        avatar_key = _resolve_guest_avatar_key(gid)
    else:
        # No account yet (the home page on a first visit): show the "#1234"
        # the account will get, with the default picture.
        from services.names import random_guest_name
        dn = session.get("pending_name") or random_guest_name()
        session["pending_name"] = dn
        avatar_key = session.get("pending_avatar")
        if not is_valid_player_avatar_key(avatar_key):
            avatar_key = session["pending_avatar"] = random_avatar_key()
    pn = int(guest["player_number"]) if guest and guest.get("player_number") is not None else None
    pid = player_id_label(pn) if pn is not None else ""
    ctx["display_name"] = dn
    ctx["guest_id"] = gid
    ctx["player_number"] = pn
    ctx["player_id_label"] = pid
    ctx["avatar_initial"] = dn[0].upper() if dn else "G"
    ctx["avatar_color"] = avatar_color(gid)
    ctx["avatar_key"] = avatar_key
    ctx["human_avatar_url"] = _player_avatar_url(avatar_key)
    ctx["player_avatar_options"] = _player_avatar_options()
    if in_game is None:
        in_game = bool(ctx.get("game_active")) and not ctx.get("match_over")
    ctx["needs_profile_setup"] = (not in_game) and _profile_prompt_due(guest)
    # The save flow: right after a save (the reward page), a player still
    # called "#1234" is asked for a name, whatever the 3-day wait.
    ctx["name_sheet_save"] = (not in_game) and bool(session.get("reward_new")) and _name_ask_open(guest)
    # First visit: "Do you know how to play Chkobba?" on the home page, until
    # answered, and never once the player has finished a game (they know).
    ctx["show_rules_banner"] = not guest or (not int(guest.get("rules_banner_done") or 0)
                                             and not _has_finished_game(guest))
    from services.nicknames import suggest, with_first_name
    ctx["nickname_suggestions"] = with_first_name(suggest(get_locale(), 4), session.get("provider_first_name"))


def _has_finished_game(guest: dict) -> bool:
    from services.stats import finished_games
    return finished_games(guest["guest_id"]) >= 1


def _running_game(gid: str) -> dict | None:
    """A live table with this player still seated: an online or bot room
    (1v1 or 2v2), or the 2v2 against bots of this browser. The newest table
    wins; the 2v2 against bots only when no other table is running."""
    if not gid:
        return None
    from services.admin_games import summary
    from services.stats import label_key
    found = []
    try:
        tid = session.get("team_room_id")
        team = TeamGame.load(tid) if tid else None
        if team is not None and team.state is not None and not team.match_over:
            found.append(("", {"url": url_for("team_page"), "label_key": label_key("2v2", "bot"),
                                "opps": [{"name": TEAM_SEAT_NAMES[1], "bot": True},
                                         {"name": TEAM_SEAT_NAMES[3], "bot": True}],
                                "score": list(team.match_scores)}))
        for rid in app.game_store.list_active():
            s = summary(app.game_store.get(rid))
            if not s or not s["live"] or s["mode"] == "bots" and s["teams"]:
                continue
            me = next((p for p in s["players"] if not p["is_bot"] and p["guest_id"] == gid), None)
            if me is None:
                continue
            mine = me["team"] if s["teams"] else me["seat"]
            opps = [{"name": p["name"], "bot": p["is_bot"]} for p in s["players"]
                    if (p["team"] if s["teams"] else p["seat"]) != mine]
            if s["teams"]:
                url, mode = url_for("team_room", room_id=rid), "2v2"
            else:
                url, mode = url_for("play_room", room_id=rid), "1v1"
            cat = "bot" if s["mode"] == "bots" or all(o["bot"] for o in opps) else "online"
            found.append((s["created_at"] or "", {
                "url": url, "label_key": label_key("solo" if cat == "bot" and mode == "1v1" else mode, cat),
                "opps": opps, "score": [s["score"][mine], s["score"][1 - mine]]}))
    except Exception:
        logger.exception("home: running game lookup failed")
        return None
    return max(found, key=lambda f: f[0])[1] if found else None


NAME_ASK_MAX = 3                  # "Choose your name": asked at most this many times
NAME_ASK_SNOOZE_S = 3 * 86400     # "Later": not again for 3 days


def _name_ask_open(guest: dict | None) -> bool:
    """No name chosen yet, fewer than NAME_ASK_MAX "Later"s."""
    return bool(guest) and not int(guest.get("profile_setup_done") or 0) \
        and int(guest.get("name_asks") or 0) < NAME_ASK_MAX


def _profile_prompt_due(guest: dict | None) -> bool:
    """The "Choose your name" sheet (partials/name_modal.html): after the first
    finished game, until a name is chosen; "Later" keeps the #number and waits
    3 days, and after 3 "Later"s it stops (the name stays editable on the profile)."""
    if not _name_ask_open(guest):
        return False
    after = guest.get("name_ask_after")
    if after:
        try:
            if datetime.now(timezone.utc) < datetime.fromisoformat(after):
                return False
        except ValueError:
            pass
    from services.stats import finished_games
    return finished_games(guest["guest_id"]) >= 1


def _guest_profile_kwargs(in_game: bool | None = None) -> dict:
    ctx: dict = {}
    _apply_guest_profile(ctx, in_game=in_game)
    return ctx


def _merge_template_ctx(*layers: dict) -> dict:
    """Merge template context dicts (last wins). Avoids duplicate ``**`` keyword errors."""
    ctx: dict = {}
    for layer in layers:
        ctx.update(layer)
    return ctx


def describe_move(move: Move) -> str:
    played = card_to_str(move.played_card)
    if move.is_capture:
        captured = ", ".join(card_to_str(c) for c in move.captured_cards)
        return f"played {played} and captured [{captured}]"
    return f"played {played} to the table"


def move_action(move: Move) -> dict:
    """Structured last-move data for the live 'last action' display."""
    return {
        "played": card_to_str(move.played_card),
        "captured": [card_to_str(c) for c in move.captured_cards],
    }


def card_to_data(card: Card) -> dict:
    return {"suit": card.suit.name, "rank": card.rank.value}


def card_from_data(data: dict) -> Card:
    return Card(Suit[data["suit"]], Rank(data["rank"]))


def move_to_data(move: Move) -> dict:
    return {
        "played_card": card_to_data(move.played_card),
        "captured_cards": [card_to_data(c) for c in move.captured_cards],
    }


def move_from_data(data: dict) -> Move:
    return Move(
        played_card=card_from_data(data["played_card"]),
        captured_cards=tuple(card_from_data(c) for c in data.get("captured_cards", [])),
    )


def _coerce_target_score(value: object | None) -> int | None:
    """Parse target score from JSON / forms; return None if missing or invalid."""
    if value is None:
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _coerce_match_pair(value: object | None) -> list[int]:
    """Normalise stored match scores to a pair of ints."""
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        return [0, 0]
    try:
        return [int(value[0]), int(value[1])]
    except (TypeError, ValueError):
        return [0, 0]


# Table UI: five columns left→right; column 2 is the visual center.
# Fill priority (lower = earlier): inner pair first, then center, then outer edges.
TABLE_COLUMN_PRIORITIES: tuple[int, ...] = (3, 1, 2, 1, 3)
TABLE_INITIAL_COLUMNS = 5
TABLE_INITIAL_SLOT_COUNT = TABLE_INITIAL_COLUMNS * 2


# ── Standalone table-slot placement ─────────────────────────────────────────
# Shared by GameManager (via its methods) and TeamGame: lay table cards into a
# five-column, two-row grid whose slot positions stay stable across captures so
# the felt never re-sorts. Mirrors the JS in chkobba-anim.js.
def _tslot_first_empty(slots: list) -> int | None:
    num_cols = max(TABLE_INITIAL_COLUMNS, (len(slots) + 1) // 2)
    candidates: list[tuple[int, int, int, int]] = []
    for j in range(num_cols):
        pri = TABLE_COLUMN_PRIORITIES[j] if j < len(TABLE_COLUMN_PRIORITIES) else 10 + j
        for half in (0, 1):
            idx = 2 * j + half
            while idx >= len(slots):
                slots.append(None)
            if slots[idx] is None:
                candidates.append((pri, j, half, idx))
    if not candidates:
        return None
    candidates.sort(key=lambda t: (t[0], t[1], t[2]))
    return candidates[0][3]


def _tslot_place(slots: list, card) -> int:
    idx = _tslot_first_empty(slots)
    if idx is None:
        slots.extend([None, None])
        idx = len(slots) - 2
    slots[idx] = card
    return idx


def _tslot_remove(slots: list, card) -> None:
    for i, s in enumerate(slots):
        if s == card:
            slots[i] = None
            return


def _tslot_populate(cards: list) -> list:
    slots: list = [None] * TABLE_INITIAL_SLOT_COUNT
    for c in cards:
        _tslot_place(slots, c)
    return slots


def _tslot_sync_after_move(slots: list, move: "Move", table_cards: list) -> list:
    if move.is_capture:
        for c in move.captured_cards:
            _tslot_remove(slots, c)
    else:
        _tslot_place(slots, move.played_card)
    slot_cards = [c for c in slots if c is not None]
    if sorted(map(str, slot_cards)) != sorted(map(str, table_cards)):
        return _tslot_populate(list(table_cards))
    return slots


def _tslot_view(slots: list, table_cards: list) -> list:
    """[{card, table_index}] — table_index is the position in state.table_cards
    (for move validation); None-carrying slots keep column layout stable."""
    slot_table_index: list[int | None] = [None] * len(slots)
    used: set[int] = set()
    for ti, tcard in enumerate(table_cards):
        for si, scard in enumerate(slots):
            if si in used or scard != tcard:
                continue
            slot_table_index[si] = ti
            used.add(si)
            break
    return [
        {"card": card_to_str(c) if c is not None else None,
         "table_index": slot_table_index[i]}
        for i, c in enumerate(slots)
    ]


# ---------------------------------------------------------------------------
# In-memory game state
# ---------------------------------------------------------------------------

class GameManager:
    """Holds one active game, match state, and UI messages.
    
    Uses explicit GamePhase enum instead of multiple boolean flags for clearer state management.
    """

    def __init__(self, room_id: str = "__no_room__", store: GameStore | None = None) -> None:
        # room_id  — unique per browser session (solo) or per match (multiplayer).
        # store    — GameStore instance (MemoryGameStore or RedisGameStore).
        self.room_id = room_id
        self.session_key = room_id   # legacy alias used internally; do not remove
        self._store: GameStore | None = store
        # Game state
        self.state: GameState | None = None
        self.phase: GamePhase = GamePhase.MENU
        
        # Match tracking
        self.match_scores: list[int] = [0, 0]
        self.target_score: int | None = None
        self.match_winner: int | None = None
        self.final_points: list[int] | None = None
        self.match_start_time: float | None = None
        self.round_history: list[tuple[int, int]] = []  # List of (human_pts, bot_pts)
        
        # Bot move animation
        self.pending_bot_move: Move | None = None
        self.pending_bot_captured_indices: list[int] = []
        self.pending_bot_played_card: str | None = None
        self.pending_bot_is_capture: bool = False
        self.pending_bot_is_chkobba: bool = False
        
        # Move tracking for animations
        self.last_human_played_table_index: int | None = None
        self.last_played_card: str | None = None
        self.last_played_by: str | None = None
        self.last_human_move: str | None = None
        self.last_bot_move: str | None = None
        # Structured last-action data ({"played": str, "captured": [str]}) for the
        # live last-move display.
        self.last_human_action: dict | None = None
        self.last_bot_action: dict | None = None

        # UI table slots (preserve empty positions after captures)
        self.table_slots: list[Card | None] = []
        # Opening cut: index into state.deck for the cut card (pre-deal)
        self.opening_cut_index: int | None = None
        # The last opening cut: {"cutter": seat, "keep": bool, "card": "7♦"}.
        # Pages use it to deal in the real order (see _dealOrder in chkobba-anim.js).
        self.opening_deal: dict | None = None

        # Player IDs — may be flipped by replace_with_bot() for seat-1-replaced games
        self.human_id: int = 0
        self.bot_id: int = 1

        # Set to the seat index that was replaced by the bot engine in a 1v1 game
        # (None means this is a normal solo or live-1v1 game)
        self.bot_replacement_seat: int | None = None

        # Game mode: "solo" (human vs bot) | "1v1" (human vs human)
        self.mode: str = "solo"
        # Solo opener policy: "alternate" (you open round 1, then alternate),
        # "human" (you always), "bot" (bot always), "random" (per round).
        self.opening_mode: str = "alternate"
        # PIMC bot strength: "easy" | "medium" | "hard".
        self.bot_difficulty: str = "hard"

        # UI messaging
        self.messages: list[str] = []
        # Event behind the next commentary toast, and the seat that caused it.
        self.pending_commentary: str | None = None
        self.commentary_seat: int = 0
        # 1v1: seat that opened round 1; rounds alternate from there.
        self.first_opener: int = 0
        # Per-round score breakdown for the notebook scorecard
        self.round_breakdown: list[dict] = []
        self.restart(clear_saved=False)

    def restart(self, clear_saved: bool = True) -> None:
        """Return to start screen."""
        self.state = None
        self.phase = GamePhase.MENU
        self.match_scores = [0, 0]
        self.target_score = None
        self.match_winner = None
        self.final_points = None
        self.match_start_time = None
        self.round_history = []
        self.match_feats: list[dict] = []   # per seat: Chkobbas, 7aya, bermilas (stats)
        
        # Clear all move/animation state
        self._clear_move_state()
        self.messages = []
        self.table_slots = []
        self.pending_commentary = None
        if clear_saved and self._store is not None:
            self._store.delete(self.room_id)
        
    def _clear_move_state(self) -> None:
        """Clear all move and animation tracking state."""
        self.pending_bot_move = None
        self.pending_bot_captured_indices = []
        self.pending_bot_played_card = None
        self.pending_bot_is_capture = False
        self.pending_bot_is_chkobba = False
        self.last_human_played_table_index = None
        self.last_played_card = None
        self.last_played_by = None
        self.last_human_move = None
        self.last_bot_move = None
        self.last_human_action = None
        self.last_bot_action = None
        self.opening_cut_index = None

    def _setup_opening_cut(self, starting_seat: int, rng: random.Random | None = None) -> None:
        """Shuffle deck and enter CUT_DECISION; *starting_seat* is the cutter (plays first)."""
        rng = rng or deal_rng()
        deck = full_deck()
        rng.shuffle(deck)
        self.state = GameState(
            players=[PlayerState(player_id=0), PlayerState(player_id=1)],
            table_cards=[],
            deck=deck,
            current_player=starting_seat,
            last_capturer=None,
        )
        self.opening_cut_index = choose_opening_cut_index(rng, len(deck))
        self.phase = GamePhase.CUT_DECISION
        self.table_slots = []
        self._try_bot_opening_cut_solo()

    def _try_bot_opening_cut_solo(self) -> None:
        """Solo: if the bot is the opening cutter, choose keep vs table automatically.

        Rule: cut card capture value < 6 → discard to table (Path B); else keep (Path A).
        """
        if self.mode != "solo":
            return
        if self.phase != GamePhase.CUT_DECISION:
            return
        if self.state is None or self.opening_cut_index is None:
            return
        if self.state.current_player != self.bot_id:
            return
        cut = self.state.deck[self.opening_cut_index]
        keep_cut = cut.value >= 6
        if not self.commit_opening_cut_choice(keep_cut, acting_seat=self.bot_id):
            logger.warning(
                "Bot opening cut auto-choice failed  room=%.8s",
                self.room_id,
            )

    def commit_opening_cut_choice(
        self,
        keep_cut: bool,
        acting_seat: int,
        client_cut_index: int | None = None,
    ) -> bool:
        """Apply Path A (keep) or B (discard) for the opening cut. Returns False if invalid."""
        if (
            self.phase != GamePhase.CUT_DECISION
            or self.state is None
            or self.opening_cut_index is None
        ):
            return False
        if acting_seat != self.state.current_player:
            return False
        k = self.opening_cut_index
        if client_cut_index is not None:
            n = len(self.state.deck)
            lo = OPENING_CUT_MARGIN
            hi = n - OPENING_CUT_MARGIN - 1
            if hi < lo or not (lo <= client_cut_index <= hi):
                return False
            k = int(client_cut_index)
        cutter = self.state.current_player
        try:
            new_state = apply_opening_deal_from_cut(
                self.state.deck, k, keep_cut, cutter_seat=cutter
            )
        except ValueError:
            return False
        self.opening_deal = {"cutter": cutter, "keep": bool(keep_cut),
                             "card": card_to_str(self.state.deck[k])}
        self.state = new_state
        self.opening_cut_index = None
        self._populate_table_slots_from_cards(new_state.table_cards)
        self.phase = GamePhase.PLAYING_HUMAN
        self.messages.append(
            "Opening deal: cut card stays in the cutter's hand."
            if keep_cut
            else "Opening deal: cut card face-up on the table."
        )
        if self.mode == "solo" and new_state.current_player == self.bot_id:
            self.phase = GamePhase.BOT_MOVING
        self.save()
        if self.mode == "solo" and self.phase == GamePhase.BOT_MOVING:
            schedule_solo_bot_pipeline(self.room_id)
        return True

    def start_game(self, target_score: int, starting_seat: int = 0) -> None:
        """Initialize a new match with the given target score."""
        self.target_score = target_score
        self.match_scores = [0, 0]
        self.match_winner = None
        self.final_points = None
        self.match_start_time = time()
        self.round_history = []
        self.match_feats = []
        self._clear_move_state()
        self.first_opener = starting_seat

        self._setup_opening_cut(starting_seat, deal_rng())
        if self.mode == "solo" and solo_debug_bot_starts_first():
            logger.info(
                "Started new solo game (debug: bot opens) target=%d cutter_seat=%d",
                target_score,
                starting_seat,
            )
        else:
            logger.info("Started new game with target score %d (cut phase)", target_score)
        self.messages = [f"New game started. Target: {target_score} points.", "Cut the deck — choose to keep the cut card or place it on the table."]
        self.last_human_move = None
        self.last_bot_move = None
        self.last_human_action = None
        self.last_bot_action = None
        self.round_over = False
        self.final_points = None
        self.save()

    def _solo_round_opener(self, round_index: int) -> int:
        """Seat that cuts/plays first for a given round, per the opener policy.

        round_index is the 0-based round number (0 = first round of the match).
        The CHKOBBA_DEBUG_BOT_FIRST env flag still hard-overrides to bot-first.
        """
        if self.mode == "solo" and solo_debug_bot_starts_first():
            return self.bot_id
        if self.mode == "1v1" or self.bot_replacement_seat is not None:
            return (self.first_opener + round_index) % 2
        mode = getattr(self, "opening_mode", "alternate")
        if mode == "human":
            return self.human_id
        if mode == "bot":
            return self.bot_id
        if mode == "random":
            return deal_rng().randint(0, 1)
        # "alternate": you open round 0, then alternate each round.
        return self.human_id if round_index % 2 == 0 else self.bot_id

    def next_round(self) -> None:
        """Start a new round within the same match."""
        self.show_next_round = False
        self.round_over = False
        self.final_points = None
        self.last_human_move = None
        self.last_bot_move = None
        self.last_human_action = None
        self.last_bot_action = None
        self.pending_bot_move = None
        self.pending_bot_captured_indices = []
        self.pending_bot_played_card = None
        self.pending_bot_is_capture = False
        self.last_human_played_table_index = None
        self.last_played_card = None
        self.last_played_by = None
        # Who cuts / plays first this round, per the opener policy.
        next_opener = self._solo_round_opener(len(self.round_history))
        self._setup_opening_cut(next_opener, deal_rng())
        self.messages.append("New round — cut the deck.")
        self.save()

    # ------------------------------------------------------------------
    # Persistence helpers (Phase 2 — store-backed)
    # ------------------------------------------------------------------

    def _phase_to_status(self) -> str:
        if self.phase == GamePhase.MATCH_OVER:
            return "match_over"
        if self.phase == GamePhase.ROUND_OVER:
            return "round_over"
        if self.phase == GamePhase.MENU:
            return "waiting"
        return "active"

    def _build_game_data(self) -> dict:
        """Serialise the in-progress game to a plain dict (inner 'game' key)."""
        state_dict = None
        if self.state is not None:
            state_dict = {
                "players": [
                    {
                        "player_id": p.player_id,
                        "hand": [card_to_data(c) for c in p.hand],
                        "captured_cards": [card_to_data(c) for c in p.captured_cards],
                        "chkobbas": p.chkobbas,
                    }
                    for p in self.state.players
                ],
                "table_cards": [card_to_data(c) for c in self.state.table_cards],
                "deck": [card_to_data(c) for c in self.state.deck],
                "current_player": self.state.current_player,
                "last_capturer": self.state.last_capturer,
                "move_history": [move_to_data(m) for m in self.state.move_history],
                "match_scores": self.state.match_scores,
            }
        return {
            "phase": self.phase.value,
            "match_scores": self.match_scores,
            "target_score": self.target_score,
            "match_winner": self.match_winner,
            "final_points": self.final_points,
            "match_start_time": self.match_start_time,
            "round_history": self.round_history,
            "match_feats": self.match_feats,
            "last_human_played_table_index": self.last_human_played_table_index,
            "last_played_card": self.last_played_card,
            "last_played_by": self.last_played_by,
            "last_human_move": self.last_human_move,
            "last_bot_move": self.last_bot_move,
            "last_human_action": self.last_human_action,
            "last_bot_action": self.last_bot_action,
            "messages": self.messages[-10:],
            "pending_bot_move": move_to_data(self.pending_bot_move) if self.pending_bot_move else None,
            "pending_bot_captured_indices": self.pending_bot_captured_indices,
            "pending_bot_played_card": self.pending_bot_played_card,
            "pending_bot_is_capture": self.pending_bot_is_capture,
            "table_slots": [card_to_data(c) if c is not None else None for c in self.table_slots],
            "pending_bot_is_chkobba": self.pending_bot_is_chkobba,
            "round_breakdown": self.round_breakdown,
            "mode": self.mode,
            "opening_mode": self.opening_mode,
            "first_opener": self.first_opener,
            "bot_difficulty": self.bot_difficulty,
            "human_id": self.human_id,
            "bot_id": self.bot_id,
            "bot_replacement_seat": self.bot_replacement_seat,
            "opening_cut_index": self.opening_cut_index,
            "opening_deal": self.opening_deal,
            "state": state_dict,
        }

    def save(self, ttl_seconds: int = 86400) -> None:
        """Persist current game state to the store.

        No-op if this is a transient MENU manager with no store / room.
        """
        if self._store is None or self.room_id == "__no_room__":
            return
        if self.state is None and self.target_score is None:
            # Nothing meaningful to persist.
            return

        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()

        # Preserve created_at from the existing blob if it exists.
        existing = self._store.get(self.room_id)
        created_at = existing.get("created_at", now) if existing else now

        # Resolve guest_id safely — save() may be called from a background task
        # (no Flask request context), e.g. from solo_bot_pipeline in sockets.py.
        try:
            guest_id = session.get("guest_id", "unknown")
        except RuntimeError:
            # Outside request context: preserve from the existing blob if available.
            guest_id = (existing or {}).get("players", [{}])[0].get("guest_id", "unknown")

        existing_players = (existing or {}).get("players", [])
        if self.mode == "solo" and self.bot_replacement_seat is None and not existing_players:
            # Brand-new solo game with no pre-existing player array.
            players_blob = [
                {
                    "guest_id": guest_id,
                    "display_name": "You",
                    "seat": 0,
                    "is_bot": False,
                    "connected": True,
                    "sid": None,
                },
                {
                    "guest_id": "bot",
                    "display_name": BOT_DEFAULT_NAME,
                    "seat": 1,
                    "is_bot": True,
                    "connected": True,
                    "sid": None,
                },
            ]
        else:
            # 1v1, replaced-bot, or solo with an existing array — preserve it.
            players_blob = existing_players

        # Preserve lobby-specific metadata for multiplayer rooms.
        visibility        = (existing or {}).get("visibility", "private")
        created_by        = (existing or {}).get("created_by", guest_id)
        target_score_blob = (existing or {}).get("target_score_mp", self.target_score)

        blob = {
            "room_id": self.room_id,
            "mode": self.mode,
            "visibility": visibility,
            "created_by": created_by,
            "target_score_mp": target_score_blob,
            "status": self._phase_to_status(),
            "created_at": created_at,
            "last_action_at": now,
            "players": players_blob,
            "game": self._build_game_data(),
        }

        # Expose bot_replacement_seat at the top level so on_game_join can detect
        # late reconnects without loading the full manager.
        if self.bot_replacement_seat is not None:
            blob["bot_replacement_seat"] = self.bot_replacement_seat

        # Preserve extra blob fields that game logic doesn't manage directly.
        for _key in ("chat", "disconnect", "actions", "source", "turn_held", "_restored", "conn"):
            _val = (existing or {}).get(_key)
            if _val is not None:
                blob[_key] = _val

        turn = self._turn_record(existing)
        if turn:
            blob["turn"] = turn
            blob.pop("turn_held", None)     # used (or out of date) once a clock runs
        round_wait = self._round_wait_record(existing)
        if round_wait:
            blob["round_wait"] = round_wait

        self._store.set(self.room_id, blob, ttl_seconds)
        if round_wait:
            from ui.sockets import ensure_round_wait

            ensure_round_wait(self.room_id)
        if turn:
            from ui.sockets import ensure_turn_watch

            ensure_turn_watch(self.room_id)

    def _turn_record(self, existing: dict | None) -> dict | None:
        """Whose 1v1 turn is running and when it expires (None: no clock).

        The deadline is kept while the turn is unchanged, so repeated saves
        never hand out extra time.  The clock stops while a player is away.
        """
        if (
            self.mode != "1v1"
            or TURN_SECONDS <= 0
            or self.state is None
            or self.phase not in (GamePhase.PLAYING_HUMAN, GamePhase.CUT_DECISION)
            or (existing or {}).get("disconnect")
        ):
            return None
        seat = self.state.current_player
        key = f"{len(self.round_history)}:{len(self.state.move_history)}:{seat}:{self.phase.value}"
        old = (existing or {}).get("turn")
        if old and old.get("key") == key:
            return old
        held = (existing or {}).get("turn_held")
        if held and held.get("key") == key:
            # The time this turn had left when the server restarted (services/game_restore.py).
            return {"key": key, "seat": seat, "deadline": time() + float(held.get("remaining") or 0)}
        return {"key": key, "seat": seat,
                "deadline": time() + self._celebration_pause() + TURN_SECONDS + TURN_GRACE_SECONDS}

    def _opening_deal_view(self, viewer_seat: int | None) -> dict | None:
        """How this round's opening deal went, from the viewer's side."""
        od = self.opening_deal
        if not od:
            return None
        me = self.human_id if viewer_seat is None else viewer_seat
        return {"cutter_is_me": od.get("cutter") == me, "keep": bool(od.get("keep")),
                "cut_card": od.get("card")}

    def _round_wait_record(self, existing: dict | None) -> dict | None:
        """Between 1v1 rounds: who pressed "Next round", and the server's backstop."""
        if self.mode != "1v1" or self.phase != GamePhase.ROUND_OVER:
            return None
        key = len(self.round_history)
        old = (existing or {}).get("round_wait")
        if old and old.get("key") == key:
            return old
        return {"key": key, "ready": [],
                "deadline": time() + NEXT_ROUND_BACKSTOP_SECONDS}

    def round_wait_view(self, viewer_seat: int, blob: dict | None = None) -> dict | None:
        """The "Next round" wait from *viewer_seat*'s point of view."""
        rw = (blob or {}).get("round_wait")
        if self.mode != "1v1" or not rw:
            return None
        ready = set(rw.get("ready") or [])
        if self.bot_replacement_seat is not None:
            ready.add(self.bot_replacement_seat)
        return {"me": viewer_seat in ready, "opp": (1 - viewer_seat) in ready,
                "secs": NEXT_ROUND_WAIT_SECONDS}

    def _celebration_pause(self) -> float:
        """Extra seconds before the turn clock runs: a deal and/or a celebration."""
        if self.state is None:
            return 0.0
        history = self.state.move_history
        deal = 0.0
        if self.phase == GamePhase.PLAYING_HUMAN and all(len(p.hand) == 3 for p in self.state.players):
            # Fresh hands: the card-by-card deal is still on screen.
            deal = HAND_DEAL_PAUSE_SECONDS if history else OPENING_DEAL_PAUSE_SECONDS
        last = history[-1] if history else None
        if last is None or not last.is_capture:
            return deal
        if not self.state.table_cards:
            return deal + CHKOBBA_PAUSE_SECONDS
        haya = Card(Suit.DENARI, Rank(7))
        if last.played_card == haya or haya in last.captured_cards:
            return deal + HAYA_PAUSE_SECONDS
        return deal

    def turn_view(self, viewer_seat: int, blob: dict | None = None) -> dict | None:
        """The running turn clock from *viewer_seat*'s point of view."""
        if blob is None:
            blob = self._store.get(self.room_id) if self._store else None
        turn = (blob or {}).get("turn")
        if self.mode != "1v1" or not turn:
            return None
        return {
            "mine": turn["seat"] == viewer_seat,
            # May exceed "total" during the grace period; the page holds at total.
            "remaining": round(max(0.0, turn["deadline"] - time()), 1),
            # The deadline itself, in server time (epoch ms): pages count down
            # to it with their clock offset (js/server-clock.js).
            "deadline_ms": int(round(turn["deadline"] * 1000)),
            "total": TURN_SECONDS,
            # Sent back with a move, so a late packet cannot land on a later turn.
            "key": turn["key"],
        }

    def _restore_from_game_data(self, data: dict) -> None:
        """Overwrite this manager's state from a serialised 'game' dict."""
        state_data = data.get("state")
        if not state_data:
            return
        players = [
            PlayerState(
                player_id=p["player_id"],
                hand=[card_from_data(c) for c in p["hand"]],
                captured_cards=[card_from_data(c) for c in p["captured_cards"]],
                chkobbas=p["chkobbas"],
            )
            for p in state_data["players"]
        ]
        inner_ms = _coerce_match_pair(state_data.get("match_scores"))
        self.state = GameState(
            players=players,
            table_cards=[card_from_data(c) for c in state_data["table_cards"]],
            deck=[card_from_data(c) for c in state_data["deck"]],
            current_player=state_data["current_player"],
            last_capturer=state_data["last_capturer"],
            move_history=[move_from_data(m) for m in state_data.get("move_history", [])],
            match_scores=inner_ms,
            round_end_sweep=None,
        )
        self.phase = GamePhase(data.get("phase", GamePhase.PLAYING_HUMAN.value))
        self.match_scores = _coerce_match_pair(data.get("match_scores"))
        self.target_score = _coerce_target_score(data.get("target_score"))
        self.match_winner = data.get("match_winner")
        self.final_points = data.get("final_points")
        self.match_start_time = data.get("match_start_time")
        self.round_history = [tuple(r) for r in data.get("round_history", [])]
        self.match_feats = list(data.get("match_feats") or [])
        self.last_human_played_table_index = data.get("last_human_played_table_index")
        self.last_played_card = data.get("last_played_card")
        self.last_played_by = data.get("last_played_by")
        self.last_human_move = data.get("last_human_move")
        self.last_bot_move = data.get("last_bot_move")
        self.last_human_action = data.get("last_human_action")
        self.last_bot_action = data.get("last_bot_action")
        self.messages = data.get("messages", [])
        self.pending_bot_move = move_from_data(data["pending_bot_move"]) if data.get("pending_bot_move") else None
        self.pending_bot_captured_indices = data.get("pending_bot_captured_indices", [])
        self.pending_bot_played_card = data.get("pending_bot_played_card")
        self.pending_bot_is_capture = data.get("pending_bot_is_capture", False)
        self.pending_bot_is_chkobba = data.get("pending_bot_is_chkobba", False)
        self.round_breakdown = data.get("round_breakdown", [])
        self.mode = data.get("mode", "solo")
        self.opening_mode = data.get("opening_mode", "alternate")
        self.first_opener = data.get("first_opener", 0)
        self.bot_difficulty = data.get("bot_difficulty", "hard")
        self.human_id = data.get("human_id", 0)
        self.bot_id = data.get("bot_id", 1)
        self.bot_replacement_seat = data.get("bot_replacement_seat", None)
        self.opening_cut_index = data.get("opening_cut_index")
        self.opening_deal = data.get("opening_deal")
        self.table_slots = [card_from_data(c) if c is not None else None for c in data.get("table_slots", [])]
        if self.state is not None:
            if not self.table_slots:
                self._populate_table_slots_from_cards(list(self.state.table_cards))
            else:
                slot_cards = [c for c in self.table_slots if c is not None]
                if sorted(slot_cards, key=str) != sorted(self.state.table_cards, key=str):
                    self._populate_table_slots_from_cards(list(self.state.table_cards))
        if self.state is not None:
            self.state.match_scores = self.match_scores.copy()

    @classmethod
    def load(cls, room_id: str, store: GameStore) -> "GameManager":
        """Load a game from the store.

        Raises RoomNotFoundError if room_id is not in the store.
        """
        blob = store.get(room_id)
        if blob is None:
            raise RoomNotFoundError(f"Room {room_id!r} not found in store")
        manager = cls(room_id=room_id, store=store)
        manager._restore_from_game_data(blob.get("game", {}))
        if manager.target_score is None:
            fallback_ts = _coerce_target_score(blob.get("target_score_mp"))
            if fallback_ts is not None:
                manager.target_score = fallback_ts
        return manager

    @classmethod
    def create(
        cls,
        room_id: str,
        target_score: int,
        store: GameStore,
        opening_mode: str = "alternate",
        bot_difficulty: str = "hard",
    ) -> "GameManager":
        """Create a fresh single-player game, persist it, return the manager."""
        manager = cls(room_id=room_id, store=store)
        if opening_mode in ("alternate", "human", "bot", "random"):
            manager.opening_mode = opening_mode
        if bot_difficulty in BOT_DIFFICULTIES:
            manager.bot_difficulty = bot_difficulty
        opener = manager._solo_round_opener(0)
        manager.start_game(target_score, starting_seat=opener)
        return manager

    @classmethod
    def create_mp(
        cls,
        room_id: str,
        target_score: int,
        store: "GameStore",
        starting_seat: int = 0,
    ) -> "GameManager":
        """Create a fresh 1v1 multiplayer game.

        The room blob's players array must already be populated by the lobby
        system before this is called; save() will preserve it.
        ``starting_seat`` controls which player (0 or 1) acts first.
        """
        manager = cls(room_id=room_id, store=store)
        manager.mode = "1v1"
        manager.start_game(target_score, starting_seat=starting_seat)
        return manager

    def _hand_seat_to_bot(self, seat: int) -> None:
        """Mark the seat as the bot's in the room blob, so its former owner loses access."""
        blob = self._store.get(self.room_id) if self._store else None
        if not blob:
            return
        for p in blob.get("players", []):
            if p.get("seat") == seat:
                p.update(
                    replaced_guest_id=p.get("guest_id"), guest_id="bot",
                    display_name=BOT_DEFAULT_NAME, is_bot=True, connected=True, sid=None,
                )
                p.pop("avatar_key", None)
                p.pop("avatar_url", None)
        blob["bot_replacement_seat"] = seat
        self._store.set(self.room_id, blob)

    def replace_with_bot(self, disconnected_seat: int) -> None:
        """Replace a disconnected player's seat with the bot AI.

        Converts the game from 1v1 to solo-style execution so the remaining
        human continues against the engine.  Called by the 30-second
        disconnection timeout task in sockets.py.
        """
        self.bot_replacement_seat = disconnected_seat
        self.mode = "solo"
        self.bot_id = disconnected_seat
        self.human_id = 1 - disconnected_seat
        self._hand_seat_to_bot(disconnected_seat)

        # If it is currently the replaced player's turn, prime the pending bot
        # turn so solo_bot_pipeline can compute and commit in the background.
        if (
            self.state is not None
            and self.state.current_player == disconnected_seat
            and not self.state.is_round_over
            and self.phase != GamePhase.CUT_DECISION
        ):
            self.phase = GamePhase.BOT_MOVING

        self._try_bot_opening_cut_solo()

        logger.info(
            "Seat %d replaced with bot  room=%.8s  remaining_human=%d",
            disconnected_seat, self.room_id, self.human_id,
        )
        self.save()
        if self.mode == "solo" and self.phase == GamePhase.BOT_MOVING:
            schedule_solo_bot_pipeline(self.room_id)

    # ------------------------------------------------------------------
    # Legacy shim — kept so existing call-sites that check for a saved
    # session still compile; always returns False under the new store
    # architecture (the game is auto-loaded by _get_manager()).
    # ------------------------------------------------------------------
    def resume_saved_session(self) -> bool:
        return False

    # ------------------------------------------------------------------
    # Personality helpers
    # ------------------------------------------------------------------

    def _get_bot_mood(self) -> str:
        """Return an emoji representing the bot's current mood."""
        if self.last_human_move and "chkobba" in (self.last_human_move or "").lower():
            return "😲"  # surprised: player just swept
        if self.pending_bot_move is not None:
            return "🎯"  # focused on playing
        if self.phase == GamePhase.BOT_MOVING or (
            self.state is not None and self.state.current_player == self.bot_id
        ):
            return "🤔"  # thinking
        if self.state is not None:
            bot_caps  = len(self.state.players[self.bot_id].captured_cards)
            hum_caps  = len(self.state.players[self.human_id].captured_cards)
            if bot_caps > hum_caps + 4:
                return "😏"  # smug
        return "😐"  # default focused

    def _queue_commentary(self, event: str, seat: int = 0) -> None:
        """Stage a commentary toast; *seat* is who scored or won."""
        self.pending_commentary = event
        self.commentary_seat = seat

    def _commentary_for(self, viewer_seat: int) -> str | None:
        event = self.pending_commentary
        if event is None:
            return None
        mine = viewer_seat == self.commentary_seat
        if event == "chkobba":
            event = "chkobba_mine" if mine else "chkobba_theirs"
        elif event == "round":
            event = "round_won" if mine else "round_lost"
        return {"key": "commentary." + event} if event in _COMMENTARY_EVENTS else None

    def _record_move_text(self, seat: int, move: Move) -> None:
        """last_human_* holds seat 0's latest move and last_bot_* seat 1's."""
        if seat == 0:
            self.last_human_move = describe_move(move)
        else:
            self.last_bot_move = describe_move(move)

    def _record_move_action(self, seat: int, move: Move) -> None:
        if seat == 0:
            self.last_human_action = move_action(move)
        else:
            self.last_bot_action = move_action(move)

    def _compute_round_breakdown(self) -> list[dict]:
        """Build the per-category scoring rows for the notebook scorecard."""
        if self.state is None:
            return []
        # "you" = seat 0 and "bot" = seat 1; view_data() flips them for seat 1.
        p0, p1 = self.state.players[0], self.state.players[1]
        rows: list[dict] = []

        c0, c1 = len(p0.captured_cards), len(p1.captured_cards)
        # Labels are text keys + numbers; view_data() swaps them for seat 1.
        rows.append({
            "label": {"key": "score.most_cards_count", "params": {"a": c0, "b": c1}},
            "label_swapped": {"key": "score.most_cards_count", "params": {"a": c1, "b": c0}},
            "you": 1 if c0 > c1 else 0,
            "bot": 1 if c1 > c0 else 0,
        })

        den0 = sum(1 for c in p0.captured_cards if c.suit == Suit.DENARI)
        den1 = sum(1 for c in p1.captured_cards if c.suit == Suit.DENARI)
        rows.append({
            "label": {"key": "score.most_dinari_count", "params": {"a": den0, "b": den1}},
            "label_swapped": {"key": "score.most_dinari_count", "params": {"a": den1, "b": den0}},
            "you": 1 if den0 > den1 else 0,
            "bot": 1 if den1 > den0 else 0,
        })

        seven_d = Card(Suit.DENARI, Rank.SEVEN)
        rows.append({
            "label": {"key": "score.seven_dinari"},
            "you": 1 if seven_d in p0.captured_cards else 0,
            "bot": 1 if seven_d in p1.captured_cards else 0,
        })

        b0, b1 = tunisian_barmila_points(p0.captured_cards, p1.captured_cards)
        rows.append({"label": {"key": "score.barmila"}, "you": b0, "bot": b1})

        rows.append({
            "label": {"key": "score.chkobbas"},
            "you": p0.chkobbas,
            "bot": p1.chkobbas,
        })
        return rows

    def _remove_card_from_slots(self, card: Card) -> None:
        """Mark the first matching slot as empty."""
        for i, slot in enumerate(self.table_slots):
            if slot == card:
                self.table_slots[i] = None
                return

    @staticmethod
    def _init_table_slots() -> list[Card | None]:
        return [None] * TABLE_INITIAL_SLOT_COUNT

    @staticmethod
    def _column_fill_priority(col_index: int) -> int:
        if col_index < len(TABLE_COLUMN_PRIORITIES):
            return TABLE_COLUMN_PRIORITIES[col_index]
        return 10 + col_index

    def _ensure_slot_index(self, idx: int) -> None:
        if idx >= len(self.table_slots):
            self.table_slots.extend([None] * (idx + 1 - len(self.table_slots)))

    def _first_empty_slot_by_priority(self) -> int | None:
        """Return the empty slot index with lowest column priority (top before bottom)."""
        num_cols = max(TABLE_INITIAL_COLUMNS, (len(self.table_slots) + 1) // 2)
        candidates: list[tuple[int, int, int, int]] = []
        for j in range(num_cols):
            pri = self._column_fill_priority(j)
            for half in (0, 1):
                idx = 2 * j + half
                self._ensure_slot_index(idx)
                if self.table_slots[idx] is None:
                    candidates.append((pri, j, half, idx))
        if not candidates:
            return None
        candidates.sort(key=lambda t: (t[0], t[1], t[2]))
        return candidates[0][3]

    def _populate_table_slots_from_cards(self, cards: list[Card]) -> None:
        """Lay out table cards into the five-column grid using fill priority."""
        self.table_slots = self._init_table_slots()
        for card in cards:
            self._place_card_in_slots(card, "deal")

    def _place_card_in_slots(self, card: Card, played_by: str = 'deal') -> int:
        """Place the card in the highest-priority empty slot (see TABLE_COLUMN_PRIORITIES).

        Slots are paired per column: indices ``2*j`` and ``2*j+1`` are top/bottom of
        column ``j`` (0 = left, 2 = center). Opening deal keeps the center column
        empty until inner columns are filled. ``played_by`` is kept for callers.
        Returns the slot index used.
        """
        idx = self._first_empty_slot_by_priority()
        if idx is None:
            self.table_slots.extend([None, None])
            idx = len(self.table_slots) - 2
        self.table_slots[idx] = card
        return idx

    def _sync_table_slots_after_move(self, move: Move, played_by: str = 'deal') -> None:
        """Update UI slots to preserve table positions across captures."""
        if move.is_capture:
            for captured in move.captured_cards:
                self._remove_card_from_slots(captured)
        else:
            self._place_card_in_slots(move.played_card, played_by)

        # Safety: if slot cards don't match real table cards, rebuild with column priority.
        slot_cards = [c for c in self.table_slots if c is not None]
        if self.state is not None and sorted(slot_cards, key=str) != sorted(self.state.table_cards, key=str):
            self._populate_table_slots_from_cards(list(self.state.table_cards))

    def _is_human_turn(self, seat: int | None = None) -> bool:
        """Check if it's the specified seat's turn to move.

        If *seat* is None, defaults to ``self.human_id`` (solo-mode behaviour).
        For multiplayer, pass the viewer's seat.
        """
        check_seat = self.human_id if seat is None else seat
        return (
            self.phase == GamePhase.PLAYING_HUMAN
            and self.state is not None
            and self.pending_bot_move is None
            and self.state.current_player == check_seat
        )

    def _apply_human_move(self, move_index: int) -> None:
        """Apply a human move by index from legal moves list. Includes detailed validation logging."""
        if self.phase not in (GamePhase.PLAYING_HUMAN, GamePhase.BOT_MOVING):
            logger.warning("Attempted move during phase: %s", self.phase)
            self.messages.append("Game is over.")
            return
            
        if self.state is None:
            logger.warning("Attempted move with no active game state")
            self.messages.append("Game is over.")
            return
            
        if not self._is_human_turn():
            logger.warning("Move attempt on non-human turn. Current player: %s", 
                          self.state.current_player if self.state else "None")
            self.messages.append("Not your turn!")
            return
            
        legal = self.state.legal_moves()
        if not (0 <= move_index < len(legal)):
            logger.warning("Invalid move index %d (legal moves: %d)", move_index, len(legal))
            self.messages.append("Invalid move index.")
            return
            
        move = legal[move_index]
        logger.info("Human player executing move: %s (index %d of %d)", 
                   describe_move(move), move_index, len(legal))
        self._execute_human_move(move)

    def _apply_selected_move(
        self, hand_index: int, table_indices: list[int], seat: int | None = None
    ) -> bool:
        """Apply a move built from user-selected cards.

        *seat* identifies the acting player (0 or 1).  Defaults to
        ``self.human_id`` for backward-compat with solo mode.
        Returns True if move was applied, False if invalid.
        """
        acting_seat = self.human_id if seat is None else seat

        if self.phase == GamePhase.CUT_DECISION:
            flash("cut_first")
            return False

        if self.phase not in (GamePhase.PLAYING_HUMAN, GamePhase.BOT_MOVING):
            logger.warning("Attempted selected move during phase: %s", self.phase)
            flash("game_over")
            return False
            
        if self.state is None:
            logger.warning("Attempted selected move with no active game state")
            flash("game_over")
            return False
            
        if not self._is_human_turn(acting_seat):
            logger.warning("Selected move attempt on non-human turn (seat=%s)", acting_seat)
            flash("not_your_turn")
            return False

        player = self.state.players[acting_seat]

        # Validate hand index
        if not (0 <= hand_index < len(player.hand)):
            logger.warning("Invalid hand index %d (hand size: %d)", hand_index, len(player.hand))
            flash("invalid_hand_selection")
            return False

        played_card = player.hand[hand_index]

        # Validate table indices
        invalid_table_idx = [i for i in table_indices if i < 0 or i >= len(self.state.table_cards)]
        if invalid_table_idx:
            logger.warning("Invalid table indices %s (table size: %d)", 
                          invalid_table_idx, len(self.state.table_cards))
            flash("invalid_table_selection")
            return False

        captured_cards = [self.state.table_cards[i] for i in table_indices]

        # Build the selected move
        selected_move = Move(played_card=played_card, captured_cards=tuple(captured_cards))

        # Find matching legal move (set comparison for captured cards)
        legal = self.state.legal_moves()
        matching = None
        for legal_move in legal:
            if (
                legal_move.played_card == selected_move.played_card
                and set(legal_move.captured_cards) == set(selected_move.captured_cards)
            ):
                matching = legal_move
                break

        if matching is None:
            logger.warning(
                "Selected move not in legal moves. Played: %s, Captured: %s (legal moves: %d)",
                card_to_str(played_card),
                [card_to_str(c) for c in captured_cards],
                len(legal),
            )
            flash("illegal_move")
            return False

        logger.info("Human player executing selected move: %s", describe_move(matching))
        self._execute_human_move(matching, seat=acting_seat)
        return True

    def _execute_human_move(self, move: Move, seat: int | None = None) -> None:
        """Execute a validated human move.

        For solo mode: queues a bot move afterwards.
        For 1v1 mode: simply switches turn (no bot).
        *seat* defaults to ``self.human_id`` for backward-compat.
        """
        acting_seat = self.human_id if seat is None else seat
        # Slot placement: seat 0 → 'human' (bottom row), seat 1 → 'bot' (top row).
        slot_side = 'human' if acting_seat == 0 else 'bot'

        self._record_move_text(acting_seat, move)
        self._record_move_action(acting_seat, move)
        before_chk = self.state.players[acting_seat].chkobbas
        self.state.apply_move(move)
        if self.state.players[acting_seat].chkobbas > before_chk:
            self._queue_commentary("chkobba", acting_seat)
        self._sync_table_slots_after_move(move, slot_side)
        self.messages.append(f"Seat {acting_seat} {describe_move(move)}.")

        # Track played table card for animation
        if not move.is_capture:
            self.last_played_card = card_to_str(move.played_card)
            self.last_played_by = slot_side
            self.last_human_played_table_index = None
            for i, slot in enumerate(self.table_slots):
                if slot == move.played_card:
                    self.last_human_played_table_index = i
                    break

        # Check if round ended
        if self.state.is_round_over:
            self._finish_round()
            return

        if self.mode == "solo":
            self.phase = GamePhase.BOT_MOVING
        else:
            self.phase = GamePhase.PLAYING_HUMAN
        self.save()
        if self.mode == "solo" and self.phase == GamePhase.BOT_MOVING:
            schedule_solo_bot_pipeline(self.room_id)

    def compute_bot_move(self) -> bool:
        """Run heuristic AI and store the pending bot move (call off the request thread)."""
        if self.state is None or self.phase not in (GamePhase.BOT_MOVING, GamePhase.PLAYING_BOT):
            logger.warning("compute_bot_move called during invalid phase: %s", self.phase)
            return False
        if self.state.current_player != self.bot_id:
            logger.warning(
                "Unexpected turn state: current player is %s, not bot %s",
                self.state.current_player,
                self.bot_id,
            )
            self.messages.append("Unexpected turn state.")
            return False

        move = _choose_bot_move(self.state, getattr(self, "bot_difficulty", "hard"))
        self.pending_bot_move = move
        self._record_move_text(self.bot_id, move)
        self.pending_bot_played_card = card_to_str(move.played_card)
        self.pending_bot_is_capture = move.is_capture
        self.pending_bot_is_chkobba = (
            move.is_capture and len(move.captured_cards) == len(self.state.table_cards)
        )

        self.pending_bot_captured_indices = []
        used: set[int] = set()
        for cap_card in move.captured_cards:
            for i, t_card in enumerate(self.state.table_cards):
                if t_card == cap_card and i not in used:
                    self.pending_bot_captured_indices.append(i)
                    used.add(i)
                    break
        return True

    def commit_bot_move(self) -> None:
        """Apply the pending bot move after animation delay."""
        if self.pending_bot_move is None or self.state is None:
            return

        if not self.pending_bot_move.is_capture:
            self.last_played_card = card_to_str(self.pending_bot_move.played_card)
            self.last_played_by = "human" if self.bot_id == 0 else "bot"
        before_chk = self.state.players[self.bot_id].chkobbas
        self._record_move_action(self.bot_id, self.pending_bot_move)
        self.state.apply_move(self.pending_bot_move)
        if self.state.players[self.bot_id].chkobbas > before_chk:
            self._queue_commentary("chkobba", self.bot_id)
        self._sync_table_slots_after_move(
            self.pending_bot_move, 'human' if self.bot_id == 0 else 'bot'
        )
        self.messages.append(f"Bot {describe_move(self.pending_bot_move)}.")
        self.pending_bot_move = None
        self.pending_bot_captured_indices = []
        self.pending_bot_played_card = None
        self.pending_bot_is_capture = False
        self.last_human_played_table_index = None

        if self.state.is_round_over:
            self._finish_round()
        else:
            # Bot move is done; hand control back to the human player.
            self.phase = GamePhase.PLAYING_HUMAN
            self.save()

    def _finish_round(self) -> None:
        """End the round, update match scores, check for match winner."""
        self.round_breakdown = self._compute_round_breakdown()
        round_points = self.state.round_points()
        from services.stats import add_feats, round_feats
        self.match_feats = add_feats(self.match_feats, round_feats(self.state))
        self.final_points = round_points
        self.match_scores[0] += round_points[0]
        self.match_scores[1] += round_points[1]
        if self.state is not None:
            self.state.match_scores[0] = self.match_scores[0]
            self.state.match_scores[1] = self.match_scores[1]
        # Stage round-end commentary (chkobba events take priority)
        if self.pending_commentary is None:
            diff = abs(round_points[0] - round_points[1])
            if diff <= 1:
                self._queue_commentary("close_call")
            else:
                self._queue_commentary("round", 0 if round_points[0] > round_points[1] else 1)
        
        # Track round for persistence
        self.round_history.append((round_points[0], round_points[1]))

        logger.info("Round finished. Points: You %d - Bot %d. Match total: %d - %d",
                   round_points[0], round_points[1],
                   self.match_scores[0], self.match_scores[1])

        self.messages.append(
            f"Round: You {round_points[0]} - Bot {round_points[1]}"
        )
        self.messages.append(
            f"Match: You {self.match_scores[0]} - Bot {self.match_scores[1]}"
        )

        ts = _coerce_target_score(self.target_score)
        match_points_capped = False
        if ts is not None:
            match_points_capped = self.match_scores[0] >= ts or self.match_scores[1] >= ts
        else:
            logger.error(
                "Round ended but target_score is unset; match will not auto-end. room=%s match=%s",
                self.room_id,
                self.match_scores,
            )

        # A tie at or above the target is played off with another round.
        if match_points_capped and self.match_scores[0] != self.match_scores[1]:
            self.phase = GamePhase.MATCH_OVER
            self.match_winner = 0 if self.match_scores[0] > self.match_scores[1] else 1
            logger.info("Match over. Seat %d wins %s", self.match_winner, self.match_scores)

            # Save match to database
            self._persist_match()
            self._record_stats_match_over()
            self._conn_game_over()
            # Persist final state so the user sees the match-over screen
            # after a page reload; admin cleanup removes it after TTL.
            self.save()
            return

        self.phase = GamePhase.ROUND_OVER
        self.save()
        
    def _guest_identity_for_persist(self) -> tuple[str, str]:
        """Resolve guest id + display name (works in HTTP and socket background tasks)."""
        guest_id = ""
        display_name = "Guest"
        try:
            guest_id = session.get("guest_id", "") or ""
            display_name = session.get("display_name", "Guest") or "Guest"
        except RuntimeError:
            pass
        if self._store and self.room_id and self.room_id != "__no_room__":
            blob = self._store.get(self.room_id)
            if blob:
                for p in blob.get("players", []):
                    if not p.get("is_bot"):
                        guest_id = p.get("guest_id") or guest_id
                        display_name = p.get("display_name") or display_name
                        break
        return guest_id, display_name

    # ── Player stats (services/stats.py): recorded here, at the end only ──
    def _match_key(self) -> str:
        return f"{self.room_id}:{int(self.match_start_time or 0)}"

    def _seat_players(self) -> dict[int, dict]:
        blob = self._store.get(self.room_id) if (self._store and self.room_id) else None
        return {int(p.get("seat", i)): p for i, p in enumerate((blob or {}).get("players", []))}

    def _ranked(self) -> bool:
        """The game scores on the weekly leaderboard: a 1v1 from "Find a game"
        or an open lobby table, never a friends table (services/leaderboard.py)."""
        blob = self._store.get(self.room_id) if (self._store and self.room_id) else None
        return self.mode == "1v1" and (blob or {}).get("source") in ("matchmaking", "lobby")

    def _friends(self) -> bool:
        """A friends table (an invite link or a friend's table): the daily missions ask for one."""
        blob = self._store.get(self.room_id) if (self._store and self.room_id) else None
        return self.mode == "1v1" and (blob or {}).get("source") not in ("matchmaking", "lobby")

    def _feats(self, seat: int) -> dict | None:
        return self.match_feats[seat] if 0 <= seat < len(self.match_feats) else None

    def _result_for(self, seat: int) -> str:
        if self.match_winner is None:
            return "D"
        return "W" if self.match_winner == seat else "L"

    def _record_stats_match_over(self) -> None:
        """A match just ended normally: record it for every human in it."""
        from services.stats import record_game
        try:
            dur = int(time() - self.match_start_time) if self.match_start_time else None
            sc = list(self.match_scores)
            seats = self._seat_players()
            if self.mode == "1v1":
                for seat in (0, 1):
                    me, opp = seats.get(seat) or {}, seats.get(1 - seat) or {}
                    _later(record_game, me.get("guest_id", ""), match_key=self._match_key(), mode="1v1",
                                category="online", opponents=[opp.get("display_name") or "Opponent"], opponent_bots=[False],
                                my_score=sc[seat], opp_score=sc[1 - seat],
                                result=self._result_for(seat), duration_s=dur, feats=self._feats(seat),
                                ranked=self._ranked(), opp_ids=[opp.get("guest_id") or ""], friends=self._friends())
            elif self.mode == "solo" and self.bot_replacement_seat is None:
                # (A game whose opponent left was already recorded when they left.)
                gid, _name = self._guest_identity_for_persist()
                bot = (seats.get(self.bot_id) or {}).get("display_name") or BOT_DEFAULT_NAME
                _later(record_game, gid, match_key=self._match_key(), mode="solo", category="bot",
                            opponents=[bot], opponent_bots=[True], my_score=sc[self.human_id], opp_score=sc[self.bot_id],
                            result=self._result_for(self.human_id), duration_s=dur,
                            feats=self._feats(self.human_id), bot_level=self.bot_difficulty)
        except Exception:
            logger.exception("stats: match-over record failed  room=%.8s", self.room_id)

    def _conn_game_over(self) -> None:
        """Connection health: this match's disconnects and reconnects (services/conn_health.py)."""
        try:
            from services import conn_health
            blob = self._store.get(self.room_id) if (self._store and self.room_id) else None
            if blob:
                conn_health.game_over(blob)
                self._store.set(self.room_id, blob)
        except Exception:
            logger.exception("conn_health: game over not counted  room=%.8s", self.room_id)

    def in_progress(self) -> bool:
        return (self.state is not None and self.match_start_time is not None
                and self.phase not in (GamePhase.MENU, GamePhase.MATCH_OVER))

    def record_abandon(self, leaver_seat: int, uncounted: bool | None = None) -> None:
        """A player left a game in progress: a loss for them. In online 1v1 the
        player who stayed gets the win (forfeit); the rest of their game is
        against the bot and is not counted again."""
        if not self.in_progress():
            return
        from services.stats import record_game
        try:
            dur = int(time() - self.match_start_time)
            sc = list(self.match_scores)
            seats = self._seat_players()
            if self.mode == "1v1":
                for seat in (0, 1):
                    me, opp = seats.get(seat) or {}, seats.get(1 - seat) or {}
                    left = seat == leaver_seat
                    _later(record_game, me.get("guest_id", ""), match_key=self._match_key(), mode="1v1",
                                category="online", opponents=[opp.get("display_name") or "Opponent"], opponent_bots=[False],
                                my_score=sc[seat], opp_score=sc[1 - seat],
                                result="L" if left else "W", duration_s=dur,
                                abandoned=left, forfeit_win=not left, feats=self._feats(seat),
                                ranked=self._ranked(), opp_ids=[opp.get("guest_id") or ""], friends=self._friends())
            elif self.mode == "solo" and self.bot_replacement_seat is None and leaver_seat == self.human_id:
                gid, _name = self._guest_identity_for_persist()
                bot = (seats.get(self.bot_id) or {}).get("display_name") or BOT_DEFAULT_NAME
                _later(record_game, gid, match_key=self._match_key(), mode="solo", category="bot",
                            opponents=[bot], opponent_bots=[True], my_score=sc[self.human_id], opp_score=sc[self.bot_id],
                            result="L", duration_s=dur, abandoned=True, feats=self._feats(self.human_id),
                            uncounted=uncounted, bot_level=self.bot_difficulty)
        except Exception:
            logger.exception("stats: abandon record failed  room=%.8s", self.room_id)

    def _persist_match(self) -> None:
        """Save the completed match to the database."""
        if self.match_start_time is None or self.target_score is None:
            logger.warning("Cannot persist match: missing start time or target score")
            return

        # Personal history page (mp_matches) — solo and multiplayer.
        guest_id, display_name = self._guest_identity_for_persist()
        if not guest_id or self.room_id in ("", "__no_room__"):
            return

        from models.db import record_match

        if self.mode == "solo":
            players_for_db = sorted(
                [
                    {"guest_id": guest_id, "display_name": display_name, "seat": self.human_id},
                    {"guest_id": "bot", "display_name": BOT_DEFAULT_NAME, "seat": self.bot_id},
                ],
                key=lambda p: p["seat"],
            )
            winner_guest_id: str | None
            if self.match_winner == self.human_id:
                winner_guest_id = guest_id
            elif self.match_winner == self.bot_id:
                winner_guest_id = "bot"
            else:
                winner_guest_id = None
            try:
                _later(record_match,
                    room_id=self.room_id,
                    mode="solo",
                    players=players_for_db,
                    scores=list(self.match_scores),
                    winner_guest_id=winner_guest_id,
                )
            except Exception as e:
                logger.error("Failed to record solo match history: %s", e)

    def _view_data_cut_phase(self, viewer_seat: int, debug: bool, is_solo: bool) -> dict:
        """Snapshot while waiting for the cutter to choose keep vs discard."""
        assert self.state is not None and self.opening_cut_index is not None
        my_id = viewer_seat
        opp_id = 1 - viewer_seat
        human = self.state.players[my_id]
        opp = self.state.players[opp_id]
        cut_card_obj = self.state.deck[self.opening_cut_index]
        cut_str = card_to_str(cut_card_obj)
        is_cutter = my_id == self.state.current_player

        opp_name = BOT_DEFAULT_NAME
        opp_mood = self._get_bot_mood() if is_solo else "😐"
        room_blob = self._store.get(self.room_id) if self._store else None
        if not is_solo and room_blob:
            opp_p = _player_at_seat(room_blob, opp_id)
            if opp_p:
                opp_name = opp_p.get("display_name") or ""

        return {
            "show_start_screen": False,
            "awaiting_cut_choice": True,
            "cut_card": cut_str if is_cutter else None,
            "is_opening_cutter": is_cutter,
            "debug": debug,
            "debug_data": {},
            "capture_map": {},
            "target_score": self.target_score,
            "match_scores": self.match_scores,
            "match_over": self.phase == GamePhase.MATCH_OVER,
            "match_winner": self.match_winner,
            "show_next_round": False,
            "has_pending_bot": False,
            "opp_first_js_deal": False,
            "last_human_played_table_index": None,
            "pending_bot_captured_indices": [],
            "pending_bot_played_card": None,
            "pending_bot_is_capture": False,
            "pending_bot_is_chkobba": False,
            "last_played_card": None,
            "last_played_by": None,
            "table_cards": [],
            "table_slots": [],
            "human_hand": [],
            "human_captured_count": len(human.captured_cards),
            "human_chkobbas": human.chkobbas,
            "human_is_current": is_cutter,
            "bot_name": opp_name,
            "bot_mood": opp_mood,
            "bot_avatar_url": _opponent_avatar_url(
                room_blob, opp_id, is_solo=is_solo, opp_name=opp_name
            ),
            **_opponent_ui_fields(
                room_blob, opp_id, is_solo=is_solo, opp_name=opp_name
            ),
            "bot_hand_count": len(opp.hand),
            "bot_captured_count": len(opp.captured_cards),
            "bot_chkobbas": opp.chkobbas,
            "move_buttons": [],
            "round_over": False,
            "last_human_action": self.last_human_action,
            "last_bot_action": self.last_bot_action,
            "final_points": self.final_points,
            "round_breakdown": self.round_breakdown,
            "commentary_toast": self._commentary_for(viewer_seat),
            "deck_remaining": len(self.state.deck),
            "round_moves_played": 0,
            "room_id": self.room_id,
            "my_seat": viewer_seat,
            "game_mode": self.mode,
            "game_active": True,
            "round_end_sweep": None,
        }

    @staticmethod
    def _from_seat(view: dict, viewer_seat: int) -> dict:
        """Re-orient seat-ordered fields so "you" is always the viewer."""
        view["match_scores"] = list(view["match_scores"])
        if viewer_seat != 1:
            return view
        view["match_scores"].reverse()
        if view.get("final_points"):
            view["final_points"] = list(view["final_points"])[::-1]
        if view.get("match_winner") is not None:
            view["match_winner"] = 1 - view["match_winner"]
        view["round_breakdown"] = [
            {**row, "label": row.get("label_swapped", row["label"]),
             "you": row["bot"], "bot": row["you"]}
            for row in view.get("round_breakdown") or []
        ]
        for mine, theirs in (("last_human_move", "last_bot_move"),
                             ("last_human_action", "last_bot_action")):
            view[mine], view[theirs] = view.get(theirs), view.get(mine)
        side = {"human": "bot", "bot": "human"}
        view["last_played_by"] = side.get(view.get("last_played_by"), view.get("last_played_by"))
        return view

    def view_data(self, viewer_seat: int | None = None) -> dict:
        """Build a dict for the Jinja template / SocketIO state snapshot.

        *viewer_seat* (0 or 1) controls the perspective and defaults to the
        human's seat (seat 1 after seat 0 was replaced by the bot):
          0 → player 0's hand is shown as "human_hand"
          1 → player 1's hand is shown as "human_hand" (multiplayer player 1)
        The "bot" fields always represent the *opponent* from the viewer's POV.
        """
        is_solo = (self.mode == "solo")
        debug = app.config["DEBUG_MODE"] and is_solo  # debug data reveals the other hand
        if viewer_seat is None:
            viewer_seat = self.human_id

        # Start screen (no active game yet)
        if self.state is None:
            return {
                "show_start_screen": True,
                "target_scores": TARGET_SCORES,
                "debug": debug,
                "match_scores": [0, 0],
                "target_score": None,
                "has_saved_session": False,
                "room_id": self.room_id,
                "my_seat": viewer_seat,
                "game_mode": self.mode,
            }

        if self.phase == GamePhase.CUT_DECISION and self.opening_cut_index is not None:
            cut_view = self._from_seat(
                self._view_data_cut_phase(viewer_seat, debug, is_solo), viewer_seat
            )
            cut_view["turn"] = self.turn_view(viewer_seat)
            return cut_view

        my_id  = viewer_seat
        opp_id = 1 - viewer_seat

        # Leftover table cards swept to the last capturer (for client animation).
        # Not persisted, so it only appears in views built right after the final move.
        round_end_sweep_view: dict | None = None
        if self.state.round_end_sweep is not None:
            recv_seat, swept = self.state.round_end_sweep
            round_end_sweep_view = {
                "receiver_seat": recv_seat,
                "to_human_side": recv_seat == my_id,
                "cards": [card_to_str(c) for c in swept],
            }

        human = self.state.players[my_id]
        opp   = self.state.players[opp_id]

        legal = self.state.legal_moves()
        move_buttons = []
        if self._is_human_turn(my_id):
            for i, move in enumerate(legal):
                if move.is_capture:
                    cap = ", ".join(card_to_str(c) for c in move.captured_cards)
                    label = f"{card_to_str(move.played_card)} → capture [{cap}]"
                else:
                    label = f"{card_to_str(move.played_card)} → table"
                move_buttons.append({"index": i, "label": label})

        # Capture map: hand_index -> list of {table_indices, is_capture}
        capture_map = {}
        if self._is_human_turn(my_id):
            for move in legal:
                hand_idx, table_idxs = _move_to_indices(self.state, move, my_id)
                capture_map.setdefault(hand_idx, []).append({
                    "table_indices": table_idxs,
                    "is_capture": move.is_capture,
                })

        # Opponent display name — use real name from room blob for multiplayer.
        opp_name = BOT_DEFAULT_NAME
        opp_mood = self._get_bot_mood() if is_solo else "😐"
        room_blob = self._store.get(self.room_id) if self._store else None
        if not is_solo and room_blob:
            opp_p = _player_at_seat(room_blob, opp_id)
            if opp_p:
                opp_name = opp_p.get("display_name") or ""

        # Debug info
        debug_data = {}
        if debug:
            debug_data = {
                "all_legal_moves": [describe_move(m) for m in legal],
                "current_player": self.state.current_player,
                "deck_count": len(self.state.deck),
                "table_count": len(self.state.table_cards),
                "last_capturer": self.state.last_capturer,
                "bot_hand": [card_to_str(c) for c in opp.hand],
            }

        # Map each visual slot → compact table index for move validation.
        slot_table_indices: list[int | None] = [None] * len(self.table_slots)
        used_slots: set[int] = set()
        for table_idx, table_card in enumerate(self.state.table_cards):
            for slot_idx, slot_card in enumerate(self.table_slots):
                if slot_idx in used_slots:
                    continue
                if slot_card == table_card:
                    slot_table_indices[slot_idx] = table_idx
                    used_slots.add(slot_idx)
                    break

        # Pending-bot fields are only meaningful in solo mode.
        has_pending_bot        = is_solo and (self.pending_bot_move is not None)
        bot_computing          = (
            is_solo
            and self.phase == GamePhase.BOT_MOVING
            and self.pending_bot_move is None
            and self.state is not None
            and self.state.current_player == self.bot_id
        )
        pending_bot_played_card    = self.pending_bot_played_card if is_solo else None
        pending_bot_captured_idxs  = self.pending_bot_captured_indices if is_solo else []
        pending_bot_is_capture     = self.pending_bot_is_capture if is_solo else False
        pending_bot_is_chkobba     = self.pending_bot_is_chkobba if is_solo else False

        human_is_current = self.state.current_player == my_id

        # Solo: bot leads with a pending *opening* move — client runs empty-board → deal animation.
        # Must be gated on move_history == 0 so mid-round bot turns (also BOT_MOVING + pending)
        # do not flip SSR / flags, and so a follow-up state_snapshot (e.g. vd_pending) does not
        # look like a "fresh deal" client-side (isDeal false) and repaint the full board.
        opp_first_js_deal = bool(
            is_solo
            and has_pending_bot
            and not human_is_current
            and len(human.hand) > 0
            and len(opp.hand) > 0
            and len(self.state.move_history) == 0
        )

        view = {
            "show_start_screen": False,
            "debug": debug,
            "debug_data": debug_data,
            "capture_map": capture_map,
            "target_score": self.target_score,
            "match_scores": self.match_scores,
            "match_over": self.phase == GamePhase.MATCH_OVER,
            "match_winner": self.match_winner,
            # The results screen's highlights: this player's Chkobbas and 7aya in the match.
            "my_match_feats": self._feats(my_id) if self.phase == GamePhase.MATCH_OVER else None,
            "match_difficulty": getattr(self, "bot_difficulty", "hard"),     # "Play again": the same game
            "show_next_round": self.phase == GamePhase.ROUND_OVER,
            "has_pending_bot": has_pending_bot,
            "bot_computing": bot_computing,
            "opp_first_js_deal": opp_first_js_deal,
            "last_human_played_table_index": self.last_human_played_table_index,
            "pending_bot_captured_indices": pending_bot_captured_idxs,
            "pending_bot_played_card": pending_bot_played_card,
            "pending_bot_is_capture": pending_bot_is_capture,
            "pending_bot_is_chkobba": pending_bot_is_chkobba,
            "last_played_card": self.last_played_card,
            "last_played_by": self.last_played_by,

            # Table
            "table_cards": [card_to_str(c) for c in self.state.table_cards],
            "table_slots": [
                {
                    "card": card_to_str(c) if c is not None else None,
                    "table_index": slot_table_indices[i],
                }
                for i, c in enumerate(self.table_slots)
            ],

            # Viewer's hand ("human")
            "human_hand": [card_to_str(c) for c in human.hand],
            "human_captured_count": len(human.captured_cards),
            "human_chkobbas": human.chkobbas,
            "human_is_current": human_is_current,

            # Opponent ("bot" slot — could be the actual bot or the other human)
            "bot_name": opp_name,
            "bot_mood": opp_mood,
            "bot_avatar_url": _opponent_avatar_url(
                room_blob, opp_id, is_solo=is_solo, opp_name=opp_name
            ),
            **_opponent_ui_fields(
                room_blob, opp_id, is_solo=is_solo, opp_name=opp_name
            ),
            "bot_hand_count": len(opp.hand),
            "bot_captured_count": len(opp.captured_cards),
            "bot_chkobbas": opp.chkobbas,

            # Moves
            "move_buttons": move_buttons,
            "round_over": self.phase in (GamePhase.ROUND_OVER, GamePhase.MATCH_OVER),

            # Messages
            "last_human_action": self.last_human_action,
            "last_bot_action": self.last_bot_action,

            # Final score
            "final_points": self.final_points,
            "round_breakdown": self.round_breakdown,

            # Commentary toast (consumed once per page render)
            "commentary_toast": self._commentary_for(viewer_seat),

            # Meta
            "deck_remaining": len(self.state.deck),

            # Plays this round — client uses 0 vs >0 to tell opening deal from mid-round hand refresh.
            "round_moves_played": len(self.state.move_history),

            # SocketIO routing
            "room_id": self.room_id,
            "my_seat": viewer_seat,
            "game_mode": self.mode,

            "awaiting_cut_choice": False,
            "cut_card": None,
            "is_opening_cutter": False,
            "game_active": True,
            "round_end_sweep": round_end_sweep_view,
            "turn": self.turn_view(viewer_seat, room_blob),
            "round_wait": self.round_wait_view(viewer_seat, room_blob),
            "opening_deal": self._opening_deal_view(viewer_seat),
        }
        return self._from_seat(view, viewer_seat)


def schedule_solo_bot_pipeline(room_id: str) -> None:
    """Run bot AI in a Socket.IO background task (non-blocking for HTTP and socket)."""
    if not room_id or room_id == "__no_room__":
        return
    from ui.sockets import solo_bot_pipeline

    socketio.start_background_task(solo_bot_pipeline, room_id, app.game_store)


# ---------------------------------------------------------------------------
# Store-aware session helpers
# ---------------------------------------------------------------------------

def _get_solo_room_id() -> str:
    """Return the solo room_id for this browser session, creating one if absent."""
    room_id = session.get("solo_room_id")
    if not room_id:
        room_id = secrets.token_hex(16)
        session["solo_room_id"] = room_id
    return room_id


def _get_manager() -> GameManager:
    """Load the current game from the store, or return a fresh MENU manager.

    If the store has the room, the game is resumed transparently.
    If the room has expired or the user has no session, shows the start screen.
    """
    room_id = session.get("solo_room_id")
    if room_id:
        try:
            return GameManager.load(room_id, app.game_store)
        except RoomNotFoundError:
            # Room expired in the store — clear the stale session key.
            session.pop("solo_room_id", None)
    # No room or expired → fresh manager shows the start screen.
    return GameManager(room_id="__no_room__", store=app.game_store)


@contextmanager
def _locked_solo_manager():
    """Load this session's solo game and hold its room lock while changing it."""
    room_id = session.get("solo_room_id")
    if not room_id:
        yield _get_manager()
        return
    with app.game_store.room_lock(room_id):
        yield _get_manager()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

# Dev-only visual-review helpers (404 in production): start a ready-to-play
# game for this session so a headless browser can screenshot the board.
@app.route("/dev/shot")
def _dev_shot():
    if IS_PRODUCTION:
        return "", 404
    _ensure_guest_session()
    from models.guests import mark_profile_setup_done
    mark_profile_setup_done(session.get("guest_id", ""))
    mgr = GameManager.create(_get_solo_room_id(), 11, app.game_store)
    if mgr.state is not None:  # skip the cut ceremony → fully dealt board
        mgr.commit_opening_cut_choice(keep_cut=True, acting_seat=mgr.state.current_player)
    return redirect(url_for("index"))


@app.route("/dev/shothome")
def _dev_shot_home():
    if IS_PRODUCTION:
        return "", 404
    _ensure_guest_session()
    from models.guests import mark_profile_setup_done
    mark_profile_setup_done(session.get("guest_id", ""))
    session.pop("solo_room_id", None)   # fresh start screen
    return redirect(url_for("index"))


@app.route("/dev/shot2v2")
def _dev_shot_team():
    if IS_PRODUCTION:
        return "", 404
    _ensure_guest_session()
    from models.guests import mark_profile_setup_done
    mark_profile_setup_done(session.get("guest_id", ""))
    TeamGame.create(_team_room_id(), 11, "easy")
    return redirect(url_for("team_page"))



@app.route("/")
def index():
    if FLASK_DEBUG and not IS_PRODUCTION:
        # Local only: toggle debug panel via ?debug=1 or ?debug=0
        debug_param = request.args.get("debug")
        if debug_param == "1":
            app.config["DEBUG_MODE"] = True
        elif debug_param == "0":
            app.config["DEBUG_MODE"] = False

    # ?next_round=1 triggers auto-transition (used by "Next Round" button)
    if request.args.get("next_round") == "1":
        with _locked_solo_manager() as manager:
            if manager.state is not None and manager.phase == GamePhase.ROUND_OVER:
                manager.next_round()
    manager = _get_manager()
    ctx = manager.view_data()

    _apply_guest_profile(ctx)


    ctx["friends"] = _friends_list_for_session()
    from services.stats import get_prefs
    prefs = get_prefs(session.get("guest_id", ""))
    ctx["friends_target"] = int(prefs["friends_target"])
    ctx["bots_target"] = int(prefs["bots_target"])

    return render_template("index.html", **ctx)


    # /history route is defined later in the multiplayer section


@app.route("/move/<int:move_index>", methods=["POST"])
@rate_limited("game")
@csrf_protect
def move(move_index: int):
    with _locked_solo_manager() as manager:
        manager._apply_human_move(move_index)
    return redirect(url_for("index"))


@app.route("/play_selected", methods=["POST"])
@rate_limited("game")
@csrf_protect
def play_selected():
    hand_index_str = request.form.get("hand_index", "")
    table_indices_str = request.form.get("table_indices", "")

    try:
        hand_index = int(hand_index_str)
    except (ValueError, TypeError):
        flash("invalid_hand_selection")
        return redirect(url_for("index"))

    table_indices = []
    if table_indices_str:
        try:
            table_indices = [int(x) for x in table_indices_str.split(",") if x]
        except (ValueError, TypeError):
            flash("invalid_table_selection")
            return redirect(url_for("index"))

    with _locked_solo_manager() as manager:
        manager._apply_selected_move(hand_index, table_indices)
    return redirect(url_for("index"))


@app.route("/start", methods=["POST"])
@rate_limited("room_create")
@csrf_protect
def start():
    target_score = request.form.get("target_score", type=int)
    if target_score not in TARGET_SCORES:
        flash("invalid_target")
        return redirect(url_for("index"))
    _ensure_guest_session()
    _remember_target(session.get("guest_id", ""), "bots_target", target_score)
    opening_mode = request.form.get("opening_mode", "alternate")
    if opening_mode not in ("alternate", "human", "bot", "random"):
        opening_mode = "alternate"
    bot_difficulty = request.form.get("bot_difficulty", "hard")
    if bot_difficulty not in BOT_DIFFICULTIES:
        bot_difficulty = "hard"
    room_id = _get_solo_room_id()          # creates/reuses session entry
    _abandon_solo(room_id)                 # replacing a game in progress = leaving it
    GameManager.create(
        room_id, target_score, app.game_store,
        opening_mode=opening_mode, bot_difficulty=bot_difficulty,
    )
    return redirect(url_for("index"))


@app.route("/resume", methods=["POST"])
@csrf_protect
def resume():
    # Game state is now auto-resumed from the store by _get_manager()
    # on every GET /.  This route is kept for backward-compat with any
    # existing "Resume" button in the template.
    return redirect(url_for("index"))


@app.route("/commit_bot", methods=["POST"])
@rate_limited("game")
@csrf_protect
def commit_bot():
    with _locked_solo_manager() as manager:
        manager.commit_bot_move()
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# JSON API endpoints (used by the AJAX game engine)
# ---------------------------------------------------------------------------

@app.route("/api/play", methods=["POST"])
@rate_limited("game")
@csrf_protect
def api_play():
    """Process a human move and return JSON immediately (bot AI runs in background)."""
    hand_index_str  = request.form.get("hand_index", "")
    table_indices_str = request.form.get("table_indices", "")

    try:
        hand_index = int(hand_index_str)
    except (ValueError, TypeError):
        return jsonify({"error": "invalid_hand_selection"}), 400

    table_indices: list[int] = []
    if table_indices_str:
        try:
            table_indices = [int(x) for x in table_indices_str.split(",") if x]
        except (ValueError, TypeError):
            return jsonify({"error": "invalid_table_selection"}), 400

    with _locked_solo_manager() as manager:
        manager._apply_selected_move(hand_index, table_indices)
        return jsonify(manager.view_data())


@app.route("/api/bot_status")
def api_bot_status():
    """Lightweight poll while the bot move is computed in a background task."""
    manager = _get_manager()
    vd = manager.view_data()
    return jsonify({
        "has_pending_bot": vd.get("has_pending_bot"),
        "bot_computing": vd.get("bot_computing"),
        "pending_bot_played_card": vd.get("pending_bot_played_card"),
        "pending_bot_is_capture": vd.get("pending_bot_is_capture"),
        "pending_bot_is_chkobba": vd.get("pending_bot_is_chkobba"),
        "pending_bot_captured_indices": vd.get("pending_bot_captured_indices"),
        "human_is_current": vd.get("human_is_current"),
    })


@app.route("/api/bot_move", methods=["POST"])
@rate_limited("game")
@csrf_protect
def api_bot_move():
    """Commit the pending bot move (HTTP path). Never runs heuristic AI here."""
    with _locked_solo_manager() as manager:
        # The socket pipeline may already have committed, or still be computing.
        if manager.pending_bot_move is not None:
            manager.commit_bot_move()
        return jsonify(manager.view_data())


@app.route("/api/cut_choice", methods=["POST"])
@rate_limited("game")
@csrf_protect
def api_cut_choice():
    """Solo: cutter commits keep (Path A) or discard to table (Path B)."""
    keep_raw = (request.form.get("keep") or "").strip().lower()
    if keep_raw in ("1", "true", "yes", "keep"):
        keep_cut = True
    elif keep_raw in ("0", "false", "no", "discard", "table"):
        keep_cut = False
    else:
        return jsonify({"error": "invalid_cut_choice"}), 400
    with _locked_solo_manager() as manager:
        if manager.state is None:
            return jsonify({"error": "no_active_game"}), 400
        if not manager.commit_opening_cut_choice(keep_cut, acting_seat=manager.human_id):
            return jsonify({"error": "invalid_cut_choice"}), 400
        return jsonify(manager.view_data())


@app.route("/api/profile/name", methods=["POST"])
@rate_limited("name")
def api_update_name():
    """Update the guest's display name.  Accepts JSON: {name, _csrf_token}."""
    data = request.get_json(force=True, silent=True) or {}

    # CSRF validation (read token from JSON body)
    token = session.get("_csrf_token")
    if not token or not hmac.compare_digest(token, str(data.get("_csrf_token", ""))):
        return jsonify({"error": "invalid_csrf"}), 403

    name = (data.get("name") or "").strip()[:30]
    if not name:
        return jsonify({"error": "name_empty"}), 400
    if not is_clean(name):
        return jsonify({"error": "name_not_allowed"}), 400
    if is_reserved(name):
        return jsonify({"error": "name_reserved"}), 400

    guest_id = session.get("guest_id")
    if not guest_id:
        return jsonify({"error": "no_session"}), 401

    def _forget_provider_photo(gid: str) -> None:
        # Another picture chosen: the provider photo is off, so its stored copy goes.
        from services import accounts
        if accounts.photo(gid):
            accounts.delete_photo(gid)

    avatar_key_raw = data.get("avatar_key")
    avatar_key: str | None
    if avatar_key_raw is None:
        avatar_key = _resolve_guest_avatar_key(guest_id)
    elif avatar_key_raw == "":
        avatar_key = None
        session.pop("avatar_key", None)
        _update_avatar_key(guest_id, None)
        _forget_provider_photo(guest_id)
    elif str(avatar_key_raw) in list_player_avatar_keys():
        avatar_key = str(avatar_key_raw)
        session["avatar_key"] = avatar_key
        _update_avatar_key(guest_id, avatar_key, chosen=True)
        from models.guests import update_gender
        update_gender(guest_id, avatar_gender(avatar_key))
        _forget_provider_photo(guest_id)
    elif is_shown_avatar_key(str(avatar_key_raw)):
        # Their own provider photo, chosen again (never someone else's).
        from services import accounts
        mine = accounts.photo(guest_id)
        if not mine or mine["key"] != str(avatar_key_raw):
            return jsonify({"error": "invalid_avatar"}), 400
        avatar_key = accounts.use_photo(guest_id, True)
        session["avatar_key"] = avatar_key
    else:
        return jsonify({"error": "invalid_avatar"}), 400

    old_name = (_get_guest(guest_id) or {}).get("display_name")
    _update_display_name(guest_id, name)
    from services.moderation import record_name_change
    record_name_change(guest_id, old_name, name)       # name history (admin player page)
    session["display_name"] = name
    from models.guests import mark_profile_setup_done

    mark_profile_setup_done(guest_id)
    _sync_guest_profile_to_rooms(guest_id, name, avatar_key)
    logger.info("Guest %.8s changed name to %r avatar=%r", guest_id, name, avatar_key)
    from models.guests import player_id_label

    guest_row = _get_guest(guest_id)
    pn = int(guest_row["player_number"]) if guest_row and guest_row.get("player_number") is not None else None
    return jsonify({
        "ok": True,
        "guest_id": guest_id,
        "name": name,
        "player_number": pn,
        "player_id_label": player_id_label(pn) if pn is not None else "",
        "avatar_key": avatar_key,
        "avatar_url": _player_avatar_url(avatar_key),
        "avatar_initial": name[0].upper() if name else "G",
        "avatar_color": avatar_color(guest_id),
    })


@app.route("/api/daily/claim", methods=["POST"])
def api_daily_claim():
    """Claim today's daily reward (services/daily.py): once per Tunis day."""
    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    guest_id = _ensure_guest_session(create=True)
    from services.daily import claim
    out = claim(guest_id)
    g.pop("me_stats", None)
    if not out.get("ok"):
        return jsonify({"ok": False, "error": "generic"}), 500
    return jsonify({k: v for k, v in out.items() if k in ("ok", "already", "xp", "day", "streak", "best", "frame_new")})


def _missions_api(action: str):
    """The three actions of the daily missions: claim a mission, change one, open the weekly chest."""
    from services import missions, rate_limit
    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    guest_id = _ensure_guest_session(create=True)
    if not rate_limit.hit("missions", guest_id or request.remote_addr or "?"):
        return jsonify({"ok": False, "error": "rate_limited"}), 429
    try:
        slot = int(data.get("slot", -1))
    except (TypeError, ValueError):
        slot = -1
    out = {"claim": lambda: missions.claim(guest_id, slot), "change": lambda: missions.change(guest_id, slot),
           "chest": lambda: missions.open_chest(guest_id)}[action]()
    g.pop("me_stats", None)
    if not out.get("ok"):
        return jsonify({"ok": False, "error": out.get("error", "generic")}), 400
    return jsonify(out)


@app.route("/api/missions/claim", methods=["POST"])
def api_missions_claim():
    """Take the XP of a completed mission of today (once)."""
    return _missions_api("claim")


@app.route("/api/missions/change", methods=["POST"])
def api_missions_change():
    """The free change of the day: another mission in place of one not reached yet."""
    return _missions_api("change")


@app.route("/api/missions/chest", methods=["POST"])
def api_missions_chest():
    """Open this week's chest (10 missions completed): XP and a cosmetic, once a week."""
    return _missions_api("chest")


@app.route("/api/first_visit/dismiss", methods=["POST"])
def api_first_visit_dismiss():
    """The first-visit banner was answered ("Yes, let's play" or "Show me the rules")."""
    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    guest_id = _ensure_guest_session(create=True)
    from models.guests import mark_rules_banner_done
    mark_rules_banner_done(guest_id)
    return jsonify({"ok": True})


@app.route("/api/profile/prompt")
def api_profile_prompt():
    """Should the post-game name popup open now? (pages that end a match without a reload)"""
    return jsonify({"show": _profile_prompt_due(_get_guest(session.get("guest_id", "")))})


@app.route("/api/profile/later", methods=["POST"])
def api_profile_later():
    """"Later" on the "Choose your name" sheet: keep the #number and picture,
    ask again in 3 days, at most 3 times in all."""
    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    guest_id = session.get("guest_id")
    if not guest_id:
        return jsonify({"error": "no_session"}), 401
    from models.guests import snooze_name_ask
    until = (datetime.now(timezone.utc) + timedelta(seconds=NAME_ASK_SNOOZE_S)).isoformat()
    asks = snooze_name_ask(guest_id, until, NAME_ASK_MAX)
    return jsonify({"ok": True, "asks": asks, "again": asks < NAME_ASK_MAX})


@app.route("/api/profile/suggestions")
def api_profile_suggestions():
    """Nickname ideas in the page's language (the 🎲 button): ?n=3 for the
    "Choose your name" sheet, 4 for the name editor."""
    from services.nicknames import suggest, with_first_name
    n = 3 if request.args.get("n") == "3" else 4
    return jsonify({"names": with_first_name(suggest(get_locale(), n), session.get("provider_first_name"))})


@app.route("/api/identity/migrate", methods=["POST"])
def api_identity_migrate():
    """One-time move from the old identity backup (a signed token in localStorage).

    The page sends it once and then deletes it. The browser switches to that
    guest only when it has no account of its own yet, or only an empty one
    (no game played): an existing player is never replaced.
    """
    from models import identity

    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    old = _guest_id_from_restore_token(str(data.get("token") or ""))
    if not old:
        return jsonify({"error": "invalid_restore"}), 403
    if not _get_guest(old):
        return jsonify({"error": "invalid_player"}), 404
    current = g.get("guest_id")
    if current == old:
        return jsonify({"ok": True, "switched": False})
    if current:
        from services.stats import summary
        if summary(current)["games"]:
            return jsonify({"ok": True, "switched": False})
        identity.revoke(request.cookies.get(IDENTITY_COOKIE))
    g.identity_cookie = identity.issue(old)
    g.guest_id = old
    session["idv2"] = 1
    session["guest_id"] = old
    session.pop("display_name", None)
    session.pop("avatar_key", None)
    _hydrate_guest_profile_from_db(old)
    logger.info("guest %.8s restored from the old localStorage backup", old)
    return jsonify({"ok": True, "switched": True})


@app.route("/api/players/<opponent_guest_id>/summary")
def api_player_summary(opponent_guest_id: str):
    """Head-to-head stats vs the current user (for opponent profile popup)."""
    _ensure_guest_session()
    ref = opponent_guest_id
    opponent_guest_id = _resolve_player(opponent_guest_id)
    viewer_id = session.get("guest_id", "")
    if not viewer_id:
        return jsonify({"error": "no_session"}), 401
    if opponent_guest_id == viewer_id:
        return jsonify({"error": "own_summary"}), 400
    if opponent_guest_id in ("bot", "") or len(opponent_guest_id) > 64:
        return jsonify({"error": "invalid_player"}), 400

    from models.social import get_head_to_head_stats, get_friend_relation
    from models.guests import get_guest as _get_guest_row
    from services import blocks

    opp = _get_guest_row(opponent_guest_id)
    display_name = "Player"
    avatar_key = None
    if opp:
        display_name = (opp.get("display_name") or "Player").strip()
        avatar_key = opp.get("avatar_key")

    # Fallback name from active room if guest row is stale.
    room_id = request.args.get("room_id")
    if room_id:
        blob = app.game_store.get(room_id)
        if blob:
            for p in blob.get("players", []):
                if p.get("guest_id") == opponent_guest_id:
                    display_name = p.get("display_name") or display_name
                    if p.get("avatar_key"):
                        avatar_key = p.get("avatar_key")
                    break

    h2h = get_head_to_head_stats(viewer_id, opponent_guest_id)
    rel = get_friend_relation(viewer_id, opponent_guest_id)
    return jsonify({
        "guest_id": ref,                    # what the page sent: the id, or the lobby's ref
        "display_name": display_name,
        "avatar_url": _player_avatar_url(avatar_key),
        "avatar_initial": display_name[0].upper() if display_name else "?",
        "avatar_color": avatar_color(opponent_guest_id),
        **{k: v for k, v in _with_badges([{"guest_id": opponent_guest_id}])[0].items()
           if k in ("level", "founder")},
        "head_to_head": h2h,
        "is_friend": rel["status"] == "friends",
        "friend_status": rel["status"],
        "friend_request_id": rel["request_id"],
        "blocked": blocks.is_blocked(viewer_id, opponent_guest_id),
        "is_self": False,
    })


def _friends_list_for_session() -> list[dict]:
    """Accepted friends for invite UI (lobby, home, waiting room)."""
    guest_id = session.get("guest_id", "")
    from models.social import list_friend_ids

    return _with_badges([_guest_notify_payload(fid) for fid in list_friend_ids(guest_id)])


def _guest_notify_payload(guest_id: str) -> dict:
    """Minimal profile for socket notifications."""
    from models.guests import get_guest as _get_guest_row

    row = _get_guest_row(guest_id) if guest_id else None
    name = (row.get("display_name") if row else None) or "Player"
    key = row.get("avatar_key") if row else None
    return {
        "guest_id": guest_id,
        "display_name": name,
        "avatar_url": _player_avatar_url(key),
        "avatar_initial": name[0].upper() if name else "?",
        "avatar_color": avatar_color(guest_id),
    }


def _with_badges(items: list[dict], id_key: str = "guest_id") -> list[dict]:
    """Add level / founder (the avatar's badge and frame) to each item, at once."""
    from services.stats import badges_for
    b = badges_for([i.get(id_key) or "" for i in items])
    for i in items:
        i.update(b.get(i.get(id_key) or "", {"level": 1, "founder": False}))
    return items


def _emit_friend_event(guest_id: str, event: str, payload: dict) -> None:
    from ui.sockets import emit_to_guest

    emit_to_guest(guest_id, event, payload)


@app.route("/api/reports", methods=["POST"])
def api_report_player():
    """A player reports another player (services/reports.py has the rules)."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    from services import reports
    try:
        reports.create(session.get("guest_id", ""), _resolve_player(data.get("guest_id")), str(data.get("reason") or ""),
                       str(data.get("text") or ""), str(data.get("room_id") or "") or None)
    except reports.ReportError as e:
        return jsonify({"error": e.code}), 429 if e.code == "report_rate_limited" else 400
    return jsonify({"ok": True})


@app.route("/api/blocks", methods=["GET"])
def api_blocks_list():
    """Profile → Settings → Blocked players."""
    _ensure_guest_session()
    from services import blocks
    out = []
    for b in blocks.listing(session.get("guest_id", "")):
        name = b["display_name"] or "Player"
        out.append({"guest_id": b["guest_id"], "display_name": name, "avatar_url": _player_avatar_url(b["avatar_key"], b["guest_id"]),
                    "avatar_initial": name[0].upper(), "avatar_color": avatar_color(b["guest_id"])})
    return jsonify({"blocked": out})


@app.route("/api/blocks", methods=["POST"])
@rate_limited("friend")
def api_blocks_add():
    """Block a player (from their card). Guests too. Separate from Report."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    from services import blocks
    viewer_id = session.get("guest_id", "")
    other = _resolve_player(data.get("guest_id"))
    err = blocks.block(viewer_id, other)
    if err:
        return jsonify({"error": err}), 400
    logger.info("[blocks] %.8s blocked %.8s", viewer_id, other)
    return jsonify({"ok": True, "blocked": True})


@app.route("/api/blocks/remove", methods=["POST"])
def api_blocks_remove():
    """Unblock (Profile → Settings → Blocked players, or the player card)."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    from services import blocks
    blocks.unblock(session.get("guest_id", ""), _resolve_player(data.get("guest_id")))
    return jsonify({"ok": True, "blocked": False})


@app.route("/api/friends/lookup", methods=["POST"])
def api_friends_lookup():
    """"Add by player number": the player with exactly this number (avatar,
    name, level), or 404. Exact match only, no listing; at most
    number_lookup per player and number_lookup_ip per IP (services/rate_limit.py),
    so numbers can't be tried one after another. Never returns the guest id:
    "Add" sends the number again (/api/friends/add {number})."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    from services import player_numbers, rate_limit
    from ui.accounts import client_ip
    viewer_id = session.get("guest_id", "")
    ip = client_ip()
    for bucket, key in (("number_lookup", viewer_id), ("number_lookup_ip", ip)):
        if not rate_limit.hit(bucket, key):
            logger.info("[rate] %s limit hit  guest=%.8s", bucket, viewer_id)
            return jsonify({"error": "rate_limited", "retry_after": rate_limit.retry_after(bucket, key)}), 429
    number = player_numbers.normalize(data.get("number"))
    if number is None:
        return jsonify({"error": "number_invalid"}), 400
    gid = player_numbers.lookup(number)
    if not gid:
        return jsonify({"error": "number_not_found"}), 404
    if gid == viewer_id:
        return jsonify({"error": "number_is_you"}), 400
    # "Add" may use only numbers found here (no second way to test numbers).
    session["found_numbers"] = ([n for n in session.get("found_numbers", []) if n != number] + [number])[-5:]
    from models.social import get_friend_relation
    from services.stats import levels_for
    return jsonify({"ok": True, "player": {
        **{k: v for k, v in _guest_notify_payload(gid).items() if k != "guest_id"},
        "number": player_numbers.fmt(number),
        "level": levels_for([gid]).get(gid, 1),
        "friend_status": get_friend_relation(viewer_id, gid)["status"],
    }})


@app.route("/api/friends/add", methods=["POST"])
@rate_limited("friend")
def api_friends_add():
    """Send a friend request (other player must accept): to {guest_id} (a
    player card) or to {number} (add by player number)."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    token = session.get("_csrf_token")
    if not token or not hmac.compare_digest(token, str(data.get("_csrf_token", ""))):
        return jsonify({"error": "invalid_csrf"}), 403

    viewer_id = session.get("guest_id", "")
    friend_id = _resolve_player(data.get("guest_id"))
    if not friend_id and data.get("number") is not None:
        # Only a number this session found with /api/friends/lookup (rate limited).
        from services import player_numbers
        number = player_numbers.normalize(data.get("number"))
        if number is None or number not in session.get("found_numbers", []):
            return jsonify({"error": "number_lookup_first"}), 400
        friend_id = player_numbers.lookup(number) or ""
        if not friend_id:
            return jsonify({"error": "number_not_found"}), 404
    if not viewer_id or not friend_id:
        return jsonify({"error": "missing_guest"}), 400
    if friend_id == viewer_id:
        return jsonify({"error": "cannot_add_self"}), 400
    from ui.accounts import account_required
    need = account_required(viewer_id, "friend")         # friends need a saved account
    if need:
        return need

    from services import blocks
    if blocks.is_blocked(viewer_id, friend_id):
        return jsonify({"error": "you_blocked"}), 400
    if blocks.is_blocked(friend_id, viewer_id):
        # They blocked you: nothing is sent, and you are not told (services/blocks.py).
        return jsonify({"ok": True, "friend_status": "pending_sent"})

    from models.social import send_friend_request, get_friend_relation

    rel = get_friend_relation(viewer_id, friend_id)
    if rel["status"] == "friends":
        return jsonify({"ok": True, "friend_status": "friends"})
    if rel["status"] == "pending_sent":
        return jsonify({"ok": True, "friend_status": "pending_sent"})

    result = send_friend_request(viewer_id, friend_id)
    if not result.get("ok"):
        return jsonify({"error": result.get("error", "request_failed")}), 400

    request_id = result["request_id"]
    _emit_friend_event(
        friend_id,
        "friend_request_received",
        {
            "request_id": request_id,
            "from": _guest_notify_payload(viewer_id),
        },
    )
    return jsonify({
        "ok": True,
        "friend_status": "pending_sent",
        "request_id": request_id,
    })


@app.route("/api/friends/respond", methods=["POST"])
def api_friends_respond():
    """Accept or decline an incoming friend request."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    token = session.get("_csrf_token")
    if not token or not hmac.compare_digest(token, str(data.get("_csrf_token", ""))):
        return jsonify({"error": "invalid_csrf"}), 403

    viewer_id = session.get("guest_id", "")
    request_id = _safe_int(data.get("request_id"), 0)
    accept = bool(data.get("accept"))

    if not viewer_id or not request_id:
        return jsonify({"error": "missing_data"}), 400
    if accept:
        from ui.accounts import account_required
        need = account_required(viewer_id, "friend")     # accepting adds a friend: a saved account first
        if need:
            return need

    from models.social import respond_friend_request

    result = respond_friend_request(request_id, viewer_id, accept=accept)
    if not result.get("ok"):
        return jsonify({"error": result.get("error", "request_failed")}), 400

    sender_id = result["from_guest_id"]
    _emit_friend_event(
        sender_id,
        "friend_request_resolved",
        {
            "request_id": request_id,
            "accept": accept,
            "from": _guest_notify_payload(sender_id),
            "to": _guest_notify_payload(viewer_id),
            "friend_status": "friends" if accept else "declined",
        },
    )
    return jsonify({
        "ok": True,
        "accept": accept,
        "friend_status": "friends" if accept else "none",
    })


@app.route("/api/friends/requests", methods=["GET"])
def api_friends_requests():
    """Pending incoming friend requests."""
    _ensure_guest_session()
    viewer_id = session.get("guest_id", "")
    from models.social import list_incoming_friend_requests

    raw = list_incoming_friend_requests(viewer_id)
    out = []
    for r in raw:
        out.append({
            **r,
            "from": _guest_notify_payload(r["from_guest_id"]),
        })
    _with_badges([o["from"] for o in out])
    return jsonify({"requests": out})


@app.route("/api/friends/outgoing", methods=["GET"])
def api_friends_outgoing():
    """Pending outgoing friend requests sent by the current user."""
    _ensure_guest_session()
    viewer_id = session.get("guest_id", "")
    from models.social import list_outgoing_friend_requests

    raw = list_outgoing_friend_requests(viewer_id)
    out = []
    for r in raw:
        out.append({
            **r,
            "to": _guest_notify_payload(r["to_guest_id"]),
        })
    return jsonify({"requests": out})


@app.route("/api/friends/list", methods=["GET"])
def api_friends_list():
    """Friends list for invite UI."""
    _ensure_guest_session()
    viewer_id = session.get("guest_id", "")
    from models.social import list_friend_ids

    friends = _with_badges([
        _guest_notify_payload(fid) for fid in list_friend_ids(viewer_id)
    ])
    return jsonify({"friends": friends})


@app.route("/api/friends/play-invite", methods=["POST"])
@rate_limited("friend")
def api_friends_play_invite():
    """Invite a friend to a private 1v1 room."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    token = session.get("_csrf_token")
    if not token or not hmac.compare_digest(token, str(data.get("_csrf_token", ""))):
        return jsonify({"error": "invalid_csrf"}), 403

    viewer_id = session.get("guest_id", "")
    friend_id = (data.get("guest_id") or "").strip()
    display_name = session.get("display_name", "Guest")
    target_score = _safe_int(data.get("target_score"), 11)
    if target_score not in MP_TARGET_SCORES:
        target_score = 11

    if not viewer_id or not friend_id:
        return jsonify({"error": "missing_guest"}), 400

    from models.social import is_friend

    if not is_friend(viewer_id, friend_id):
        return jsonify({"error": "invite_friends_only"}), 403

    blob = _create_mp_room("private", viewer_id, display_name, target_score)
    room_id = blob["room_id"]
    blob["friend_invite_to"] = friend_id
    blob["visibility"] = "friend_invite"
    app.game_store.set(room_id, blob)

    invite_id = secrets.token_hex(8)
    _friend_play_invites[invite_id] = {
        "invite_id": invite_id,
        "room_id": room_id,
        "from_guest_id": viewer_id,
        "to_guest_id": friend_id,
        "target_score": target_score,
        "status": "pending",
    }

    _emit_friend_event(
        friend_id,
        "play_invite_received",
        {
            "invite_id": invite_id,
            "room_id": room_id,
            "target_score": target_score,
            "from": _guest_notify_payload(viewer_id),
        },
    )
    return jsonify({"ok": True, "invite_id": invite_id, "room_id": room_id})


@app.route("/api/friends/play-invite/respond", methods=["POST"])
def api_friends_play_invite_respond():
    """Accept or decline a direct play invite."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    token = session.get("_csrf_token")
    if not token or not hmac.compare_digest(token, str(data.get("_csrf_token", ""))):
        return jsonify({"error": "invalid_csrf"}), 403

    viewer_id = session.get("guest_id", "")
    invite_id = (data.get("invite_id") or "").strip()
    accept = bool(data.get("accept"))

    if not viewer_id or not invite_id:
        return jsonify({"error": "missing_data"}), 400

    inv = _friend_play_invites.get(invite_id)
    if not inv or inv.get("status") != "pending":
        return jsonify({"error": "invite_expired"}), 404
    if inv["to_guest_id"] != viewer_id:
        return jsonify({"error": "not_authorized"}), 403

    inviter_id = inv["from_guest_id"]
    room_id = inv["room_id"]

    if not accept:
        inv["status"] = "declined"
        app.game_store.delete(room_id)
        _emit_friend_event(
            inviter_id,
            "play_invite_resolved",
            {"invite_id": invite_id, "accept": False, "to": _guest_notify_payload(viewer_id)},
        )
        return jsonify({"ok": True, "accept": False})

    display_name = session.get("display_name", "Guest")
    with app.game_store.room_lock(room_id):
        blob = app.game_store.get(room_id)
        if blob is None:
            inv["status"] = "expired"
            return jsonify({"error": "room_expired"}), 404
        seat = _join_mp_room_player(room_id, blob, viewer_id, display_name)
        if seat is None:
            return jsonify({"error": "room_full"}), 403
        blob["visibility"] = "private_matched"
        app.game_store.set(room_id, blob)
    inv["status"] = "accepted"

    _emit_friend_event(
        inviter_id,
        "play_invite_resolved",
        {
            "invite_id": invite_id,
            "accept": True,
            "room_id": room_id,
            "to": _guest_notify_payload(viewer_id),
        },
    )
    return jsonify({
        "ok": True,
        "accept": True,
        "room_id": room_id,
        "play_url": url_for("play_room", room_id=room_id),
    })


@app.route("/api/friends/remove", methods=["POST"])
def api_friends_remove():
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    token = session.get("_csrf_token")
    if not token or not hmac.compare_digest(token, str(data.get("_csrf_token", ""))):
        return jsonify({"error": "invalid_csrf"}), 403

    viewer_id = session.get("guest_id", "")
    friend_id = (data.get("guest_id") or "").strip()
    if not viewer_id or not friend_id:
        return jsonify({"error": "missing_guest"}), 400

    from models.social import remove_friend

    remove_friend(viewer_id, friend_id)
    return jsonify({"ok": True})


@app.route("/next_round", methods=["POST"])
@rate_limited("game")
@csrf_protect
def next_round():
    with _locked_solo_manager() as manager:
        if manager.phase == GamePhase.ROUND_OVER:
            manager.next_round()
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# Multiplayer lobby routes (Phase 4 — Break 2)
# ---------------------------------------------------------------------------

WAIT_BOT_OFFER_S = 20     # Find a game: offer a bot game after this long alone


def wait_kind(blob: dict) -> str:
    """Which waiting screen a 1v1 table shows: 'search' (Find a game),
    'public' (open in the lobby) or 'friends' (invite link, rematch)."""
    return {"matchmaking": "search", "lobby": "public"}.get(blob.get("source") or "friends", "friends")


def free_chat_allowed(blob: dict) -> bool:
    """Free-text chat only at friends tables; elsewhere quick phrases and emoji."""
    return blob.get("mode") == "1v1" and wait_kind(blob) == "friends"


def seconds_since(iso: str | None) -> int:
    """Whole seconds since an ISO time, measured on the server (never negative)."""
    from datetime import datetime, timezone
    try:
        t = datetime.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return 0
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return max(0, int((datetime.now(timezone.utc) - t).total_seconds()))


# ── Lobby: waiting tables that nobody will ever join are closed ─────────────
GHOST_GRACE_S = 15        # the host left the waiting screen (or lost the connection)
WAITING_MAX_S = 600       # nobody came in 10 minutes
LOBBY_SWEEP_EVERY_S = 5
_lobby_sweeper = {"running": False}


def waiting_close_reason(blob: dict) -> str | None:
    """Why a waiting 1v1 table should close now: 'expired', 'host_left' or None.

    Refresh-safe: a page reload reconnects within the grace period, which
    clears the host's ``disc_at``."""
    if not blob or blob.get("mode") != "1v1" or blob.get("status") != "waiting":
        return None
    if seconds_since(blob.get("created_at")) >= WAITING_MAX_S:
        return "expired"
    players = blob.get("players") or []
    if len(players) != 1:
        return None
    host = players[0]
    if host.get("connected"):
        return None
    away_since = host.get("disc_at") or blob.get("created_at")
    return "host_left" if seconds_since(away_since) >= GHOST_GRACE_S else None


def close_waiting_room(room_id: str, reason: str) -> bool:
    """Close a waiting 1v1 table (checked again under the room lock)."""
    with app.game_store.room_lock(room_id):
        blob = app.game_store.get(room_id)
        if waiting_close_reason(blob) != reason:
            return False
        app.game_store.delete(room_id)
    for p in blob.get("players") or []:
        app.matchmaking_queue.cancel(p.get("guest_id", ""))
    socketio.emit("room_closed", {"room_id": room_id, "reason": reason}, to=room_id)
    socketio.emit("lobby_update", {"action": "remove", "room_id": room_id}, to="lobby")
    lobby_changed()
    logger.info("[lobby] closed waiting table %.8s (%s)", room_id, reason)
    return True


def sweep_waiting_rooms() -> int:
    """Close every 1v1 table that is a ghost or waited too long; 2v2 tables
    are swept by their own clock (ui/team_online.py tick)."""
    closed = 0
    for room_id in app.game_store.list_active():
        blob = app.game_store.get(room_id)
        reason = waiting_close_reason(blob)
        if reason and close_waiting_room(room_id, reason):
            closed += 1
    return closed


def ensure_lobby_sweeper() -> None:
    """One background loop per process: tables close on time even when
    nobody looks at the lobby (the lobby and matchmaking also sweep on read)."""
    if _lobby_sweeper["running"] or os.environ.get("CHKOBBA_LOBBY_SWEEPER") == "0":
        return
    _lobby_sweeper["running"] = True

    def loop():
        try:
            while True:
                socketio.sleep(LOBBY_SWEEP_EVERY_S)
                try:
                    sweep_waiting_rooms()
                except Exception:
                    logger.exception("[lobby] sweep failed")
        finally:
            _lobby_sweeper["running"] = False

    socketio.start_background_task(loop)


def _create_mp_room(
    visibility: str,
    guest_id: str,
    display_name: str,
    target_score: int = 11,
    source: str = "friends",
) -> dict:
    """Create a multiplayer room blob with one player (the creator) and save it.
    *source*: "friends" (an invite link), "matchmaking" or "lobby" (a public room)."""
    from datetime import datetime, timezone

    room_id = secrets.token_hex(12)
    now = datetime.now(timezone.utc).isoformat()
    presence = _player_presence_fields(guest_id)
    blob = {
        "room_id": room_id,
        "mode": "1v1",
        "visibility": visibility,
        "source": source,
        "created_by": guest_id,
        "target_score_mp": target_score,
        "status": "waiting",
        "created_at": now,
        "last_action_at": now,
        "players": [
            {
                "guest_id": guest_id,
                "display_name": display_name,
                "seat": 0,
                "is_bot": False,
                "connected": False,
                "sid": None,
                **presence,
            }
        ],
        "game": {},
    }
    app.game_store.set(room_id, blob, ttl_seconds=7200)
    ensure_lobby_sweeper()
    return blob


def lobby_tables(viewer_id: str) -> list[dict]:
    """Every table open in the lobby, 1v1 and 2v2, oldest first.

    Only public tables: friends tables and Find a game searches never show.
    Each row: host (name, picture, level), mode, target, seats taken/total,
    seconds waited, and whether it is the viewer's own table."""
    return _lobby_for(viewer_id, _lobby_base())


def _lobby_for(viewer_id: str, base: list[dict]) -> list[dict]:
    """The lobby rows as *viewer_id* sees them (their own table marked)."""
    out = []
    for r in base:
        mine = bool(viewer_id) and viewer_id in r["_members"]
        row = {k: v for k, v in r.items() if not k.startswith("_")}
        row["mine"] = mine
        if mine:
            row["host_ref"] = ""
        out.append(row)
    return out


_lobby_viewers: dict[str, str] = {}      # sid -> guest id, the pages on /lobby (ui/sockets.join_lobby)
_lobby_push = {"due": 0.0}            # when a push was scheduled (0: none)
LOBBY_PUSH_DELAY_S = 0.4                 # one push for a burst of changes


def lobby_changed() -> None:
    """A table opened, filled or closed: push the new list to the /lobby
    pages (once for a burst of changes).  The pages poll every 30 s only as a
    fallback."""
    if not _lobby_viewers:
        return
    now = time()
    if _lobby_push["due"] and now - _lobby_push["due"] < 5.0:
        return                           # one is on its way (a lost one never blocks the next)
    _lobby_push["due"] = now
    socketio.start_background_task(_push_lobby_now)


def _push_lobby_now() -> None:
    socketio.sleep(LOBBY_PUSH_DELAY_S)
    _lobby_push["due"] = 0.0
    try:
        with app.app_context():
            base = _lobby_base()
            for sid, gid in list(_lobby_viewers.items()):
                socketio.emit("lobby_tables", {"tables": _lobby_for(gid, base)}, to=sid)
    except Exception:
        logger.exception("[lobby] push failed")


def _lobby_base() -> list[dict]:
    from services.stats import badges_for
    import ui.team_online as team_online
    sweep_waiting_rooms()
    rows = []
    for room_id in app.game_store.list_active():
        blob = app.game_store.get(room_id)
        if (not blob or blob.get("mode") != "1v1" or blob.get("visibility") != "public"
                or blob.get("status") != "waiting" or len(blob.get("players", [])) >= 2):
            continue
        host = blob["players"][0] if blob.get("players") else {}
        gid = host.get("guest_id", "")
        rows.append({
            "room_id": room_id, "mode": "1v1", "target": blob.get("target_score_mp", 11),
            "host_id": gid, "host_name": host.get("display_name") or "?",
            "host_avatar_url": host.get("avatar_url"), "host_color": avatar_color(gid),
            "seats_taken": len(blob.get("players", [])), "seats_total": 2,
            "waited_s": seconds_since(blob.get("created_at")),
            "_members": [gid],
            "url": f"/play/{room_id}",
        })
    for tb in team_online.lobby_rows(""):
        tb.pop("mine", None)
        rows.append(tb)
    badges = badges_for([r["host_id"] for r in rows])
    for r in rows:
        gid = r.pop("host_id")
        r["host_level"] = badges.get(gid, {}).get("level", 1)
        r["host_founder"] = badges.get(gid, {}).get("founder", False)   # guest ids never leave the server:
        r["host_ref"] = _player_ref(gid) if gid else ""   # a signed ref, for the card
    rows.sort(key=lambda r: -r["waited_s"])
    return rows


@app.route("/lobby")
def lobby():
    """Public lobby: one list of open tables (1v1 and 2v2), filled by js."""
    _ensure_guest_session()
    ensure_lobby_sweeper()
    profile = _guest_profile_kwargs()
    return render_template(
        "lobby.html",
        **_merge_template_ctx({"tables": lobby_tables(session.get("guest_id", ""))}, profile),
    )


@app.route("/api/lobby/tables")
def api_lobby_tables():
    _ensure_guest_session()
    return jsonify({"tables": lobby_tables(session.get("guest_id", ""))})


@app.route("/friends")
def friends_page():
    """Friends: requests, sent requests and the friends list (account menu)."""
    _ensure_guest_session()
    return render_template("friends.html", **_guest_profile_kwargs())


def _join_mp_room_player(
    room_id: str,
    blob: dict,
    guest_id: str,
    display_name: str,
) -> int | None:
    """Add a human player to a waiting 1v1 room. Returns seat or None if full.

    Call while holding the room lock, with a blob read under that lock.
    """
    from datetime import datetime, timezone

    for p in blob.get("players", []):
        if p.get("guest_id") == guest_id:
            return p["seat"]
    if len(blob.get("players", [])) >= 2:
        return None

    my_seat = len(blob["players"])
    presence = _player_presence_fields(guest_id)
    blob["players"].append(
        {
            "guest_id": guest_id,
            "display_name": display_name,
            "seat": my_seat,
            "is_bot": False,
            "connected": False,
            "sid": None,
            **presence,
        }
    )
    blob["last_action_at"] = datetime.now(timezone.utc).isoformat()
    if blob.get("visibility") == "public":
        blob["visibility"] = "private_matched"
    app.game_store.set(room_id, blob)

    socketio.emit(
        "room_player_joined",
        {
            "seat": my_seat,
            "display_name": display_name,
            "guest_id": guest_id,
            "avatar_initial": display_name[0].upper(),
            "avatar_color": avatar_color(guest_id),
            "avatar_key": presence["avatar_key"],
            "avatar_url": presence["avatar_url"],
            "level": presence["level"], "founder": presence["founder"],
            "room_id": room_id,
        },
        to=room_id,
    )
    socketio.emit(
        "lobby_update",
        {"action": "remove", "room_id": room_id},
        to="lobby",
    )
    lobby_changed()
    return my_seat


@app.route("/api/rooms/<room_id>/join", methods=["POST"])
def api_join_room(room_id: str):
    """Explicitly join a waiting room (opening the invite link alone does not claim a seat)."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    token = session.get("_csrf_token")
    if not token or not hmac.compare_digest(token, str(data.get("_csrf_token", ""))):
        return jsonify({"error": "invalid_csrf"}), 403

    guest_id = session.get("guest_id", "")
    display_name = session.get("display_name", "Guest")
    with app.game_store.room_lock(room_id):
        blob = app.game_store.get(room_id)
        if blob is None or blob.get("mode") != "1v1":
            return jsonify({"error": "room_not_found"}), 404
        seated = any(p.get("guest_id") == guest_id for p in blob.get("players", []))
        if not seated and blob.get("status") not in ("waiting", "starting"):
            return jsonify({"error": "game_started"}), 400
        seat = _join_mp_room_player(room_id, blob, guest_id, display_name)
    if seat is None:
        return jsonify({"error": "room_full"}), 403

    return jsonify({
        "ok": True,
        "seat": seat,
        "play_url": url_for("play_room", room_id=room_id),
    })


def _load_play_view(room_id: str, seat: int) -> dict:
    """View for the play page, first handling ?next_round=1 (round-over button)."""
    with app.game_store.room_lock(room_id):
        manager = GameManager.load(room_id, app.game_store)
        advanced = (
            request.args.get("next_round") == "1" and manager.phase == GamePhase.ROUND_OVER
        )
        if advanced and manager.mode == "1v1":
            # Both players must be ready (or the wait runs out): see sockets.
            from ui.sockets import mark_round_ready

            advanced = mark_round_ready(manager, room_id, seat)
        if advanced:
            manager.next_round()
        view = manager.view_data(viewer_seat=seat)
    if advanced:
        from ui.sockets import broadcast_round_start

        broadcast_round_start(manager)
    return view


@app.route("/play/<room_id>")
def play_room(room_id: str):
    """Multiplayer game room — show join gate or waiting screen; seats need explicit join."""
    _ensure_guest_session()
    guest_id = session.get("guest_id", "")

    blob = app.game_store.get(room_id)
    profile = _guest_profile_kwargs()
    if blob is not None and blob.get("mode") == "1v1":
        if _ensure_blob_player_avatars(blob):
            app.game_store.set(room_id, blob)

    if blob is None or blob.get("mode") not in ("1v1", "solo"):
        return render_template(
            "play.html",
            **_merge_template_ctx(
                {
                    "room_not_found": True,
                    "room_full": False,
                    "blob": {"room_id": room_id, "players": [], "target_score_mp": 11, "chat": []},
                    "my_seat": 0,
                    "game_active": False,
                    "invite_url": None,
                },
                profile,
                _empty_game_ctx(),
            ),
        )

    # Solo bot room, including a 1v1 whose absent player was replaced by the bot.
    if blob.get("mode") == "solo":
        my_seat = _room_seat(blob, room_id)
        if my_seat is None:
            return render_template(
                "play.html",
                **_merge_template_ctx(
                    {
                        "room_not_found": False,
                        "room_full": True,
                        "was_replaced": _was_replaced(blob, guest_id),
                        "blob": blob,
                        "my_seat": 0,
                        "game_active": False,
                        "invite_url": None,
                    },
                    profile,
                    _empty_game_ctx(),
                ),
            )
        game_active = blob.get("status") in IN_GAME_STATUSES
        game_ctx: dict = {}
        if game_active:
            try:
                game_ctx = _load_play_view(room_id, my_seat)
            except Exception:
                logger.exception("Failed to load room %.8s", room_id)
                game_active = False
                game_ctx = _empty_game_ctx()
        else:
            game_ctx = _empty_game_ctx()
            game_ctx["bot_name"] = BOT_DEFAULT_NAME
            game_ctx["bot_avatar_url"] = _bot_avatar_url(BOT_DEFAULT_NAME)
        # Strip keys that are passed explicitly to avoid duplicate-keyword errors.
        for _k in ("my_seat", "room_id", "game_mode", "show_start_screen", "game_active"):
            game_ctx.pop(_k, None)
        return render_template(
            "play.html",
            **_merge_template_ctx(
                {
                    "room_not_found": False,
                    "room_full": False,
                    "blob": blob,
                    "room_id": room_id,
                    "game_mode": "solo",
                    "my_seat": my_seat,
                    "game_active": game_active,
                    "invite_url": None,
                },
                profile,
                game_ctx,
            ),
        )

    # Find whether the visitor already has a seat.
    my_seat: int | None = None
    for p in blob.get("players", []):
        if p.get("guest_id") == guest_id:
            my_seat = p["seat"]
            break

    room_full = len(blob.get("players", [])) >= 2

    if my_seat is None and room_full:
        # Room is full — show a "game full" page.
        return render_template(
            "play.html",
            **_merge_template_ctx(
                {
                    "room_not_found": False,
                    "room_full": True,
                    "blob": blob,
                    "my_seat": 0,
                    "game_active": False,
                    "invite_url": None,
                },
                profile,
                _empty_game_ctx(),
            ),
        )

    if my_seat is None and not room_full:
        creator = blob["players"][0] if blob.get("players") else {}
        return render_template(
            "play.html",
            **_merge_template_ctx(
                {
                    "room_not_found": False,
                    "room_full": False,
                    "awaiting_join": True,
                    "invite_creator_name": creator.get("display_name", "Host"),
                    "blob": blob,
                    "room_id": room_id,
                    "game_mode": "1v1",
                    "my_seat": None,
                    "game_active": False,
                    "invite_url": None,
                    "friends": _friends_list_for_session(),
                },
                profile,
                _empty_game_ctx(),
            ),
        )

    game_active = blob.get("status") in IN_GAME_STATUSES
    game_ctx: dict = {}
    if game_active:
        try:
            game_ctx = _load_play_view(room_id, my_seat)
        except Exception:
            logger.exception("Failed to load room %.8s", room_id)
            game_active = False
            game_ctx = _empty_game_ctx()
    else:
        game_ctx = _empty_game_ctx()

    invite_url = (
        invite_link(f"/play/{room_id}")
        if blob.get("visibility") in ("public", "private")
        else None
    )

    opp_ctx = _opp_ui_context(blob, my_seat)

    # Strip keys that are passed explicitly to avoid duplicate keyword arguments.
    for _k in (
        "my_seat", "room_id", "game_mode", "show_start_screen", "game_active",
        "opponent_guest_id", "opponent_is_human",
        "opponent_avatar_color", "opponent_avatar_initial",
    ):
        game_ctx.pop(_k, None)
    # Avoid duplicate **kwargs (PEP 448): only one source for opponent display fields.
    if game_active:
        for _k in ("bot_avatar_url", "bot_name"):
            opp_ctx.pop(_k, None)
    else:
        for _k in ("bot_avatar_url", "bot_name"):
            game_ctx.pop(_k, None)

    return render_template(
        "play.html",
        **_merge_template_ctx(
            {
                "room_not_found": False,
                "room_full": False,
                "blob": blob,
                "room_id": room_id,
                "game_mode": "1v1",
                "my_seat": my_seat,
                "game_active": game_active,
                "invite_url": invite_url,
                "friends": _friends_list_for_session(),
                "wait_kind": wait_kind(blob),
                "reconnect_s": _reconnect_window(blob),
                "wait_elapsed": seconds_since(blob.get("created_at")),
                "wait_bot_offer_s": WAIT_BOT_OFFER_S,
                "free_chat": free_chat_allowed(blob),
            },
            opp_ctx,
            profile,
            game_ctx,
        ),
    )


def _empty_game_ctx() -> dict:
    """Placeholder values for game-board Jinja2 variables when game hasn't started."""
    return {
        "show_start_screen": False,
        "debug": False,
        "debug_data": {},
        "capture_map": {},
        "target_score": None,
        "match_scores": [0, 0],
        "match_over": False,
        "match_winner": None,
        "show_next_round": False,
        "has_pending_bot": False,
        "opp_first_js_deal": False,
        "last_human_played_table_index": None,
        "pending_bot_captured_indices": [],
        "pending_bot_played_card": None,
        "pending_bot_is_capture": False,
        "pending_bot_is_chkobba": False,
        "last_played_card": None,
        "last_played_by": None,
        "table_cards": [],
        "table_slots": [],
        "human_hand": [],
        "human_captured_count": 0,
        "human_chkobbas": 0,
        "human_is_current": False,
        "bot_name": "",
        "bot_mood": "😐",
        "bot_avatar_url": None,
        "opponent_guest_id": None,
        "opponent_is_human": False,
        "opponent_avatar_color": None,
        "opponent_avatar_initial": None,
        "bot_hand_count": 0,
        "bot_captured_count": 0,
        "bot_chkobbas": 0,
        "move_buttons": [],
        "round_over": False,
        "last_human_move": None,
        "last_bot_move": None,
        "last_human_action": None,
        "last_bot_action": None,
        "final_points": None,
        "round_breakdown": [],
        "commentary_toast": None,
        "deck_remaining": 0,
        "awaiting_cut_choice": False,
        "cut_card": None,
        "is_opening_cutter": False,
        "round_end_sweep": None,
    }


@app.route("/api/rooms/quickmatch", methods=["POST"])
@rate_limited("matchmaking")
def api_quickmatch():
    """Join the matchmaking queue or pair with a waiting opponent."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}

    token = session.get("_csrf_token")
    if not token or not hmac.compare_digest(token, str(data.get("_csrf_token", ""))):
        return jsonify({"error": "invalid_csrf"}), 403

    guest_id     = session.get("guest_id", "")
    display_name = session.get("display_name", "Guest")
    target_score = online_target()        # never the client's: one queue for everyone

    queue: MatchmakingQueue = app.matchmaking_queue

    # Try to find an opponent already waiting (never a table whose host left,
    # never someone either player blocked: services/blocks.py).
    from services import blocks

    def _avoid(other: str) -> bool:
        return blocks.either(guest_id, other)

    requeue_restored()
    opponent = queue.pop_opponent(exclude_guest_id=guest_id, avoid=_avoid)
    while opponent:
        waiting = app.game_store.get(opponent["room_id"])
        reason = waiting_close_reason(waiting)
        if waiting is not None and reason is None:
            break
        if reason:
            close_waiting_room(opponent["room_id"], reason)
        opponent = queue.pop_opponent(exclude_guest_id=guest_id, avoid=_avoid)
    if opponent:
        room_id = opponent["room_id"]
        blob = app.game_store.get(room_id)
        if blob is None or blob.get("status") != "waiting" or len(blob.get("players", [])) >= 2:
            # Their room expired — treat as no opponent and queue ourselves.
            opponent = None
        else:
            # Pair: add ourselves as player 1.
            from datetime import datetime, timezone
            presence = _player_presence_fields(guest_id)
            blob["players"].append(
                {
                    "guest_id": guest_id,
                    "display_name": display_name,
                    "seat": 1,
                    "is_bot": False,
                    "connected": False,
                    "sid": None,
                    **presence,
                }
            )
            blob["last_action_at"] = datetime.now(timezone.utc).isoformat()
            blob["visibility"] = "private_matched"
            app.game_store.set(room_id, blob)

            # Notify the opponent that someone joined.
            socketio.emit(
                "matchmaking_status",
                {
                    "status": "matched",
                    "room_id": room_id,
                    "opponent_name": display_name,
                },
                to=room_id,
            )
            socketio.emit(
                "room_player_joined",
                {
                    "seat": 1,
                    "display_name": display_name,
                    "guest_id": guest_id,
                    "avatar_initial": display_name[0].upper(),
                    "avatar_color": avatar_color(guest_id),
                    "avatar_key": presence["avatar_key"],
                    "avatar_url": presence["avatar_url"],
                    "level": presence["level"], "founder": presence["founder"],
                    "room_id": room_id,
                },
                to=room_id,
            )
            logger.info(
                "[matchmaking] paired %s with %s in room %.8s",
                guest_id,
                opponent["guest_id"],
                room_id,
            )
            return jsonify({"matched": True, "room_id": room_id, "opponent": opponent["display_name"]})

    # No opponent — create a waiting room and queue ourselves.
    blob = _create_mp_room("private", guest_id, display_name, target_score, source="matchmaking")
    room_id = blob["room_id"]
    with app.game_store.room_lock(room_id):
        saved = app.game_store.get(room_id) or blob
        saved["queued_at"] = time()       # the place in line survives a restart
        app.game_store.set(room_id, saved, ttl_seconds=7200)
    queue.enqueue(guest_id, display_name, room_id, enqueued_at=saved["queued_at"])

    return jsonify({"matched": False, "room_id": room_id})


@app.route("/api/rooms/cancel_queue", methods=["POST"])
def api_cancel_queue():
    """Remove the current player from the matchmaking queue."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    token = session.get("_csrf_token")
    if not token or not hmac.compare_digest(token, str(data.get("_csrf_token", ""))):
        return jsonify({"error": "invalid_csrf"}), 403

    guest_id = session.get("guest_id", "")
    requeue_restored()
    for room_id in app.matchmaking_queue.cancel(guest_id):
        with app.game_store.room_lock(room_id):
            blob = app.game_store.get(room_id)
            if blob and blob.get("status") == "waiting":
                blob["queued_at"] = None           # never put back in line
                app.game_store.set(room_id, blob, ttl_seconds=7200)
    return jsonify({"ok": True})


_requeue_checked = [0.0]
REQUEUE_EVERY_S = 3.0


def requeue_restored(force: bool = False) -> int:
    """Put back in line the players of the saved matchmaking tables this
    process never queued (a restart or a deploy emptied the queue): at
    their old place, the blocked pairs still apart (pop_opponent).  At most
    every REQUEUE_EVERY_S seconds.  Returns how many came back."""
    now = time()
    if not force and now - _requeue_checked[0] < REQUEUE_EVERY_S:
        return 0
    _requeue_checked[0] = now
    queue: MatchmakingQueue = app.matchmaking_queue
    back = 0
    for room_id in app.game_store.list_active():
        if queue.knows(room_id):
            continue
        blob = app.game_store.get(room_id)
        if (not blob or blob.get("mode") != "1v1" or blob.get("status") != "waiting"
                or blob.get("source") != "matchmaking" or not blob.get("queued_at")
                or len(blob.get("players") or []) != 1 or waiting_close_reason(blob)):
            continue
        host = blob["players"][0]
        queue.enqueue(host.get("guest_id", ""), host.get("display_name", ""), room_id,
                      enqueued_at=float(blob["queued_at"]))
        back += 1
    if back:
        logger.info("[matchmaking] %d waiting player(s) back in line after a restart", back)
    return back


@app.route("/api/rooms/invite", methods=["POST"])
@rate_limited("room_create")
def api_create_invite():
    """Create a private room and return the invite URL."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    token = session.get("_csrf_token")
    if not token or not hmac.compare_digest(token, str(data.get("_csrf_token", ""))):
        return jsonify({"error": "invalid_csrf"}), 403

    guest_id     = session.get("guest_id", "")
    display_name = session.get("display_name", "Guest")
    target_score = _safe_int(data.get("target_score"), 11)
    if target_score not in MP_TARGET_SCORES:
        target_score = 11

    _remember_target(guest_id, "friends_target", target_score)
    blob     = _create_mp_room("private", guest_id, display_name, target_score)
    room_id  = blob["room_id"]
    invite_url = invite_link(f"/play/{room_id}")
    return jsonify({"room_id": room_id, "invite_url": invite_url})


@app.route("/api/rooms/public", methods=["POST"])
@rate_limited("room_create")
def api_create_public_room():
    """Create a public room visible in the lobby."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    token = session.get("_csrf_token")
    if not token or not hmac.compare_digest(token, str(data.get("_csrf_token", ""))):
        return jsonify({"error": "invalid_csrf"}), 403

    guest_id     = session.get("guest_id", "")
    display_name = session.get("display_name", "Guest")
    target_score = online_target()        # lobby tables are online games too

    blob    = _create_mp_room("public", guest_id, display_name, target_score, source="lobby")
    room_id = blob["room_id"]

    # Announce to all current lobby viewers.
    socketio.emit(
        "lobby_update",
        {
            "action": "add",
            "room": {
                "room_id": room_id,
                "creator_name": display_name,
                "creator_initial": display_name[0].upper() if display_name else "?",
                "creator_color": avatar_color(guest_id),
                "target_score": target_score,
            },
        },
        to="lobby",
    )
    lobby_changed()
    return jsonify({"room_id": room_id})


@app.route("/api/rooms/create-bot", methods=["POST"])
@rate_limited("room_create")
def api_create_bot_room():
    """Create a solo-vs-bot room and return its ID.

    The room uses mode='solo' so all existing bot logic applies unchanged.
    The bot seat is pre-filled; the game starts the moment the human connects.
    """
    _ensure_guest_session()
    guest_id     = session.get("guest_id", "")
    display_name = session.get("display_name", "Guest")

    data         = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    target_score = _safe_int(data.get("target_score"), 11)
    if target_score not in MP_TARGET_SCORES:
        target_score = 11

    from datetime import datetime, timezone
    room_id = secrets.token_urlsafe(9)
    now     = datetime.now(timezone.utc).isoformat()
    blob = {
        "room_id":         room_id,
        "mode":            "solo",
        "status":          "waiting",
        "visibility":      "private",
        "created_by":      guest_id,
        "target_score_mp": target_score,
        "created_at":      now,
        "last_action_at":  now,
        "players": [
            {"guest_id": guest_id,  "display_name": display_name, "seat": 0,
             "is_bot": False, "connected": False, "sid": None},
            {"guest_id": "bot",     "display_name": BOT_DEFAULT_NAME, "seat": 1,
             "is_bot": True,  "connected": True,  "sid": None},
        ],
        "chat": [],
    }
    app.game_store.set(room_id, blob)
    return jsonify({"room_id": room_id})


HISTORY_FILTERS = ("all", "online", "bot")
PROFILE_LAST_GAMES = 5          # the profile shows these; "See all" opens /history


def _history_filter() -> str:
    f = request.args.get("filter", "all")
    return f if f in HISTORY_FILTERS else "all"


@app.route("/history")
def history():
    """The full match history (the profile shows the last few), with the
    all / online / vs-computer filter."""
    _ensure_guest_session()
    from services.stats import history as stats_history
    guest_id = session.get("guest_id", "")
    filt = _history_filter()
    games = stats_history(guest_id, limit=100, category=None if filt == "all" else filt)
    return render_template("history.html", games=games, filter=filt, active_tab="profile",
                           **_guest_profile_kwargs())


@app.route("/settings")
def settings_page():
    """Settings (from the gear on the profile, and the desktop avatar menu):
    sound, language, city, cues, blocked players, the account, and About
    (rules, legal pages, contact, feedback, version, credits)."""
    _ensure_guest_session()
    from services import blocks, cities as _cities
    from services.stats import get_pref
    guest_id = session.get("guest_id", "")
    blocked = [{**b, "display_name": b["display_name"] or "Player", "avatar_url": _player_avatar_url(b["avatar_key"], b["guest_id"]),
                "avatar_color": avatar_color(b["guest_id"])} for b in blocks.listing(guest_id)]
    return render_template("settings.html", blocked=blocked, active_tab="profile",
                           score_help_pref=get_pref(guest_id, "score_help"),
                           city=_cities.get(guest_id), city_keys=_cities.CITIES,
                           **_guest_profile_kwargs())


@app.route("/goals")
def goals_page():
    """The phone tab "Goals": today's missions, the weekly chest, the daily reward, the first goals."""
    _ensure_guest_session()
    from services import missions
    from services.stats import GOAL_XP, goals, summary
    guest_id = session.get("guest_id", "")
    g.missions_state = missions.state(guest_id, mark_seen=True)      # writes today's 3 and marks the reached ones seen
    return render_template("goals.html", st=summary(guest_id), goals=goals(guest_id),
                           goal_xp=GOAL_XP, active_tab="goals", **_guest_profile_kwargs())


def _lb_people(guest_ids: list[str]) -> dict:
    """{guest_id: {name, avatar_url, level, founder}} for leaderboard rows."""
    from services.stats import badges_for
    ids = sorted({x for x in guest_ids if x})
    if not ids:
        return {}
    from models.db import get_connection
    conn = get_connection()
    try:
        marks = ",".join("?" * len(ids))
        rows = {r["guest_id"]: dict(r) for r in conn.execute(
            f"SELECT guest_id, display_name, avatar_key, city FROM guests WHERE guest_id IN ({marks})", ids)}
    finally:
        conn.close()
    lv = badges_for(ids)
    out = {}
    for x in ids:
        r = rows.get(x) or {}
        key = r.get("avatar_key")
        out[x] = {"name": r.get("display_name") or "Player", "city": r.get("city"),
                  "avatar_url": _player_avatar_url(key if key and is_shown_avatar_key(key) else None, x),
                  "level": lv.get(x, {}).get("level", 1), "founder": lv.get(x, {}).get("founder", False)}
    return out


def _leaderboard_data(guest_id: str) -> dict:
    """What the leaderboard page shows (services/leaderboard.py)."""
    from services import leaderboard as LB
    from services import weeks
    from ui.accounts import account_required
    LB.close_week()                                    # the weekly reset: last week's awards, once
    from services import cities
    board = LB.standings()
    top = board["ranked"][:LB.TOP]
    podium = LB.podium()
    gated = account_required(guest_id, "leaderboard") is not None
    mine = None if gated else LB.me(board, guest_id)
    people = _lb_people([r["guest_id"] for r in top] + [p["guest_id"] for p in podium] + [guest_id])
    city = cities.get(guest_id)
    return {"top": top, "podium": podium, "mine": mine, "gated": gated, "people": people,
            "cities": cities.ranking(board["ranked"], board["city"]), "city": city, "city_keys": cities.CITIES,
            "top_per_city": cities.TOP_PER_CITY,
            "reset_s": weeks.seconds_to_reset(), "min_games": LB.MIN_GAMES, "cap": LB.CAP,
            "in_top": bool(mine and mine.get("rank") and mine["rank"] <= LB.TOP)}


@app.route("/leaderboard")
def leaderboard_page():
    """The weekly leaderboard: top 50, the player's own rank, last week's podium."""
    _ensure_guest_session()
    guest_id = session.get("guest_id", "")
    return render_template("leaderboard.html", lb=_leaderboard_data(guest_id), active_tab="leaderboard",
                           **_guest_profile_kwargs())


@app.route("/profile")
def profile():
    """The player: identity, the stat tiles, the Chkobba stats and the last
    games. Settings and the account are on /settings, the full history on /history."""
    # Older links: the account flows (?account=, ?signin=1, ?save=) moved to
    # Settings, the history filter to /history.
    if any(k in request.args for k in ("account", "signin", "save")):
        return redirect(url_for("settings_page", **request.args) + "#account")
    if "filter" in request.args:
        return redirect(url_for("history", filter=_history_filter()))
    _ensure_guest_session()
    from services.stats import feats_summary, history as stats_history, period_stats, summary
    guest_id = session.get("guest_id", "")
    _st, _feats = summary(guest_id), feats_summary(guest_id)
    games = stats_history(guest_id, limit=PROFILE_LAST_GAMES + 1)
    from services import leaderboard as _lb
    _lb.close_week()                                   # the weekly reset's badges, if nobody opened the leaderboard yet
    from services import player_numbers
    return render_template(
        "profile.html",
        public_number=player_numbers.fmt(player_numbers.for_guest(guest_id)),
        st=_st,
        feats=_feats,
        periods=period_stats(guest_id, _st, _feats),
        games=games[:PROFILE_LAST_GAMES],
        more_games=len(games) > PROFILE_LAST_GAMES,
        **_guest_profile_kwargs(),
    )


@app.route("/health")
def health():
    """For an external uptime monitor (docs/OPERATIONS.md): 200 when the app
    answers and the database answers a query, else 503. No cookies, no guest,
    nothing personal; never cached."""
    import time as _t
    t0 = _t.monotonic()
    db_ok = True
    try:
        from models.db import get_connection
        conn = get_connection()
        try:
            conn.execute("SELECT 1").fetchone()
        finally:
            conn.close()
    except Exception:
        db_ok = False
        logger.exception("[health] database check failed")
    from services.admin_stats import version
    body = {"status": "ok" if db_ok else "error", "database": "ok" if db_ok else "error",
            "version": version(), "ms": round((_t.monotonic() - t0) * 1000)}
    resp = jsonify(body)
    resp.status_code = 200 if db_ok else 503
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/api/feedback", methods=["POST"])
def api_feedback():
    """"Feedback / Report a bug" (js/feedback.js): stored for the admins
    (services/feedback.py), with the page, browser, screen, language, app
    version and current game attached. At most 3 in 10 minutes per player."""
    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    guest_id = _ensure_guest_session(create=True)
    from services import feedback, rate_limit
    if not rate_limit.hit("feedback", guest_id):
        return jsonify({"error": "rate_limited", "retry_after": rate_limit.retry_after("feedback", guest_id)}), 429
    entry, err = feedback.validate(data)
    if err:
        return jsonify({"error": err}), 400
    game_id = feedback.game_id_from(entry["page"], [session.get("solo_room_id"), session.get("team_room_id")])
    fid = feedback.add(guest_id, entry, browser=request.headers.get("User-Agent", ""),
                       version=feedback.version_line(data.get("app_version")), game_id=game_id)
    logger.info("[feedback] #%d %s", fid, entry["kind"])
    return jsonify({"ok": True})


DELETE_WORD = "DELETE"      # typed by the player to confirm, the same in every language


@app.route("/api/account/delete", methods=["POST"])
@rate_limited("room_create")
def api_delete_account():
    """The player deletes their own account: the same erasure as the admin's
    (services/moderation.delete_account): name, picture, friends, chat lines
    and identity go; the game results stay, anonymous. Then a fresh start."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    if not _json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    if str(data.get("confirm", "")).strip() != DELETE_WORD:
        return jsonify({"error": "confirm_delete"}), 400
    guest_id = session.get("guest_id", "")
    if not guest_id:
        return jsonify({"error": "missing_guest"}), 404
    from services.moderation import delete_account
    if not delete_account(guest_id, reason="deleted by the player", admin="self", ip=None):
        return jsonify({"error": "missing_guest"}), 404
    session.clear()
    g.clear_identity_cookie = True
    g.identity_cookie = None
    logger.info("[account] %.8s deleted their account", guest_id)
    return jsonify({"ok": True, "redirect": url_for("index")})


@app.route("/api/rooms/<room_id>/cancel", methods=["POST"])
def api_cancel_room(room_id: str):
    """Room creator cancels a waiting (or starting) room."""
    _ensure_guest_session()
    if not _json_csrf_ok(request.get_json(force=True, silent=True) or {}):
        return jsonify({"error": "invalid_csrf"}), 403
    guest_id = session.get("guest_id", "")
    blob = app.game_store.get(room_id)
    if blob is None:
        return jsonify({"error": "room_not_found"}), 404
    players = blob.get("players", [])
    if not players or players[0].get("guest_id") != guest_id:
        return jsonify({"error": "host_only_cancel"}), 403
    if blob.get("status") not in ("waiting", "starting"):
        return jsonify({"error": "cannot_cancel_started"}), 400
    app.game_store.delete(room_id)
    socketio.emit("room_closed", {"room_id": room_id}, to=room_id)
    if blob.get("visibility") == "public":
        socketio.emit("lobby_update", {"action": "remove", "room_id": room_id}, to="lobby")
    lobby_changed()
    return jsonify({"ok": True, "redirect": url_for("lobby")})


@app.route("/api/solo/leave", methods=["POST"])
def api_solo_leave():
    """End the browser's solo bot game and return to the home screen."""
    _ensure_guest_session()
    data = request.get_json(force=True, silent=True) or {}
    token = session.get("_csrf_token")
    if not token or not hmac.compare_digest(token, str(data.get("_csrf_token", ""))):
        return jsonify({"error": "invalid_csrf"}), 403
    room_id = session.pop("solo_room_id", None)
    if room_id:
        _abandon_solo(room_id)
        app.game_store.delete(room_id)
    return jsonify({"ok": True, "redirect": url_for("index")})


def _abandon_solo(room_id: str) -> None:
    """Leaving a solo game before it ends counts as a loss (stats only)."""
    if not room_id or app.game_store.get(room_id) is None:
        return
    try:
        m = GameManager.load(room_id, app.game_store)
        if m is not None and m.mode == "solo":
            m.record_abandon(m.human_id)
    except Exception:
        logger.exception("stats: solo abandon failed  room=%.8s", room_id)


@app.route("/restart", methods=["POST"])
@rate_limited("room_create")
@csrf_protect
def restart():
    room_id = session.pop("solo_room_id", None)
    if room_id:
        _abandon_solo(room_id)
        app.game_store.delete(room_id)
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# Admin utilities
# ---------------------------------------------------------------------------

@app.route("/admin/cleanup", methods=["POST"])
def admin_cleanup():
    """Delete match_over rooms older than 1 hour.

    Protected by ADMIN_TOKEN env var.  Call with:
        curl -X POST -H "X-Admin-Token: <token>" http://host/admin/cleanup
    Without the right token it answers 404, like every /admin URL.
    """
    from datetime import datetime, timezone, timedelta

    expected = os.environ.get("ADMIN_TOKEN", "")
    provided = request.headers.get("X-Admin-Token", "") or request.form.get("admin_token", "")
    if not expected or not hmac.compare_digest(expected, provided):
        return "", 404

    cutoff = datetime.now(timezone.utc) - timedelta(hours=1)
    deleted: list[str] = []

    for room_id in app.game_store.list_active():
        blob = app.game_store.get(room_id)
        if blob is None:
            continue
        if blob.get("status") != "match_over":
            continue
        last_action = blob.get("last_action_at", "")
        try:
            if datetime.fromisoformat(last_action) < cutoff:
                app.game_store.delete(room_id)
                deleted.append(room_id)
        except (ValueError, TypeError):
            pass

    logger.info("Admin cleanup: removed %d stale match_over rooms", len(deleted))
    return jsonify({"deleted": len(deleted), "room_ids": deleted})


# ═══════════════════════════════════════════════════════════════════════════
# 2 vs 2 TEAM MODE — you + a bot partner (seats 0 & 2) vs two bots (1 & 3).
#
# Deliberately lean: no cut ceremony, no sockets. The client plays a card via
# one POST; the server applies it, lets every bot play until it is the human's
# turn again, and returns the moves as an ordered *event script* the client
# animates. Same Chkobba rules; scoring pools captures by team (seat % 2).
# ═══════════════════════════════════════════════════════════════════════════

TEAM_SEAT_NAMES = {0: "", 1: "Salah", 2: "Sahbi", 3: "Karim"}  # 2 = partner; 0 = "you" (the page's text)
TEAM_TTL_SECONDS = 86400


def _team_room_id() -> str:
    rid = session.get("team_room_id")
    if not rid:
        rid = "team_" + secrets.token_hex(12)
        session["team_room_id"] = rid
    return rid


class TeamGame:
    """Match state for one 2v2 session (human always seat 0)."""

    def __init__(self, room_id: str):
        self.room_id = room_id
        self.state: GameState | None = None
        self.target: int = 11
        self.difficulty: str = "medium"
        self.match_scores: list[int] = [0, 0]   # [your team, their team]
        self.opener: int = 0
        self.round_over: bool = False
        self.round_points_last: list[int] | None = None
        self.match_over: bool = False
        self.match_winner: int | None = None
        # Unified with solo/1v1: stable felt slots + last-move tracking.
        self.table_slots: list = []
        self.last_played_card: str | None = None
        self.last_played_by: int | None = None       # seat that made the last play
        self.last_action: dict | None = None         # {seat, played, captured, chkobba}
        self.moves_played: int = 0                   # moves this round (0 = fresh deal)
        self.owner: str = ""                         # guest id of the human (stats)
        self.started_at: float | None = None
        self.recorded: bool = False
        self.match_feats: list[dict] = []            # per seat: Chkobbas, 7aya, bermilas (stats)

    # ── persistence ──────────────────────────────────────────────────────
    def _blob(self) -> dict:
        st = self.state
        return {
            "kind": "team2v2",
            "target": self.target,
            "difficulty": self.difficulty,
            "match_scores": self.match_scores,
            "opener": self.opener,
            "round_over": self.round_over,
            "round_points_last": self.round_points_last,
            "match_over": self.match_over,
            "match_winner": self.match_winner,
            "last_played_card": self.last_played_card,
            "last_played_by": self.last_played_by,
            "last_action": self.last_action,
            "moves_played": self.moves_played,
            "owner": self.owner,
            "started_at": self.started_at,
            "recorded": self.recorded,
            "match_feats": self.match_feats,
            "table_slots": [card_to_data(c) if c is not None else None for c in self.table_slots],
            "state": None if st is None else {
                "players": [
                    {"hand": [card_to_data(c) for c in p.hand],
                     "captured": [card_to_data(c) for c in p.captured_cards],
                     "chkobbas": p.chkobbas}
                    for p in st.players
                ],
                "table": [card_to_data(c) for c in st.table_cards],
                "deck": [card_to_data(c) for c in st.deck],
                "current": st.current_player,
                "last_capturer": st.last_capturer,
            },
        }

    def save(self) -> None:
        app.game_store.set(self.room_id, self._blob(), ttl_seconds=TEAM_TTL_SECONDS)

    @classmethod
    def load(cls, room_id: str) -> "TeamGame | None":
        blob = app.game_store.get(room_id)
        if not blob or blob.get("kind") != "team2v2":
            return None
        return cls.from_blob(room_id, blob)

    @classmethod
    def from_blob(cls, room_id: str, blob: dict) -> "TeamGame":
        """A match from its stored dict (``_blob()``); online rooms keep it inside the room."""
        g = cls(room_id)
        g.target = blob.get("target", 11)
        g.difficulty = blob.get("difficulty", "medium")
        g.match_scores = list(blob.get("match_scores", [0, 0]))
        g.opener = blob.get("opener", 0)
        g.round_over = blob.get("round_over", False)
        g.round_points_last = blob.get("round_points_last")
        g.match_over = blob.get("match_over", False)
        g.match_winner = blob.get("match_winner")
        g.last_played_card = blob.get("last_played_card")
        g.last_played_by = blob.get("last_played_by")
        g.last_action = blob.get("last_action")
        g.moves_played = blob.get("moves_played", 0)
        g.owner = blob.get("owner", "")
        g.started_at = blob.get("started_at")
        g.recorded = blob.get("recorded", False)
        g.match_feats = list(blob.get("match_feats") or [])
        g.table_slots = [card_from_data(c) if c is not None else None
                         for c in blob.get("table_slots", [])]
        sd = blob.get("state")
        if sd:
            players = []
            for i, p in enumerate(sd["players"]):
                ps = PlayerState(player_id=i)
                ps.hand = [card_from_data(c) for c in p["hand"]]
                ps.captured_cards = [card_from_data(c) for c in p["captured"]]
                ps.chkobbas = p["chkobbas"]
                players.append(ps)
            g.state = GameState(
                players=players,
                table_cards=[card_from_data(c) for c in sd["table"]],
                deck=[card_from_data(c) for c in sd["deck"]],
                current_player=sd["current"],
                last_capturer=sd.get("last_capturer"),
            )
            # Rebuild slots if missing / out of sync with the table.
            slot_cards = [c for c in g.table_slots if c is not None]
            if sorted(map(str, slot_cards)) != sorted(map(str, g.state.table_cards)):
                g.table_slots = _tslot_populate(list(g.state.table_cards))
        return g

    @classmethod
    def create(cls, room_id: str, target: int, difficulty: str) -> "TeamGame":
        g = cls(room_id)
        g.target = target
        g.difficulty = difficulty if difficulty in BOT_DIFFICULTIES else "medium"
        g.state = create_team_initial_state(opener=g.opener)
        g.table_slots = _tslot_populate(list(g.state.table_cards))
        g.owner = session.get("guest_id", "")
        g.started_at = time()
        g.save()
        return g

    def record_stats(self, result: str, abandoned: bool = False, uncounted: bool | None = None) -> None:
        """Once per match: the human's team result, in the 'bot' category."""
        if self.recorded or not self.owner:
            return
        from services.stats import record_game
        _later(record_game, self.owner, match_key=f"{self.room_id}:{int(self.started_at or 0)}", mode="2v2",
                    category="bot", opponents=[TEAM_SEAT_NAMES[1], TEAM_SEAT_NAMES[3]], opponent_bots=[True, True],
                    my_score=self.match_scores[0], opp_score=self.match_scores[1], result=result,
                    duration_s=int(time() - self.started_at) if self.started_at else None,
                    abandoned=abandoned, feats=self.match_feats[0] if self.match_feats else None,
                    uncounted=uncounted, bot_level=self.difficulty)
        self.recorded = True

    # ── play ─────────────────────────────────────────────────────────────
    def _bot_move(self) -> Move:
        try:
            return computer_move.choose(self.state, self.difficulty, where="2v2", fallback=get_greedy_move)
        except Exception:
            logger.exception("Team PIMC failed; greedy fallback")
            return get_greedy_move(self.state)

    def _apply_and_event(self, move: Move) -> dict:
        st = self.state
        seat = st.current_player
        chk_before = st.players[seat].chkobbas
        hands_before = sum(len(p.hand) for p in st.players)
        captured_strs = [card_to_str(c) for c in move.captured_cards]

        st.apply_move(move)
        self.table_slots = _tslot_sync_after_move(self.table_slots, move, st.table_cards)
        self.moves_played += 1

        is_chkobba = st.players[seat].chkobbas > chk_before
        self.last_played_card = card_to_str(move.played_card)
        self.last_played_by = seat
        self.last_action = {
            "seat": seat, "played": card_to_str(move.played_card),
            "captured": captured_strs, "chkobba": is_chkobba,
        }

        dealt = sum(len(p.hand) for p in st.players) > hands_before - 1
        event = {
            "seat": seat,
            "played": card_to_str(move.played_card),
            "captured": captured_strs,
            "chkobba": is_chkobba,
            "table_slots": _tslot_view(self.table_slots, st.table_cards),
            "your_hand": [card_to_str(c) for c in st.players[0].hand],
            "counts": {str(i): len(st.players[i].hand) for i in (1, 2, 3)},
            "dealt": dealt,
            "last_action": self.last_action,
        }
        if st.is_round_over:
            self._finish_round()
        return event

    def run_bots(self) -> list[dict]:
        """Let bots play until it is the human's turn again (or round over)."""
        events = []
        while (self.state is not None and not self.round_over
               and self.state.current_player != 0):
            events.append(self._apply_and_event(self._bot_move()))
        return events

    def play_human(self, hand_index: int, table_indices: list[int]):
        """Apply the human's move. *table_indices* index into state.table_cards
        (the ids exposed via table_slots). Returns (events, error)."""
        st = self.state
        if st is None or self.round_over or self.match_over:
            return None, "no_active_game"
        if st.current_player != 0:
            return None, "not_your_turn"
        hand = st.players[0].hand
        if not (0 <= hand_index < len(hand)):
            return None, "invalid_hand_selection"
        try:
            captured = [st.table_cards[i] for i in table_indices]
        except (IndexError, TypeError):
            return None, "invalid_table_selection"
        chosen = hand[hand_index]
        want = sorted(map(str, captured))
        target = None
        for m in st.legal_moves():
            if m.played_card == chosen and sorted(map(str, m.captured_cards)) == want:
                target = m
                break
        if target is None:
            return None, "illegal_move"
        events = [self._apply_and_event(target)]
        events.extend(self.run_bots())
        self.save()
        return events, None

    def _finish_round(self) -> None:
        pts = self.state.team_round_points()
        from services.stats import add_feats, round_feats
        self.match_feats = add_feats(self.match_feats, round_feats(self.state, team=True))
        self.round_points_last = pts
        self.match_scores[0] += pts[0]
        self.match_scores[1] += pts[1]
        self.round_over = True
        hi = max(self.match_scores)
        if hi >= self.target and self.match_scores[0] != self.match_scores[1]:
            self.match_over = True
            self.match_winner = 0 if self.match_scores[0] > self.match_scores[1] else 1
            self.record_stats("W" if self.match_winner == 0 else "L")

    def next_round(self) -> tuple[dict, list[dict]]:
        """Start the next round. Returns (view_before_bots, events) so the client
        can render the fresh deal first and then animate any bot opening moves."""
        if self.match_over:
            return self.view(), []
        self.opener = (self.opener + 1) % 4
        self.round_over = False
        self.round_points_last = None
        self.last_played_card = None
        self.last_played_by = None
        self.last_action = None
        self.moves_played = 0
        self.state = create_team_initial_state(opener=self.opener)
        self.table_slots = _tslot_populate(list(self.state.table_cards))
        view_pre = self.view()
        events = self.run_bots()   # a bot may open the round
        self.save()
        return view_pre, events

    # ── view ─────────────────────────────────────────────────────────────
    def _capture_map(self) -> dict:
        """Same shape as solo: {hand_index: [{table_indices, is_capture}, …]}."""
        st = self.state
        if st is None or st.current_player != 0:
            return {}
        out: dict = {}
        for move in st.legal_moves():
            hand_idx, table_idxs = _move_to_indices(st, move, 0)
            out.setdefault(hand_idx, []).append({
                "table_indices": table_idxs,
                "is_capture": move.is_capture,
            })
        return out

    def _team_breakdown(self) -> list[dict]:
        st = self.state
        pools: list[list[Card]] = [[], []]
        chk = [0, 0]
        for p in st.players:
            pools[p.player_id % 2].extend(p.captured_cards)
            chk[p.player_id % 2] += p.chkobbas
        den = [sum(1 for c in pool if c.suit == Suit.DENARI) for pool in pools]
        sb = Card(Suit.DENARI, Rank.SEVEN)
        b = tunisian_barmila_points(pools[0], pools[1])
        rows = [
            {"label": {"key": "score.chkobbas"}, "us": chk[0], "them": chk[1]},
            {"label": {"key": "score.most_cards_count", "params": {"a": len(pools[0]), "b": len(pools[1])}},
             "us": 1 if len(pools[0]) > len(pools[1]) else 0,
             "them": 1 if len(pools[1]) > len(pools[0]) else 0},
            {"label": {"key": "score.most_dinari_count", "params": {"a": den[0], "b": den[1]}},
             "us": 1 if den[0] > den[1] else 0, "them": 1 if den[1] > den[0] else 0},
            {"label": {"key": "score.seven_dinari"},
             "us": 1 if sb in pools[0] else 0, "them": 1 if sb in pools[1] else 0},
            {"label": {"key": "score.barmila"}, "us": b[0], "them": b[1]},
        ]
        return rows

    def view(self) -> dict:
        st = self.state
        if st is None:
            return {"active": False}
        team_captured = [0, 0]
        team_chk = [0, 0]
        for p in st.players:
            team_captured[p.player_id % 2] += len(p.captured_cards)
            team_chk[p.player_id % 2] += p.chkobbas
        return {
            "active": True,
            "hand": [card_to_str(c) for c in st.players[0].hand],
            "table_slots": _tslot_view(self.table_slots, st.table_cards),
            "counts": {str(i): len(st.players[i].hand) for i in (1, 2, 3)},
            "team_captured": team_captured,
            "team_chkobbas": team_chk,
            "deck": len(st.deck),
            "your_turn": (st.current_player == 0 and not self.round_over
                          and not self.match_over),
            "current_seat": st.current_player,
            "moves_played": self.moves_played,
            "capture_map": self._capture_map(),
            "last_played_card": self.last_played_card,
            "last_played_by": self.last_played_by,
            "last_action": self.last_action,
            "match_scores": self.match_scores,
            "target": self.target,
            "difficulty": self.difficulty,
            "round_over": self.round_over,
            "round_points": self.round_points_last,
            "round_breakdown": self._team_breakdown() if self.round_over else [],
            "match_over": self.match_over,
            "match_winner": self.match_winner,
            # The results screen's highlights: your Chkobbas and 7aya in the match.
            "my_match_feats": (self.match_feats[0] if self.match_feats else None) if self.match_over else None,
            "names": TEAM_SEAT_NAMES,
        }


@app.route("/team")
def team_page():
    _ensure_guest_session()
    game = TeamGame.load(session.get("team_room_id", "")) if session.get("team_room_id") else None
    if game is not None:
        stale_games.touch(game.room_id)
    tv = game.view() if game else {"active": False}
    profile = _guest_profile_kwargs(in_game=bool(tv.get("active")) and not tv.get("match_over"))
    return render_template(
        "team.html",
        team_view=tv,
        target_scores=TARGET_SCORES,
        **profile,
    )


@app.route("/team/start", methods=["POST"])
@rate_limited("room_create")
@csrf_protect
def team_start():
    _ensure_guest_session()
    target = request.form.get("target_score", type=int)
    if target not in TARGET_SCORES:
        target = 11
    _remember_target(session.get("guest_id", ""), "bots_target", target)
    difficulty = request.form.get("bot_difficulty", "medium")
    old = TeamGame.load(session.get("team_room_id", "")) if session.get("team_room_id") else None
    if old is not None and old.state is not None and not old.match_over:
        old.record_stats("L", abandoned=True)          # replacing a match in progress = leaving it
    TeamGame.create(_team_room_id(), target, difficulty)
    return redirect(url_for("team_page"))


@app.route("/team/restart", methods=["POST"])
@rate_limited("room_create")
@csrf_protect
def team_restart():
    rid = session.pop("team_room_id", None)
    if rid:
        game = TeamGame.load(rid)
        if game is not None and game.state is not None and not game.match_over:
            game.record_stats("L", abandoned=True)      # quitting a match = a loss
        app.game_store.delete(rid)
    return redirect(url_for("team_page"))


@app.route("/api/team/play", methods=["POST"])
@rate_limited("game")
@csrf_protect
def api_team_play():
    with app.game_store.room_lock(session.get("team_room_id", "")):
        return _team_play()


def _team_play():
    game = TeamGame.load(session.get("team_room_id", "")) if session.get("team_room_id") else None
    if game is None:
        return jsonify({"error": "no_active_game"}), 404
    stale_games.touch(game.room_id)
    hand_index = request.form.get("hand_index", type=int)
    try:
        table_indices = json.loads(request.form.get("table_indices", "[]"))
        assert isinstance(table_indices, list)
        table_indices = [int(i) for i in table_indices]
    except Exception:
        return jsonify({"error": "move_not_possible"}), 400
    if hand_index is None:
        return jsonify({"error": "missing_card"}), 400
    events, err = game.play_human(hand_index, table_indices)
    if err:
        return jsonify({"error": err, "view": game.view()}), 400
    return jsonify({"events": events, "view": game.view()})


@app.route("/api/team/next_round", methods=["POST"])
@rate_limited("game")
@csrf_protect
def api_team_next_round():
    with app.game_store.room_lock(session.get("team_room_id", "")):
        return _team_next_round()


def _team_next_round():
    game = TeamGame.load(session.get("team_room_id", "")) if session.get("team_room_id") else None
    if game is None:
        return jsonify({"error": "no_active_game"}), 404
    stale_games.touch(game.room_id)
    if not game.round_over or game.match_over:
        return jsonify({"error": "round_not_over"}), 400
    view_pre, events = game.next_round()
    return jsonify({"view_pre": view_pre, "events": events, "view": game.view()})


# ---------------------------------------------------------------------------
# Register SocketIO event handlers.
# Must come AFTER all symbols in this module are defined (sockets.py imports
# app, socketio, GameManager, etc. from here) but BEFORE socketio.run()
# blocks.  This placement ensures handlers are registered when the server is
# started with `python app.py` (where __name__ == "__main__" would block).
# ---------------------------------------------------------------------------
# Ensure `import ui.app` points to this exact module instance when the app is
# launched as a script (`python ui/app.py`).  Without this alias, ui.sockets
# can import a second module instance, causing event handlers to bind to a
# different SocketIO object than the one that is actually serving requests.
if __name__ == "__main__":
    sys.modules.setdefault("ui.app", sys.modules[__name__])

# Test-only routes (CHKOBBA_TEST_HOOKS=1, never in production): see ui/test_hooks.py.
from ui import test_hooks  # noqa: E402

if test_hooks.enabled(IS_PRODUCTION):
    test_hooks.register(app, GameManager, lambda: app.game_store)

import ui.sockets  # noqa: F401, E402
import ui.team_online  # noqa: F401, E402  (online 2v2: rooms, matchmaking, the 4-seat match)

# The admin area (/admin): 404 unless ADMIN_USERNAME, ADMIN_PASSWORD_HASH and
# ADMIN_TOTP_SECRET are set (services/admin_auth.py).
from ui.admin import bp as _admin_bp  # noqa: E402
app.register_blueprint(_admin_bp)

# Saved accounts: sign-in methods, recovery code, photo (ui/accounts.py, docs/ACCOUNTS.md).
from ui.accounts import bp as _accounts_bp  # noqa: E402
app.register_blueprint(_accounts_bp)
from ui.pwa import bp as _pwa_bp  # noqa: E402
app.register_blueprint(_pwa_bp)

# Games nobody has been at for 15 minutes end on their own (services/stale_games.py):
# the restored rooms now, then a background sweep.
stale_games.start()

# Connection health (services/conn_health.py): event-loop lag probe, one
# server sample a minute, counts written to the database every minute.
from services import conn_health as _conn_health  # noqa: E402
_conn_health.start(socketio, getattr(app.game_store, "pending", None))


def _on_stale_room(room_id: str) -> None:
    """Another instance saved a newer copy of this room (a deploy overlap):
    this instance's copy was not saved.  The pages connected here join again,
    which reloads the room from the database and sends them its real state."""
    peek = getattr(app.game_store, "peek", None)
    old = peek(room_id) if peek else None
    people = (old or {}).get("seats") or (old or {}).get("players") or []
    for p in people:
        if p and p.get("sid"):
            socketio.emit("resync_needed", {"room_id": room_id}, to=p["sid"])


if hasattr(app.game_store, "on_stale"):
    app.game_store.on_stale = _on_stale_room


def _on_given_room(room_id: str) -> None:
    """This (old) instance handed the room to the new one (a deploy overlap,
    services/game_store "Handoff on demand"): its pages still connected here
    are told the server is updating and are closed, so they reconnect at once
    (a short random 0.1-0.6 s), now to the new instance, where the game is."""
    from ui.sockets import _room_to_sids
    peek = getattr(app.game_store, "peek", None)
    old = peek(room_id) if peek else None
    people = (old or {}).get("seats") or (old or {}).get("players") or []
    sids = {p["sid"] for p in people if p and p.get("sid")} | set((_room_to_sids.get(room_id) or {}).values())
    for sid in sids:
        socketio.emit("server_restart", {"reason": "handoff", "retry_min_ms": 100, "retry_max_ms": 600}, to=sid)

    def close():
        socketio.sleep(0.3)                   # let the message leave first
        for sid in sids:
            try:
                socketio.server.disconnect(sid, namespace="/")
            except Exception:
                pass
    if sids:
        socketio.start_background_task(close)


if hasattr(app.game_store, "on_given"):
    app.game_store.on_given = _on_given_room
if hasattr(app.game_store, "busy"):
    # Somebody is connected here: only then does the store watch leases and
    # handoff requests, or list the saved rooms (Neon scale to zero).
    app.game_store.busy = lambda: _conn_health.sockets() > 0

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # Local development:  python ui/app.py
    # Production:         python serve.py   (see serve.py)
    _port = int(os.environ.get("PORT", "5000"))
    _host = os.environ.get("HOST", "0.0.0.0")
    print("Chkobba Web UI — http://127.0.0.1:%s  (async_mode=%s)" % (_port, _ASYNC_MODE))
    from services import lifecycle as _lifecycle
    _lifecycle.install_signal_handlers(socketio, app.game_store)
    socketio.run(app, host=_host, port=_port, debug=FLASK_DEBUG, use_reloader=FLASK_DEBUG)
