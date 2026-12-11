"""The installable app's numbers for the admin dashboard (REPORT.md "PWA").

Daily counts by platform, nothing per player: the install prompt shown,
"Later", installed; sessions opened in the installed app (standalone) or in a
browser tab. js/pwa.js sends them (POST /api/pwa/event), once per session for
"shown" and the session kinds.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from models.db import get_connection

logger = logging.getLogger(__name__)

EVENTS = ("prompt_shown", "prompt_dismissed", "installed", "session_standalone", "session_browser")
PLATFORMS = ("android", "ios", "desktop", "other")
PLATFORM_LABELS = {"android": "Android", "ios": "iPhone / iPad", "desktop": "Computer", "other": "Other"}


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def record(event: str, platform: str) -> bool:
    if event not in EVENTS:
        return False
    if platform not in PLATFORMS:
        platform = "other"
    conn = get_connection()
    try:
        conn.execute("INSERT INTO pwa_daily (day, event, platform, n) VALUES (?, ?, ?, 1) "
                     "ON CONFLICT (day, event, platform) DO UPDATE SET n = pwa_daily.n + 1",
                     (_today(), event, platform))
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        logger.exception("pwa_metrics: could not record %s", event)
        return False
    finally:
        conn.close()


def table(days: int = 30) -> dict:
    """{"rows": [{platform, shown, dismissed, installed, standalone, browser, pct}], "total": {...}}."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    c: dict = {}
    conn = get_connection()
    try:
        for r in conn.execute("SELECT event, platform, SUM(n) AS n FROM pwa_daily WHERE day >= ? "
                              "GROUP BY event, platform", (since,)):
            c.setdefault(r["platform"], {})[r["event"]] = int(r["n"] or 0)
    finally:
        conn.close()

    def row(label, d):
        st, br = d.get("session_standalone", 0), d.get("session_browser", 0)
        return {"platform": label, "shown": d.get("prompt_shown", 0), "dismissed": d.get("prompt_dismissed", 0),
                "installed": d.get("installed", 0), "standalone": st, "browser": br,
                "pct": round(100.0 * st / (st + br), 1) if st + br else None}

    rows = [row(PLATFORM_LABELS[p], c[p]) for p in PLATFORMS if p in c]
    total: dict = {}
    for d in c.values():
        for k, v in d.items():
            total[k] = total.get(k, 0) + v
    return {"rows": rows, "total": row("Total", total)}
