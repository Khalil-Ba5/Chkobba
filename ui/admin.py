"""The admin area (/admin): sign-in, dashboard, players, games, reports,
announcements, maintenance, settings and the audit log.

Every route is checked here, on the server:
- the area exists only when the owner account is configured
  (services/admin_auth.py); otherwise every /admin URL is a 404;
- every page and API needs a live admin session (its own cookie,
  chk_admin, never the players' cookies); pages without one go to the
  sign-in page, APIs answer 401;
- every POST needs the session's CSRF token (form field _csrf or header
  X-CSRF-Token);
- every action checks the session role's permission (require(...));
- every change is written to the audit log with the admin, the target, the
  reason, the old and new values and the admin's IP.
There are no admin websocket events: the admin area talks HTTP only, and
the server pushes what players must see (announcements, maintenance, a ended
game, a ban) to their own sockets.
"""
from __future__ import annotations

import hmac
import logging
import secrets
import time
from functools import wraps

from flask import (Blueprint, abort, g, jsonify, redirect, render_template, request, url_for)

from models import admin as A
from services import admin_auth as auth

logger = logging.getLogger(__name__)

bp = Blueprint("admin", __name__, url_prefix="/admin")

COOKIE = "chk_admin"
PENDING_COOKIE = "chk_admin_pending"
PRE_CSRF_COOKIE = "chk_admin_pre"
STARTED_AT = time.time()

# Sign-in pages: reachable without a session.
_PUBLIC = {"admin.login", "admin.login_code"}

INVALID_LOGIN = "Invalid login"

# Toasts after a redirect: ?msg=<key> (a fixed list, never free text).
MESSAGES = {
    "saved": "Saved.", "banned": "Player banned.", "unbanned": "Ban lifted.", "muted": "Player muted.",
    "unmuted": "Mute lifted.", "renamed": "Name reset.", "deleted": "Account deleted.",
    "test_on": "Marked as a test account.", "test_off": "No longer a test account.",
    "ended": "Game ended.", "resolved": "Report resolved.", "dismissed": "Report dismissed.",
    "announced": "Announcement saved.", "ann_off": "Announcement ended.",
    "maint_on": "Maintenance scheduled.", "maint_off": "Maintenance off.",
    "word_added": "Word added.", "word_removed": "Word removed.",
    "sentry_off": "Sentry is off (SENTRY_DSN is not set): nothing was sent.",
    "need_reason": "A reason is required.", "bad_input": "Check the form and try again.",
    "not_found": "Not found.", "gone": "That game has already ended.",
    "lb_excluded": "Player excluded from this week's leaderboard.",
}


def _secure() -> bool:
    from ui.app import IS_PRODUCTION
    return IS_PRODUCTION


def client_ip() -> str:
    """The admin's IP. In production the app sits behind Render's proxy: the
    last X-Forwarded-For entry is the one that proxy added (earlier entries
    can be written by anyone)."""
    if _secure():
        parts = [p.strip() for p in (request.headers.get("X-Forwarded-For") or "").split(",") if p.strip()]
        if parts:
            return parts[-1][:64]
    return (request.remote_addr or "?")[:64]


def _wants_json() -> bool:
    return request.path.startswith("/admin/api/")


def _set_cookie(resp, name: str, value: str, max_age: int | None = None):
    resp.set_cookie(name, value, max_age=max_age, path="/admin", httponly=True,
                    secure=_secure(), samesite="Strict")


def _drop_cookie(resp, name: str):
    resp.delete_cookie(name, path="/admin", httponly=True, secure=_secure(), samesite="Strict")


# ── Every request ────────────────────────────────────────────────────────────

@bp.before_request
def _gate():
    if not auth.enabled():
        abort(404)
    g.admin = auth.session(request.cookies.get(COOKIE))
    if request.endpoint in _PUBLIC:
        return None
    if not g.admin:
        if _wants_json():
            return jsonify({"error": "not_signed_in"}), 401
        return redirect(url_for("admin.login"))
    if request.method != "GET" and not _csrf_ok(g.admin["csrf"]):
        logger.warning("[admin] CSRF refused  path=%s", request.path)
        return (jsonify({"error": "csrf"}), 403) if _wants_json() else ("CSRF check failed", 403)
    return None


