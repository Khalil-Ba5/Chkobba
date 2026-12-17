"""Saved accounts: the player's side (services/accounts.py, docs/ACCOUNTS.md).

Profile → Account: status, linked methods (unlink while another remains),
the provider photo choice. Every POST needs the session's CSRF token.
"""
from __future__ import annotations

import logging
import time

from flask import Blueprint, jsonify, redirect, request, session

from services import account_prompts, accounts, oauth, recovery

logger = logging.getLogger(__name__)

bp = Blueprint("accounts", __name__)

PENDING_PHOTO_S = 600         # the provider photo's URL is kept this long, in the session only


def _app():
    import ui.app as A
    return A


def _csrf_ok(data: dict) -> bool:
    return _app()._json_csrf_ok(data)


def _guest() -> str | None:
    return session.get("guest_id") or None


def pending_photo() -> dict | None:
    """The photo offered after a sign-in ("Use my photo" / "Keep my current
    picture"); None once answered or after 10 minutes."""
    p = session.get("pending_photo")
    if not p or p.get("exp", 0) < time.time() or p.get("guest") != _guest():
        if p:
            session.pop("pending_photo", None)
        return None
    return p


def offer_photo(guest_id: str, provider: str, url: str | None) -> None:
    """After a link or sign-in: offer the provider photo (never applied by itself)."""
    if url and accounts.photo_host_ok(url):
        session["pending_photo"] = {"guest": guest_id, "provider": provider, "url": url,
                                    "exp": time.time() + PENDING_PHOTO_S}


# Where a sign-in may send the player back: these paths only (no open redirects).
NEXT_PATHS = ("/", "/profile", "/settings", "/friends", "/lobby")
INTENTS = ("link", "signin", "photo")


def safe_next(path: str | None) -> str:
    return path if path in NEXT_PATHS else "/"


def _back(flow_or_next, status: str):
    nxt = safe_next(flow_or_next.get("next") if isinstance(flow_or_next, dict) else flow_or_next)
    if nxt == "/profile":           # the account section moved to Settings
        nxt = "/settings"
    anchor = "#account" if nxt == "/settings" else ""
    return redirect(f"{nxt}?account={status}{anchor}")


def providers_on() -> list[str]:
    return [p for p in ("google", "facebook", "apple") if oauth.enabled(p)]


@bp.app_context_processor
def _account_context():
    def account_info():
        from flask import g
        if "account_info" not in g:
            gid = _guest() or ""
            ms = accounts.methods(gid) if gid else []
            names = [m["method"] for m in ms]
            g.account_info = {
                "saved": bool(ms),
                "methods": [dict(m, email=accounts.mask_email(m["email"])) for m in ms],
                "names": names,
                "can_unlink": len(ms) > 1,
                "photo": accounts.photo(gid) if gid else None,
                "pending_photo": pending_photo(),
                "has_code": recovery.has_code(gid) if gid else False,
                "merge": merge_view(),
                "in_app": account_prompts.in_app_browser(request.headers.get("User-Agent")),
            }
            # In the order the buttons show (Facebook first inside its own apps).
            g.account_info["providers"] = account_prompts.button_order(providers_on(), g.account_info["in_app"])
        return g.account_info

    def account_prompt():
        """The "save your progress" card's moment, or None (home page only)."""
        from flask import g
        if "account_prompt" not in g:
            gid = _guest()
            g.account_prompt = account_prompts.pick(gid) if gid and providers_on() else None
        return g.account_prompt
    def account_reward_new():
        """True once, on the page after a save that granted the reward."""
        from flask import g
        if "account_reward_new" not in g:
            g.account_reward_new = bool(session.pop("reward_new", False))
        return g.account_reward_new
    return {"account_info": account_info, "account_prompt": account_prompt,
            "account_reward_new": account_reward_new}


def account_required(guest_id: str | None, moment: str):
    """For the moments that need a saved account (adding a friend; the weekly
    leaderboard when it exists): None when saved, else the 403 to answer."""
    if guest_id and accounts.is_saved(guest_id):
        return None
    return jsonify({"error": "account_required", "moment": moment}), 403


