"""The installable app (PWA): manifest, icons and iPhone tags (part 1), the
service worker and offline page (part 2), updates (part 3), the install
prompt and its metrics (part 4), the transfer code between Safari and the
home-screen app (part 5). docs: REPORT.md "PWA".
"""
from __future__ import annotations

import json
import logging

from flask import Blueprint, Response, request

from services import brand

logger = logging.getLogger(__name__)

bp = Blueprint("pwa", __name__)

ICONS = [  # (file under ui/static/pwa/, size, purpose)
    ("icon-192.png", 192, "any"),
    ("icon-512.png", 512, "any"),
    ("icon-maskable-512.png", 512, "maskable"),
]


# iPhone startup images (tools/make_pwa_icons.py SPLASH): device pixels, CSS size, ratio.
SPLASH = [
    (1320, 2868, 440, 956, 3), (1206, 2622, 402, 874, 3), (1290, 2796, 430, 932, 3),
    (1179, 2556, 393, 852, 3), (1284, 2778, 428, 926, 3), (1170, 2532, 390, 844, 3),
    (1080, 2340, 360, 780, 3), (1125, 2436, 375, 812, 3), (1242, 2688, 414, 896, 3),
    (828, 1792, 414, 896, 2), (750, 1334, 375, 667, 2),
]


def _app():
    import ui.app as A
    return A


def manifest_dict(lang: str) -> dict:
    """The web app manifest in *lang* (name from services/brand.py)."""
    from ui import assets, i18n
    return {
        "id": "/",
        "name": brand.APP_NAME,
        "short_name": brand.SHORT_NAME,
        "description": i18n.translate(lang, "pwa.description"),
        "lang": lang,
        "dir": i18n.text_dir(lang),
        "start_url": "/?source=pwa",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait",
        "theme_color": brand.THEME_COLOR,
        "background_color": brand.BACKGROUND_COLOR,
        "categories": ["games"],
        "icons": [{"src": assets.url(f"pwa/{f}"), "sizes": f"{n}x{n}", "type": "image/png", "purpose": p}
                  for f, n, p in ICONS],
    }


@bp.route("/manifest.webmanifest")
def manifest():
    from ui import i18n
    lang = i18n.normalize(request.args.get("lang")) or _app().get_locale()
    body = json.dumps(manifest_dict(lang), ensure_ascii=False, indent=1)
    resp = Response(body, mimetype="application/manifest+json")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


# --- Part 2: the service worker and the offline page -----------------------

OFFLINE_LOGO = "pwa/icon-192.png"


def offline_html() -> str:
    """The offline page, the same for every player (it picks its language)."""
    from flask import render_template
    from ui import assets, i18n
    texts = {lang: {k: i18n.translate(lang, f"pwa.offline.{k}") for k in ("title", "retrying", "retry")}
             for lang in i18n.LOCALES}
    return render_template("pwa/offline.html", texts=texts, logo=assets.url(OFFLINE_LOGO), brand=brand,
                           tea_css=_tea_css())


def _tea_css() -> str:
    """The tea loader's styles, for the self-contained offline page."""
    from pathlib import Path
    css = (Path(__file__).parent / "static" / "css" / "game-ui.css").read_text(encoding="utf-8")
    return css[css.index("/* tea-loader:start"):css.index("/* tea-loader:end")]


def _hash(*parts: str) -> str:
    import hashlib
    h = hashlib.sha1()
    for p in parts:
        h.update(p.encode("utf-8")); h.update(b"\0")
    return h.hexdigest()[:12]


def sw_context() -> dict:
    """What /sw.js is built from. Its VERSION follows the deployed app
    version (services/version.py) and the offline page: a deploy changes the
    file, so browsers install the new worker (part 3 shows the update)."""
    from services import version as app_version
    from ui import assets
    offline = offline_html()
    offline_url = f"/offline?v={_hash(offline)}"
    # The picture cards too: a J, Q or K must never wait for the network in the middle of a deal.
    precache = [assets.url(OFFLINE_LOGO)] + [assets.url(f) for f in assets.COURT_FILES]
    return {"version": _hash(app_version.info()["hash"], offline_url, *precache),
            "offline_url": offline_url, "precache": precache}


