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