@bp.route("/api/account/results-prompt", methods=["POST"])
def api_results_prompt():
    """The results screen asks, once the game is over: {html} of the save card
    after a win or a game with a Chkobba (services/account_prompts.py
    pick_results, same rules as the home card), or {html: null}."""
    from flask import render_template
    data = request.get_json(force=True, silent=True) or {}
    if not _csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    gid = _guest()
    kind = account_prompts.pick_results(gid) if gid and providers_on() else None
    if not kind:
        return jsonify({"ok": True, "html": None})
    return jsonify({"ok": True, "moment": account_prompts.RESULTS,
                    "html": render_template("partials/account_results.html", kind=kind)})


@bp.route("/api/account/prompt", methods=["POST"])
def api_prompt():
    """{action: "dismiss", moment}: "Not now" on the save card."""
    data = request.get_json(force=True, silent=True) or {}
    if not _csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    gid = _guest()
    if not gid:
        return jsonify({"error": "no_session"}), 401
    if data.get("action") != "dismiss":
        return jsonify({"error": "missing_data"}), 400
    return jsonify({"ok": True, "dismissed": account_prompts.dismiss(gid, str(data.get("moment", ""))[:24])})


@bp.route("/api/account/unlink", methods=["POST"])
def api_unlink():
    data = request.get_json(force=True, silent=True) or {}
    if not _csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    gid = _guest()
    if not gid:
        return jsonify({"error": "no_session"}), 401
    res = accounts.unlink(gid, str(data.get("method", "")))
    if res != "ok":
        return jsonify({"error": "unlink_last_method" if res == "last_method" else "unlink_not_linked"}), 400
    return jsonify({"ok": True, "methods": accounts.method_names(gid)})


@bp.route("/api/account/photo", methods=["POST"])
def api_photo():
    """{choice: "use" | "keep"} after a sign-in; {choice: "on" | "off"} later
    (Edit profile) for a photo already stored. Never automatic."""
    data = request.get_json(force=True, silent=True) or {}
    if not _csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    gid = _guest()
    if not gid:
        return jsonify({"error": "no_session"}), 401
    choice = str(data.get("choice", ""))
    A = _app()
    if choice in ("use", "keep"):
        p = pending_photo()
        session.pop("pending_photo", None)
        if choice == "keep" or not p:
            return jsonify({"ok": True, "avatar_url": A._player_avatar_url(A._resolve_guest_avatar_key(gid))})
        raw = accounts.fetch_photo(p["url"])
        webp = accounts.make_webp(raw) if raw else None
        if not webp:
            return jsonify({"error": "photo_failed"}), 502
        key = accounts.save_photo(gid, p["provider"], webp)
    elif choice in ("on", "off"):
        key = accounts.use_photo(gid, choice == "on")
        if key is None:
            return jsonify({"error": "no_photo"}), 404
    else:
        return jsonify({"error": "missing_data"}), 400
    session["avatar_key"] = key
    return jsonify({"ok": True, "avatar_key": key, "avatar_url": A._player_avatar_url(key)})


# ── Google / Facebook sign-in ────────────────────────────────────────────────

@bp.route("/auth/<provider>/start", methods=["POST"])
def auth_start(provider):
    """A form button (with the CSRF token) → the provider's consent page."""
    from services import rate_limit
    if provider not in ("google", "facebook", "apple") or not oauth.enabled(provider):
        return _back(request.form.get("next"), "unavailable")
    if not _app()._request_csrf_ok():
        return _back(request.form.get("next"), "failed")
    gid = _guest()
    if not gid:
        return _back(request.form.get("next"), "failed")
    if not rate_limit.hit("auth", gid):
        return _back(request.form.get("next"), "rate_limited")
    uri = oauth.redirect_uri(provider, request.host_url)
    if not uri:
        logger.error("[auth] no PUBLIC_BASE_URL: %s sign-in refused", provider)
        return _back(request.form.get("next"), "unavailable")
    intent = request.form.get("intent", "link")
    flow = oauth.new_flow(provider, intent if intent in INTENTS else "link",
                          str(request.form.get("moment", ""))[:24], safe_next(request.form.get("next")))
    session["oauth"] = flow
    return redirect(oauth.auth_url(provider, flow, uri))