def _csrf_ok(expected: str) -> bool:
    sent = request.headers.get("X-CSRF-Token") or request.form.get("_csrf") or ""
    if not sent and request.is_json:
        sent = str((request.get_json(silent=True) or {}).get("_csrf", ""))
    return bool(expected) and bool(sent) and hmac.compare_digest(expected, sent)


@bp.after_request
def _headers(resp):
    resp.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    return resp


def require(perm: str):
    """The signed-in admin's role must allow *perm* (checked on every call)."""
    def deco(f):
        @wraps(f)
        def inner(*a, **k):
            if not auth.can(g.admin["role"], perm):
                A.audit(g.admin["username"], "denied", detail={"perm": perm, "path": request.path},
                        ip=client_ip())
                return (jsonify({"error": "forbidden"}), 403) if _wants_json() else ("Forbidden", 403)
            return f(*a, **k)
        return inner
    return deco


def audit(action: str, **kw) -> None:
    A.audit(g.admin["username"], action, ip=client_ip(), **kw)


def render(template: str, **ctx):
    return render_template(template, admin=g.get("admin"), csrf=(g.admin or {}).get("csrf", "") if g.get("admin") else "",
                           nav=NAV, msg=MESSAGES.get(request.args.get("msg", "")),
                           msg_bad=request.args.get("msg") in ("need_reason", "bad_input", "not_found", "gone"),
                           **ctx)


# Navigation: (endpoint, label, permission). Filled as the sections exist.
NAV: list[tuple[str, str, str]] = [("admin.dashboard", "Dashboard", "dashboard.view")]


def nav(endpoint: str, label: str, perm: str) -> None:
    NAV.append((endpoint, label, perm))


REASON_MIN, REASON_MAX = 3, 300


def reason_from(form) -> str | None:
    """The short reason every moderation action needs (3-300 characters), or None."""
    r = " ".join((form.get("reason") or "").split())
    return r[:REASON_MAX] if len(r) >= REASON_MIN else None


def page_arg() -> int:
    try:
        return max(1, min(10_000, int(request.args.get("page", "1"))))
    except ValueError:
        return 1