@bp.route("/sw.js")
def service_worker():
    from flask import render_template
    body = render_template("pwa/sw.js", **sw_context())
    resp = Response(body, mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"          # browsers check it on every navigation
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


@bp.route("/offline")
def offline():
    resp = Response(offline_html(), mimetype="text/html")
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["X-Robots-Tag"] = "noindex"
    return resp


# --- Part 4: the install prompt's numbers ---------------------------------

@bp.route("/api/pwa/event", methods=["POST"])
def pwa_event():
    """Counts for the admin dashboard (services/pwa_metrics.py)."""
    from flask import jsonify
    from services import pwa_metrics, rate_limit
    from ui.accounts import client_ip
    A = _app()
    data = request.get_json(force=True, silent=True) or {}
    if not A._json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    if not rate_limit.hit("pwa_event", client_ip()):
        return jsonify({"error": "rate_limited"}), 429
    event, platform = str(data.get("event", "")), str(data.get("platform", ""))
    if event not in pwa_metrics.EVENTS:
        return jsonify({"error": "missing_data"}), 400
    pwa_metrics.record(event, platform)
    return jsonify({"ok": True})


@bp.route("/api/conn/summary", methods=["POST"])
def conn_summary():
    """A page's connection summary, every few minutes (js/conn-stats.js):
    median round trip, reconnects, installed app or browser. No player id is
    kept (services/conn_health.py)."""
    from flask import jsonify
    from services import conn_health, rate_limit
    from ui.accounts import client_ip
    A = _app()
    data = request.get_json(force=True, silent=True) or {}
    if not A._json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    if not rate_limit.hit("conn_summary", client_ip()):
        return jsonify({"error": "rate_limited"}), 429
    if not conn_health.client_summary(data):
        return jsonify({"error": "missing_data"}), 400
    return jsonify({"ok": True})


@bp.route("/api/perf/report", methods=["POST"])
def perf_report():
    """A report from the hidden performance overlay (js/perf.js, ?perf=1):
    numbers and the kind of device, no player id (services/perf_reports.py)."""
    from flask import jsonify
    from services import perf_reports, rate_limit
    from ui.accounts import client_ip
    A = _app()
    data = request.get_json(force=True, silent=True) or {}
    if not A._json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    if not rate_limit.hit("perf_report", client_ip()):
        return jsonify({"error": "rate_limited"}), 429
    if not perf_reports.add(data.get("report")):
        return jsonify({"error": "missing_data"}), 400
    return jsonify({"ok": True})


# --- Part 5: transfer code, Safari → the iPhone home-screen app ------------

def pwa_page_info() -> dict:
    """window.CHK_PWA: is this the installed app's first start as a new guest
    (start_url ?source=pwa, no finished game, not saved)? Only then the app
    asks for a transfer code. Saved: the iPhone guide mentions signing in."""
    from flask import g
    from services import accounts
    from services.stats import finished_games
    gid = g.get("guest_id")
    saved = bool(gid) and accounts.is_saved(gid)
    fresh = request.args.get("source") == "pwa" and (not gid or (not saved and finished_games(gid) == 0))
    return {"fresh": fresh, "saved": saved}


@bp.app_context_processor
def _pwa_context():
    return {"pwa_page_info": pwa_page_info}


@bp.route("/api/pwa/transfer", methods=["POST"])
def transfer_create():
    """A one-time code for this player (the iPhone guide, before installing)."""
    from flask import jsonify
    from models import admin as A_
    from services import rate_limit, transfer
    A = _app()
    data = request.get_json(force=True, silent=True) or {}
    if not A._json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    from flask import g
    gid = g.get("guest_id")
    if not gid:
        return jsonify({"error": "no_session"}), 401
    if not rate_limit.hit("transfer_new", gid):
        return jsonify({"error": "rate_limited", "retry_after": rate_limit.retry_after("transfer_new", gid)}), 429
    code, expires = transfer.create(gid)
    A_.audit("player", "transfer_code_created", target_type="player", target_id=gid)
    return jsonify({"ok": True, "code": code, "expires_in": int(transfer.TTL.total_seconds())})


@bp.route("/api/pwa/transfer/use", methods=["POST"])
def transfer_use():
    """The installed app: the code → this app gets that player (ui/accounts.sign_in:
    a guest with progress here is asked keep-or-merge first)."""
    from flask import jsonify
    from models import admin as A_
    from services import rate_limit, transfer
    from ui.accounts import client_ip, sign_in, _guest
    A = _app()
    data = request.get_json(force=True, silent=True) or {}
    if not A._json_csrf_ok(data):
        return jsonify({"error": "invalid_csrf"}), 403
    ip = client_ip()
    if not rate_limit.hit("transfer_ip", ip) or not rate_limit.hit("transfer_all", "all"):
        A_.audit("player", "transfer_limited", target_type="player", target_id=_guest())
        return jsonify({"error": "rate_limited", "retry_after": rate_limit.retry_after("transfer_ip", ip)}), 429
    target = transfer.redeem(str(data.get("code", ""))[:20])
    if not target:
        A_.audit("player", "transfer_failed", target_type="player", target_id=_guest())
        return jsonify({"error": "transfer_wrong"}), 400
    status = sign_in(target, "transfer")
    if status == "choose":
        return jsonify({"ok": True, "status": status, "redirect": "/settings?account=choose#account"})
    return jsonify({"ok": True, "status": status, "redirect": "/?account=signed_in"})