@bp.route("/auth/<provider>/callback")
def auth_callback(provider):
    """Back from the provider: the state must match the one in this session."""
    flow = session.pop("oauth", None)
    try:
        oauth.check_state(flow, provider, request.args.get("state"))
    except oauth.OAuthError as e:
        logger.warning("[auth] %s callback refused: %s", provider, e)
        return _back(flow or {}, "failed")
    if request.args.get("error") or not request.args.get("code"):
        return _back(flow, "cancelled")
    uri = oauth.redirect_uri(provider, request.host_url)
    try:
        ident = oauth.finish(provider, request.args["code"], flow, uri)
    except oauth.OAuthError as e:
        logger.warning("[auth] %s sign-in failed: %s", provider, e)
        return _back(flow, "failed")
    except Exception:
        logger.exception("[auth] %s sign-in failed", provider)
        return _back(flow, "failed")
    return _back(flow, complete(ident, flow))


def complete(ident, flow: dict) -> str:
    """What a verified sign-in does here; returns the status shown to the player.

    - The provider account belongs to another saved account: sign in to it
      (switch, or keep / merge when this browser has progress), whatever the
      button said ("Save my progress" or "I already have an account").
    - It belongs to no one: it is linked to this browser's guest, which
      becomes (or stays) a saved account.
    """
    gid = _guest()
    if not gid:
        return "failed"
    target = accounts.find(ident.provider, ident.subject)
    if target and target != gid:
        status = sign_in(target, ident.provider)
        accounts.touch_login(ident.provider, ident.subject)
        return status
    was_saved = accounts.is_saved(gid)
    had_reward = accounts.has_founder(gid)
    res = accounts.link(gid, ident.provider, ident.subject, ident.email)
    if res == "linked" and not was_saved:
        rotate_token(gid)
    if res == "linked" and not had_reward and accounts.has_founder(gid):
        session["reward_new"] = True                    # the next page says "+100 XP and the Founder frame"
    if res == "linked":
        from services import account_prompts
        account_prompts.record("linked", flow.get("moment", ""))
    if res in ("linked", "already"):
        if ident.first_name:
            session["provider_first_name"] = str(ident.first_name)[:40]
        if res == "linked" or flow.get("intent") == "photo":
            session.pop("pending_photo", None)              # an older, unanswered offer goes
            offer_photo(gid, ident.provider, ident.picture)
        if res == "already" and flow.get("intent") == "photo":
            # Signed in again for the photo: the choice dialog opens, or "no photo".
            return "photo" if pending_photo() else "no_photo"
    return res


# ── Facebook data deletion callback ──────────────────────────────────────────
# Registered in Meta for Developers as the "Data deletion request URL". The
# signed_request is checked with the app secret. When the account has another
# method too (Google, a recovery code), only what came from Facebook goes: the
# Facebook id, the email stored with it and a Facebook photo. When Facebook
# was its only method, the whole account is erased as by "Delete my account"
# (services/moderation.delete_account).

@bp.route("/auth/facebook/data-deletion", methods=["POST"])
def facebook_data_deletion():
    import secrets
    from datetime import datetime, timezone
    try:
        data = oauth.parse_signed_request(request.form.get("signed_request", ""))
    except oauth.OAuthError as e:
        logger.warning("[auth] facebook data deletion refused: %s", e)
        return jsonify({"error": "invalid_request"}), 400
    gid = accounts.find("facebook", str(data["user_id"]))
    status = "not_found"
    if gid and len(accounts.method_names(gid)) > 1:
        accounts.unlink(gid, "facebook", by="facebook")
        status = "unlinked"
    elif gid:
        from services.moderation import delete_account
        delete_account(gid, reason="Facebook data deletion request", admin="facebook", ip=None)
        status = "done"
    code = secrets.token_hex(8)
    from models.db import get_connection
    conn = get_connection()
    try:
        conn.execute("INSERT INTO data_deletions (code, provider, status, created_at) VALUES (?, ?, ?, ?)",
                     (code, "facebook", status, datetime.now(timezone.utc).isoformat()))
        conn.commit()
    finally:
        conn.close()
    logger.info("[auth] facebook data deletion %s (%s)", code, status)
    base = oauth.base_url(request.host_url) or request.host_url.rstrip("/")
    return jsonify({"url": f"{base}/auth/facebook/deletion/{code}", "confirmation_code": code})


