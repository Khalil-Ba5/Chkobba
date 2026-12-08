"""Saved accounts: the player's side (services/accounts.py, docs/ACCOUNTS.md).

Profile → Account: status, linked methods (unlink while another remains),
the provider photo choice. Every POST needs the session's CSRF token.
"""
from __future__ import annotations

import logging
import time

from flask import Blueprint, jsonify, redirect, request, session

from services import accounts, oauth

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
NEXT_PATHS = ("/", "/profile", "/friends", "/lobby")
INTENTS = ("link", "signin", "photo")


def safe_next(path: str | None) -> str:
    return path if path in NEXT_PATHS else "/"


def _back(flow_or_next, status: str):
    nxt = safe_next(flow_or_next.get("next") if isinstance(flow_or_next, dict) else flow_or_next)
    anchor = "#account" if nxt == "/profile" else ""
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
                "providers": providers_on(),
            }
        return g.account_info
    return {"account_info": account_info}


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
    """What a verified sign-in does here; returns the status shown to the player."""
    gid = _guest()
    if not gid:
        return "failed"
    res = accounts.link(gid, ident.provider, ident.subject, ident.email)
    if res == "linked":
        from services import account_prompts
        account_prompts.record("linked", flow.get("moment", ""))
    if res in ("linked", "already"):
        if ident.first_name:
            session["provider_first_name"] = str(ident.first_name)[:40]
        offer_photo(gid, ident.provider, ident.picture)
    return res


# ── Facebook data deletion callback ──────────────────────────────────────────
# Registered in Meta for Developers as the "Data deletion request URL". The
# signed_request is checked with the app secret; the linked player's personal
# data is erased as by "Delete my account" (services/moderation.delete_account).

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
    if gid:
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
