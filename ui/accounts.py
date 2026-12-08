"""Saved accounts: the player's side (services/accounts.py, docs/ACCOUNTS.md).

Profile → Account: status, linked methods (unlink while another remains),
the provider photo choice. Every POST needs the session's CSRF token.
"""
from __future__ import annotations

import logging
import time

from flask import Blueprint, jsonify, request, session

from services import accounts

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