@bp.route("/auth/facebook/deletion/<code>")
def facebook_deletion_status(code):
    """The status page Facebook shows the person (confirmation code)."""
    from flask import abort, render_template
    import re
    if not re.fullmatch(r"[0-9a-f]{16}", code or ""):
        abort(404)
    from models.db import get_connection
    conn = get_connection()
    try:
        row = conn.execute("SELECT status, created_at FROM data_deletions WHERE code = ?", (code,)).fetchone()
    finally:
        conn.close()
    if not row:
        abort(404)
    return render_template("data_deletion.html", code=code, status=row["status"], at=row["created_at"])


# ── Signing in to a saved account on this browser ────────────────────────────

PENDING_SIGNIN_S = 600


def client_ip() -> str:
    """For the rate limits only (in memory; players' IPs are never stored).
    Behind Render's proxy the last X-Forwarded-For entry is the real one."""
    A = _app()
    if A.IS_PRODUCTION:
        parts = [p.strip() for p in (request.headers.get("X-Forwarded-For") or "").split(",") if p.strip()]
        if parts:
            return parts[-1][:64]
    return (request.remote_addr or "?")[:64]


def _has_progress(guest_id: str) -> bool:
    from services.stats import finished_games
    return finished_games(guest_id) > 0


def switch_to(target: str, method: str) -> None:
    """This browser becomes *target*: a new identity token, a fresh session
    (no value from before the sign-in survives), the old token revoked."""
    from flask import g
    from models import admin as A_
    from models import identity
    A = _app()
    old = _guest()
    identity.revoke(request.cookies.get(A.IDENTITY_COOKIE))
    session.clear()                         # the language is a cookie of its own: it stays
    g.identity_cookie = identity.issue(target)
    g.guest_id = target
    session["idv2"] = 1
    session["guest_id"] = target
    session.permanent = True
    A._hydrate_guest_profile_from_db(target)
    A_.audit("player", "account_signin", target_type="player", target_id=target,
             detail={"method": method, "from": old})
    logger.info("[account] browser signed in to %.8s with %s", target, method)


def rotate_token(gid: str) -> None:
    """A guest just became a saved account: a new identity token for this
    browser, the old one revoked (a guest token copied or planted earlier
    must not open the saved account). The session itself stays (CSRF)."""
    from flask import g
    from models import identity
    identity.revoke(request.cookies.get(_app().IDENTITY_COOKIE))
    g.identity_cookie = identity.issue(gid)


def sign_in(target: str, method: str) -> str:
    """A verified sign-in to the saved account *target*. A guest with no
    finished game simply switches; one with progress is asked first
    (keep the saved account, or merge): nothing is ever lost silently."""
    cur = _guest()
    if cur == target:
        return "already"
    if cur and _has_progress(cur) and not accounts.is_saved(cur):
        session["pending_signin"] = {"from": cur, "target": target, "method": method,
                                     "exp": time.time() + PENDING_SIGNIN_S}
        return "choose"
    switch_to(target, method)
    return "signed_in"


def pending_signin() -> dict | None:
    p = session.get("pending_signin")
    if not p or p.get("exp", 0) < time.time() or p.get("from") != _guest():
        if p:
            session.pop("pending_signin", None)
        return None
    return p


