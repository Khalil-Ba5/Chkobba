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
    return render_template("pwa/offline.html", texts=texts, logo=assets.url(OFFLINE_LOGO), brand=brand)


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
    precache = [assets.url(OFFLINE_LOGO)]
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