def pager(page: int, total: int, per_page: int) -> dict:
    pages = max(1, -(-total // per_page))
    args = {k: v for k, v in request.args.items() if k not in ("page", "msg")}
    return {"page": page, "pages": pages, "total": total,
            "prev": url_for(request.endpoint, **(request.view_args or {}), **args, page=page - 1) if page > 1 else None,
            "next": url_for(request.endpoint, **(request.view_args or {}), **args, page=page + 1) if page < pages else None}


@bp.app_template_global("admin_url")
def _admin_url(endpoint: str, **kw) -> str | None:
    """url_for, or None while that section does not exist."""
    from flask import current_app
    return url_for(endpoint, **kw) if endpoint in current_app.view_functions else None


@bp.app_template_global("admin_can")
def _admin_can(perm: str) -> bool:
    adm = g.get("admin")
    return bool(adm) and auth.can(adm["role"], perm)


# ── Sign-in ──────────────────────────────────────────────────────────────────

def _login_page(error: str | None = None, step: str = "password", status: int = 200):
    pre = request.cookies.get(PRE_CSRF_COOKIE) or secrets.token_urlsafe(32)
    resp = render_template("admin/login.html", step=step, error=error, pre_csrf=pre, admin=None)
    resp = (resp, status)
    from flask import make_response
    r = make_response(*resp)
    _set_cookie(r, PRE_CSRF_COOKIE, pre, max_age=1800)
    return r


def _pre_csrf_ok() -> bool:
    c = request.cookies.get(PRE_CSRF_COOKIE) or ""
    f = request.form.get("_pre") or ""
    return bool(c) and bool(f) and hmac.compare_digest(c, f)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.admin:
        return redirect(url_for("admin.dashboard"))
    if request.method == "GET":
        return _login_page()
    cfg = auth.config()
    ip = client_ip()
    username = (request.form.get("username") or "").strip()[:64]
    if not _pre_csrf_ok():
        A.audit(username or "?", "login_failed", ip=ip, detail={"why": "csrf"})
        return _login_page(INVALID_LOGIN, status=400)
    if auth.locked(ip, username):
        A.audit(username or "?", "login_locked", ip=ip)
        return _login_page(INVALID_LOGIN, status=429)
    pw_ok = auth.check_password(cfg, username, request.form.get("password") or "")
    A.audit(username or "?", "login_password_step", ip=ip, detail={"password_ok": pw_ok})
    # Right or wrong, the next page asks for the code: the result comes at the end.
    raw = auth.start_pending(username, pw_ok)
    resp = redirect(url_for("admin.login_code"))
    _set_cookie(resp, PENDING_COOKIE, raw, max_age=int(auth.PENDING_MAX_AGE.total_seconds()))
    return resp


@bp.route("/login/code", methods=["GET", "POST"])
def login_code():
    if g.admin:
        return redirect(url_for("admin.dashboard"))
    raw = request.cookies.get(PENDING_COOKIE)
    row = auth.pending(raw)
    if not row:
        return redirect(url_for("admin.login"))
    if request.method == "GET":
        return _login_page(step="code")
    cfg = auth.config()
    ip = client_ip()
    if not _pre_csrf_ok():
        auth.end(raw)
        A.audit(row["username"] or "?", "login_failed", ip=ip, detail={"why": "csrf"})
        return _login_page(INVALID_LOGIN, status=400)
    if auth.locked(ip, row["username"]):
        auth.end(raw)
        A.audit(row["username"] or "?", "login_locked", ip=ip)
        return _login_page(INVALID_LOGIN, status=429)
    code = (request.form.get("code") or "").strip()
    ok = bool(row["password_ok"]) and auth.check_totp(cfg, code)
    if not ok:
        auth.end(raw)
        A.audit(row["username"] or "?", "login_failed", ip=ip,
                detail={"why": "password" if not row["password_ok"] else "code"})
        resp = _login_page(INVALID_LOGIN, status=401)
        _drop_cookie(resp, PENDING_COOKIE)
        return resp
    session_raw = auth.activate(raw)
    A.audit(row["username"], "login_success", ip=ip)
    resp = redirect(url_for("admin.dashboard"))
    _drop_cookie(resp, PENDING_COOKIE)
    _set_cookie(resp, COOKIE, session_raw, max_age=int(auth.MAX_AGE.total_seconds()))
    return resp


@bp.route("/logout", methods=["POST"])
def logout():
    audit("logout")
    auth.end(request.cookies.get(COOKIE))
    resp = redirect(url_for("admin.login"))
    _drop_cookie(resp, COOKIE)
    return resp


# ── Audit log (read only: there is no route that changes it) ────────────────

@bp.route("/audit")
@require("audit.view")
def audit_log():
    page = page_arg()
    f = {k: (request.args.get(k) or "").strip()[:64] or None for k in ("action", "target_type", "target_id")}
    rows, total = A.audit_list(page=page, **f)
    return render("admin/audit.html", rows=rows, f=f, pg=pager(page, total, A.AUDIT_PAGE))


nav("admin.audit_log", "Audit log", "audit.view")


# ── Players ──────────────────────────────────────────────────────────────────

DURATIONS = {"1d": 1, "3d": 3, "7d": 7, "30d": 30}


def _end_from(form) -> str | None:
    """The end of a ban or mute from the form: a preset, a date, or permanent (None).
    Raises ValueError."""
    from datetime import datetime, timedelta, timezone
    from services.moderation import parse_end
    d = form.get("duration") or ""
    if d == "permanent":
        return None
    if d in DURATIONS:
        return A.now_iso(datetime.now(timezone.utc) + timedelta(days=DURATIONS[d]))
    return parse_end(form.get("until"), False)


def _back(guest_id: str, msg: str):
    return redirect(url_for("admin.player", guest_id=guest_id, msg=msg))


def _tell_player(guest_id: str, event: str, payload: dict) -> None:
    from ui.sockets import emit_to_guest
    try:
        emit_to_guest(guest_id, event, payload)
    except Exception:
        logger.exception("[admin] could not notify %s", guest_id[:8])


@bp.route("/players")
@require("players.view")
def players():
    from services import admin_players as P
    page = page_arg()
    q = (request.args.get("q") or "").strip()[:64]
    filt = request.args.get("filter") if request.args.get("filter") in P.FILTERS else ""
    rows, total = P.search(q, filt, page)
    return render("admin/players.html", rows=rows, q=q, filt=filt, filters=P.FILTERS,
                  pg=pager(page, total, P.PER_PAGE))


nav("admin.players", "Players", "players.view")


@bp.route("/players/<guest_id>")
@require("players.view")
def player(guest_id: str):
    from services import admin_players as P
    from services.moderation import CATEGORIES
    prof = P.profile(guest_id[:64])
    if not prof:
        return redirect(url_for("admin.players", msg="not_found"))
    return render("admin/player.html", p=prof, categories=CATEGORIES, durations=DURATIONS)


def _player_action(guest_id: str, perm: str):
    """Common checks: permission, the player exists, a reason. Returns (reason, error response)."""
    from models.guests import get_guest
    if not auth.can(g.admin["role"], perm):
        audit("denied", detail={"perm": perm, "path": request.path})
        return None, ("Forbidden", 403)
    if not get_guest(guest_id):
        return None, redirect(url_for("admin.players", msg="not_found"))
    reason = reason_from(request.form)
    if not reason:
        return None, _back(guest_id, "need_reason")
    return reason, None


@bp.route("/players/<guest_id>/sanction", methods=["POST"])
def player_sanction(guest_id: str):
    from services import moderation
    kind = request.form.get("kind")
    perm = {"ban": "players.ban", "mute": "players.mute"}.get(kind)
    if not perm:
        return _back(guest_id, "bad_input")
    reason, err = _player_action(guest_id, perm)
    if err:
        return err
    category = request.form.get("category")
    try:
        ends = _end_from(request.form)
        s = moderation.sanction(guest_id, kind, category=category, reason=reason, ends_at=ends,
                                admin=g.admin["username"], ip=client_ip())
    except ValueError:
        return _back(guest_id, "bad_input")
    _tell_player(guest_id, "sanction", moderation.public(s))
    return _back(guest_id, "banned" if kind == "ban" else "muted")


@bp.route("/players/<guest_id>/lift", methods=["POST"])
def player_lift(guest_id: str):
    from services import moderation
    kind = request.form.get("kind")
    perm = {"ban": "players.ban", "mute": "players.mute"}.get(kind)
    if not perm:
        return _back(guest_id, "bad_input")
    reason, err = _player_action(guest_id, perm)
    if err:
        return err
    moderation.lift(guest_id, kind, reason=reason, admin=g.admin["username"], ip=client_ip())
    return _back(guest_id, "unbanned" if kind == "ban" else "unmuted")


@bp.route("/players/<guest_id>/reset-name", methods=["POST"])
def player_reset_name(guest_id: str):
    from services import moderation
    from services.avatars import DEFAULT_PLAYER_AVATAR_KEY
    reason, err = _player_action(guest_id, "players.rename")
    if err:
        return err
    new = moderation.reset_name(guest_id, reason=reason, admin=g.admin["username"], ip=client_ip())
    if new:
        from ui.app import _sync_guest_profile_to_rooms
        try:
            _sync_guest_profile_to_rooms(guest_id, new, DEFAULT_PLAYER_AVATAR_KEY)
        except Exception:
            logger.exception("[admin] rooms not updated after a name reset")
    return _back(guest_id, "renamed")


@bp.route("/players/<guest_id>/test", methods=["POST"])
def player_test(guest_id: str):
    from services import moderation
    reason, err = _player_action(guest_id, "players.test")
    if err:
        return err
    on = request.form.get("on") == "1"
    moderation.set_test(guest_id, on, reason=reason, admin=g.admin["username"], ip=client_ip())
    return _back(guest_id, "test_on" if on else "test_off")


@bp.route("/players/<guest_id>/delete", methods=["POST"])
def player_delete(guest_id: str):
    from services import moderation
    reason, err = _player_action(guest_id, "players.delete")
    if err:
        return err
    if request.form.get("confirm_word") != "DELETE":         # the second confirmation, checked here too
        return _back(guest_id, "bad_input")
    if moderation.delete_account(guest_id, reason=reason, admin=g.admin["username"], ip=client_ip()):
        _tell_player(guest_id, "account_deleted", {})
    return _back(guest_id, "deleted")


# ── Dashboard ────────────────────────────────────────────────────────────────

@bp.route("/")
@require("dashboard.view")
def dashboard():
    from services import admin_stats
    from services.admin_games import MODE_LABELS
    from services import account_prompts, legal, pwa_metrics
    return render("admin/dashboard.html", s=admin_stats.dashboard(STARTED_AT), pm=admin_stats.metrics(),
                  mode_labels=MODE_LABELS, saves=account_prompts.table(), legal_missing=legal.dashboard_warning(),
                  pwa=pwa_metrics.table())


# ── Games ────────────────────────────────────────────────────────────────────

@bp.route("/games")
@require("games.view")
def games():
    from services import admin_games as G, stale_games
    page = page_arg()
    q = (request.args.get("q") or "").strip()[:64]
    done, total = G.finished(q, page)
    return render("admin/games.html", live=G.live_games(), done=done, q=q, stale=stale_games.counts,
                  stale_list=G.stale_ended(), pg=pager(page, total, G.FINISHED_PER_PAGE))


nav("admin.games", "Games", "games.view")


@bp.route("/games/<room_id>")
@require("games.view")
def game(room_id: str):
    from services import admin_games as G
    d = G.detail(room_id[:64])
    if not d:
        ends, _n = A.audit_list(page=1, action="end_game", target_type="game", target_id=room_id[:64], per_page=5)
        if ends:
            return render("admin/game_gone.html", room_id=room_id, ends=ends)
        return redirect(url_for("admin.games", msg="gone"))
    if not auth.can(g.admin["role"], "games.debug"):
        d["state"] = None                                   # hands and deck: owner only
    return render("admin/game.html", d=d)


@bp.route("/api/games/<room_id>/state")
@require("games.debug")
def game_state(room_id: str):
    """The whole stored room, for debugging. Admin sessions only (the gate
    above answers 401 to everyone else); never sent on a socket."""
    import json
    from services import admin_games as G
    d = G.detail(room_id[:64])
    if not d:
        return jsonify({"error": "not_found"}), 404
    return jsonify({"room_id": d["room_id"], "state": json.loads(d["state"])})


@bp.route("/games/<room_id>/end", methods=["POST"])
@require("games.end")
def game_end(room_id: str):
    from services import admin_games as G
    reason = reason_from(request.form)
    if not reason:
        return redirect(url_for("admin.game", room_id=room_id, msg="need_reason"))
    outcome = request.form.get("outcome", "")
    loser = request.form.get("loser") or None if outcome == "forfeit" else None
    res = G.end_game(room_id[:64], outcome, loser, admin=g.admin["username"], reason=reason, ip=client_ip())
    if res == "bad":
        return redirect(url_for("admin.game", room_id=room_id, msg="bad_input"))
    if res == "gone":
        return redirect(url_for("admin.games", msg="gone"))
    return redirect(url_for("admin.games", msg="ended"))


@bp.route("/matches/<path:match_key>")
@require("games.view")
def match(match_key: str):
    from services import admin_games as G
    m = G.match(match_key[:128])
    if not m:
        return redirect(url_for("admin.games", msg="not_found"))
    return render("admin/match.html", m=m)


# ── Reports ──────────────────────────────────────────────────────────────────

@bp.route("/reports")
@require("reports.view")
def reports():
    from services import reports as R
    page = page_arg()
    status = "closed" if request.args.get("status") == "closed" else "open"
    rows, total = R.queue(status, page)
    return render("admin/reports.html", rows=rows, status=status, pg=pager(page, total, R.PER_PAGE))


nav("admin.reports", "Reports", "reports.view")


# ── Feedback ─────────────────────────────────────────────────────────────────

@bp.route("/feedback")
@require("feedback.view")
def feedback_list():
    from services import feedback as F
    page = page_arg()
    status = "done" if request.args.get("status") == "done" else "new"
    rows, total = F.queue(status, page)
    return render("admin/feedback.html", rows=rows, status=status, pg=pager(page, total, F.PER_PAGE))


nav("admin.feedback_list", "Feedback", "feedback.view")


@bp.route("/feedback/<int:fid>")
@require("feedback.view")
def feedback_entry(fid: int):
    from services import feedback as F
    f = F.get(fid)
    if not f:
        return redirect(url_for("admin.feedback_list", msg="not_found"))
    return render("admin/feedback_entry.html", f=f)


@bp.route("/feedback/<int:fid>/status", methods=["POST"])
@require("feedback.manage")
def feedback_status(fid: int):
    from services import feedback as F
    status = request.form.get("status", "")
    if not F.set_status(fid, status, g.admin["username"]):
        return redirect(url_for("admin.feedback_entry", fid=fid, msg="bad_input"))
    audit("feedback_" + status, target_type="feedback", target_id=str(fid))
    return redirect(url_for("admin.feedback_list", status="new" if status == "done" else "done"))


@bp.route("/reports/<int:report_id>")
@require("reports.view")
def report(report_id: int):
    from services import reports as R
    from services.moderation import CATEGORIES, active
    r = R.get(report_id)
    if not r:
        return redirect(url_for("admin.reports", msg="not_found"))
    return render("admin/report.html", r=r, active=active(r["reported_id"]), categories=CATEGORIES,
                  durations=DURATIONS)


# action -> the permission it needs on top of reports.resolve
_REPORT_ACTIONS = {"dismiss": None, "none": None, "reset_name": "players.rename",
                   "mute": "players.mute", "ban": "players.ban"}


@bp.route("/reports/<int:report_id>/resolve", methods=["POST"])
@require("reports.resolve")
def report_resolve(report_id: int):
    """Close a report with a note, after one quick action on the reported player.
    The note is the reason written to the audit log for both."""
    from services import moderation
    from services import reports as R
    back = redirect(url_for("admin.report", report_id=report_id, msg="bad_input"))
    action = request.form.get("action", "")
    if action not in _REPORT_ACTIONS:
        return back
    perm = _REPORT_ACTIONS[action]
    if perm and not auth.can(g.admin["role"], perm):
        audit("denied", detail={"perm": perm, "path": request.path})
        return "Forbidden", 403
    note = reason_from(request.form)
    if not note:
        return redirect(url_for("admin.report", report_id=report_id, msg="need_reason"))
    r = R.get(report_id)
    if not r:
        return redirect(url_for("admin.reports", msg="not_found"))
    if r["status"] != "open":
        return redirect(url_for("admin.report", report_id=report_id, msg="gone"))
    gid, who, ip = r["reported_id"], g.admin["username"], client_ip()
    if action in ("mute", "ban"):
        category = request.form.get("category") or r["reason"]
        try:
            s = moderation.sanction(gid, action, category=category, reason=note, ends_at=_end_from(request.form),
                                    admin=who, ip=ip)
        except ValueError:
            return back
        _tell_player(gid, "sanction", moderation.public(s))
    elif action == "reset_name":
        new = moderation.reset_name(gid, reason=note, admin=who, ip=ip)
        if new:
            from services.avatars import DEFAULT_PLAYER_AVATAR_KEY
            from ui.app import _sync_guest_profile_to_rooms
            try:
                _sync_guest_profile_to_rooms(gid, new, DEFAULT_PLAYER_AVATAR_KEY)
            except Exception:
                logger.exception("[admin] rooms not updated after a name reset")
    R.close(report_id, action=action, note=note, admin=who, ip=ip)
    return redirect(url_for("admin.reports", msg="dismissed" if action == "dismiss" else "resolved"))


# ── Weekly leaderboard ───────────────────────────────────────────────────────

@bp.route("/leaderboard")
@require("leaderboard.view")
def leaderboard():
    """This week's ranking, the suspicious pairs and the players excluded this week."""
    from services import leaderboard as LB
    from services import weeks
    from ui.app import _lb_people
    board = LB.standings()
    ranked = board["ranked"][:200]
    # Players with ranked games who are not in the ranking, and why (too few games / not eligible).
    others = [{"guest_id": gid, **v, "why": "not eligible" if gid not in board["eligible"] else "fewer than 5 games"}
              for gid, v in sorted(board["all"].items(), key=lambda t: -t[1]["points"])
              if gid not in {r["guest_id"] for r in board["ranked"]}][:100]
    pairs = LB.suspicious_pairs()
    people = _lb_people([r["guest_id"] for r in ranked] + [o["guest_id"] for o in others])
    return render("admin/leaderboard.html", week=board["week"], ranked=ranked, others=others, pairs=pairs,
                  excluded=LB.excluded(), people=people, reset_s=weeks.seconds_to_reset(),
                  min_games=LB.MIN_GAMES, cap=LB.CAP, pair_games=LB.PAIR_GAMES, pair_share=int(LB.PAIR_SHARE * 100))


nav("admin.leaderboard", "Leaderboard", "leaderboard.view")


@bp.route("/leaderboard/exclude", methods=["POST"])
@require("leaderboard.exclude")
def leaderboard_exclude():
    """Take a player out of the current week's ranking (and its awards)."""
    from models.guests import get_guest
    from services import leaderboard as LB
    from services import weeks
    gid = (request.form.get("guest_id") or "").strip()[:64]
    if not gid or not get_guest(gid):
        return redirect(url_for("admin.leaderboard", msg="not_found"))
    reason = reason_from(request.form)
    if not reason:
        return redirect(url_for("admin.leaderboard", msg="need_reason"))
    week = weeks.week_key()
    if LB.exclude(gid, admin=g.admin["username"], reason=reason, week=week):
        audit("leaderboard.exclude", target_type="player", target_id=gid, reason=reason, detail={"week": week})
    return redirect(url_for("admin.leaderboard", msg="lb_excluded"))


# ── Connection health ────────────────────────────────────────────────────────

CONN_KIND_LABELS = {"random": "1v1 Find a game", "public": "1v1 open table", "friends": "1v1 friends table",
                    "computer": "vs computer", "2v2_online": "2v2 online", "2v2_friends": "2v2 friends table"}
CONN_REASON_LABELS = {"client_closed": "Page closed", "ping_timeout": "Ping timeout", "transport_error": "Transport error",
                      "server_shutdown": "Server shutdown", "server": "Closed by the server"}
CONN_REJECT_LABELS = {"stale_turn": "Late (the turn had changed)", "not_possible": "Card not playable",
                      "not_your_turn": "Not their turn", "not_in_room": "Not in the room",
                      "session_moved": "Game moved to another tab", "rate_limited": "Too fast", "other": "Other"}


@bp.route("/connection")
@require("connection.view")
def connection():
    """Connection health over the last 24 hours or 7 days (services/conn_health.py)."""
    from services import conn_health
    hours = 168 if request.args.get("h") == "168" else 24
    return render("admin/connection.html", p=conn_health.panel(hours), kind_labels=CONN_KIND_LABELS,
                  reason_labels=CONN_REASON_LABELS, reject_labels=CONN_REJECT_LABELS)


nav("admin.connection", "Connection health", "connection.view")


@bp.route("/performance")
@require("connection.view")
def performance():
    """Reports sent from the hidden performance overlay (services/perf_reports.py)."""
    from services import perf_reports
    return render("admin/performance.html", reports=perf_reports.recent())


nav("admin.performance", "Performance", "connection.view")


@bp.route("/missions")
@require("leaderboard.view")
def missions():
    """Daily missions: how many were given, reached and claimed each day (services/missions.py)."""
    from services import missions as M
    return render("admin/missions.html", rows=M.per_day(14), chest_need=M.CHEST_NEED)


nav("admin.missions", "Missions", "leaderboard.view")


# ── Announcements and maintenance ───────────────────────────────────────────

def _utc_field(value: str | None) -> str | None:
    """A form's YYYY-MM-DDTHH:MM (UTC) as ISO, None when empty. Raises ValueError."""
    from datetime import datetime, timezone
    v = (value or "").strip()
    if not v:
        return None
    return A.now_iso(datetime.fromisoformat(v[:16]).replace(tzinfo=timezone.utc))


@bp.route("/announcements", methods=["GET", "POST"])
@require("announcements.manage")
def announcements():
    from services import notices
    if request.method == "POST":
        try:
            notices.create({k: request.form.get("text_" + k) for k in notices.LANGS}, request.form.get("kind", ""),
                           _utc_field(request.form.get("starts_at")), _utc_field(request.form.get("ends_at")),
                           admin=g.admin["username"], ip=client_ip())
        except ValueError:
            return redirect(url_for("admin.announcements", msg="bad_input"))
        return redirect(url_for("admin.announcements", msg="announced"))
    page = page_arg()
    rows, total = notices.all_announcements(page)
    return render("admin/announcements.html", rows=rows, pg=pager(page, total, 20), text_max=notices.TEXT_MAX)


nav("admin.announcements", "Announcements", "announcements.manage")


@bp.route("/announcements/<int:aid>/end", methods=["POST"])
@require("announcements.manage")
def announcement_end(aid: int):
    from services import notices
    ok = notices.end(aid, admin=g.admin["username"], ip=client_ip())
    return redirect(url_for("admin.announcements", msg="ann_off" if ok else "gone"))


@bp.route("/maintenance", methods=["GET", "POST"])
@require("maintenance.manage")
def maintenance():
    from services import notices
    if request.method == "POST":
        reason = reason_from(request.form)
        if not reason:
            return redirect(url_for("admin.maintenance", msg="need_reason"))
        on = request.form.get("on") == "1"
        try:
            minutes = int(request.form.get("minutes") or 0)
        except ValueError:
            return redirect(url_for("admin.maintenance", msg="bad_input"))
        notices.set_maintenance(on, minutes, admin=g.admin["username"], reason=reason, ip=client_ip())
        return redirect(url_for("admin.maintenance", msg="maint_on" if on else "maint_off"))
    from services.admin_games import live_games
    return render("admin/maintenance.html", m=notices.maintenance(), live=len(live_games()),
                  max_minutes=notices.MAX_WARN_MINUTES)


nav("admin.maintenance", "Maintenance", "maintenance.manage")


# ── Settings ─────────────────────────────────────────────────────────────────

@bp.route("/settings", methods=["GET", "POST"])
@require("settings.manage")
def settings():
    from services import settings as S
    from services.names import _BLOCKED
    if request.method == "POST":
        what = request.form.get("what")
        who, ip = g.admin["username"], client_ip()
        if what == "add_word":
            ok = S.add_word(request.form.get("word", ""), admin=who, ip=ip)
            return redirect(url_for("admin.settings", msg="word_added" if ok else "bad_input"))
        if what == "remove_word":
            ok = S.remove_word(request.form.get("word", ""), admin=who, ip=ip)
            return redirect(url_for("admin.settings", msg="word_removed" if ok else "bad_input"))
        if what == "min_online":
            try:
                S.set_min_online_to_show(int(request.form.get("value", "")), admin=who, ip=ip)
            except ValueError:
                return redirect(url_for("admin.settings", msg="bad_input"))
            return redirect(url_for("admin.settings", msg="saved"))
        return redirect(url_for("admin.settings", msg="bad_input"))
    from services import errors
    from services.names import RESERVED_BOT_NAMES
    return render("admin/settings.html", words=S.blocklist(), builtin=sorted(_BLOCKED),
                  reserved=RESERVED_BOT_NAMES,
                  min_online=S.min_online_to_show(), max_min=S.MAX_MIN_ONLINE,
                  sentry_on=errors.enabled(), sentry_env=errors.environment(),
                  can_test_errors=auth.can(g.admin["role"], "errors.test"))


@bp.route("/errors/test", methods=["POST"])
@require("errors.test")
def sentry_test():
    """Owner only: one server exception to Sentry now, then the page that
    throws one browser error (ui/app.py sentry_test_page)."""
    from services import errors
    if not errors.enabled():
        audit("sentry_test", target_type="setting", target_id="sentry", detail={"sent": False})
        return redirect(url_for("admin.settings", msg="sentry_off"))
    sent = False
    test_id = errors.new_test(False)
    try:
        sent = errors.send_server_test(test_id)
    except Exception:
        logger.warning("[admin] Sentry test: the server exception could not be sent", exc_info=False)
    errors._tickets[test_id] = (errors._tickets[test_id][0], sent)
    audit("sentry_test", target_type="setting", target_id="sentry", detail={"id": test_id, "server_sent": sent})
    return redirect(url_for("sentry_test_page", test_id=test_id))


nav("admin.settings", "Settings", "settings.manage")