def merge_view() -> dict | None:
    """What the keep-or-merge dialog shows."""
    p = pending_signin()
    if not p:
        return None
    from models.guests import get_guest
    from services.stats import finished_games, summary
    t = get_guest(p["target"]) or {}
    st = summary(p["target"])
    return {"games_here": finished_games(p["from"]), "target_name": t.get("display_name") or "",
            "target_level": st.get("level", 1), "target_games": st.get("games", 0), "method": p["method"]}


@bp.route("/api/account/choose", methods=["POST"])
def api_choose():
    """{choice: keep | merge | cancel} for a pending sign-in."""
    data = request.get_json(force=True, silent=True) or {}
    if not _csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    p = pending_signin()
    if not p:
        return jsonify({"error": "signin_expired"}), 400
    choice = str(data.get("choice", ""))
    if choice == "cancel":
        session.pop("pending_signin", None)
        return jsonify({"ok": True, "redirect": "/settings#account"})
    if choice not in ("keep", "merge"):
        return jsonify({"error": "missing_data"}), 400
    if _app()._running_game(p["from"]):
        return jsonify({"error": "finish_game_first"}), 409
    if choice == "merge":
        accounts.merge(p["from"], p["target"])
    switch_to(p["target"], p["method"])
    return jsonify({"ok": True, "redirect": "/?account=" + ("merged" if choice == "merge" else "kept")})


# ── Recovery code ────────────────────────────────────────────────────────────

@bp.route("/api/account/recovery", methods=["POST"])
def api_recovery():
    """{action: "create"} the first code; {action: "renew", confirm: true} a
    new one (the old stops working); {action: "show", confirm: true} again."""
    from services import rate_limit
    data = request.get_json(force=True, silent=True) or {}
    if not _csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    gid = _guest()
    if not gid:
        return jsonify({"error": "no_session"}), 401
    action = str(data.get("action", ""))
    if action not in ("create", "renew", "show"):
        return jsonify({"error": "missing_data"}), 400
    if action != "create" and data.get("confirm") is not True:
        return jsonify({"error": "confirm_needed"}), 400
    if not rate_limit.hit("recovery_new", gid):
        return jsonify({"error": "rate_limited", "retry_after": rate_limit.retry_after("recovery_new", gid)}), 429
    has = recovery.has_code(gid)
    if action == "create" and has:
        return jsonify({"error": "recovery_exists"}), 409
    if action == "show":
        code = recovery.reveal(gid)
        if not code:
            return jsonify({"error": "no_recovery_code"}), 404
        return jsonify({"ok": True, "code": code})
    was_saved = accounts.is_saved(gid)
    had_reward = accounts.has_founder(gid)
    code = recovery.create(gid)
    if not was_saved:
        rotate_token(gid)
    reward = not had_reward and accounts.has_founder(gid)
    if not has:                                          # a new save method: counted where it started
        moment = str(data.get("moment", ""))
        account_prompts.record("linked", moment)
    return jsonify({"ok": True, "code": code, "renewed": has, "reward": reward})


@bp.route("/api/account/recovery/use", methods=["POST"])
def api_recovery_use():
    """"I already have an account" → the code → this browser gets that account.
    Strict limits: per IP and for everyone together; every try is audited."""
    from models import admin as A_
    from services import rate_limit
    data = request.get_json(force=True, silent=True) or {}
    if not _csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    ip = client_ip()
    if not rate_limit.hit("recovery_ip", ip) or not rate_limit.hit("recovery_all", "all"):
        A_.audit("player", "recovery_limited", target_type="player", target_id=_guest())
        return jsonify({"error": "rate_limited", "retry_after": rate_limit.retry_after("recovery_ip", ip)}), 429
    target = recovery.find(str(data.get("code", ""))[:40])
    if not target:
        A_.audit("player", "recovery_failed", target_type="player", target_id=_guest())
        return jsonify({"error": "recovery_wrong"}), 400
    status = sign_in(target, "recovery")
    if status == "choose":
        return jsonify({"ok": True, "status": status, "redirect": "/settings?account=choose#account"})
    return jsonify({"ok": True, "status": status, "redirect": "/?account=signed_in"})
