"""Asking players to save their progress, and our own numbers about it.

    record(event, moment)  -> one line in account_events (no guest id):
        prompt_shown | prompt_dismissed | linked, by moment
    counts(days=30)        -> {event: {moment: n}} for the admin dashboard
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from models.db import get_connection

logger = logging.getLogger(__name__)

EVENTS = ("prompt_shown", "prompt_dismissed", "linked")
# Where a save can start (the card's moments, the friend gate, the profile);
# anything else the browser sends is counted as "" (Other).
TRACKED = ("games3", "level2", "first_win", "first_chkobba", "friend", "profile", "signin")


def record(event: str, moment: str = "") -> None:
    if event not in EVENTS:
        return
    try:
        conn = get_connection()
        try:
            conn.execute("INSERT INTO account_events (at, event, moment) VALUES (?, ?, ?)",
                         (datetime.now(timezone.utc).isoformat(), event, moment if moment in TRACKED else ""))
            conn.commit()
        finally:
            conn.close()
    except Exception:
        logger.exception("[account] metric not recorded")


def counts(days: int = 30) -> dict:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    out: dict = {e: {} for e in EVENTS}
    conn = get_connection()
    try:
        for r in conn.execute("SELECT event, moment, COUNT(*) AS n FROM account_events WHERE at >= ? "
                              "GROUP BY event, moment", (since,)):
            out.setdefault(r["event"], {})[r["moment"] or "other"] = int(r["n"])
    finally:
        conn.close()
    return out


MOMENT_LABELS = {"games3": "After 3 games", "level2": "Level 2", "first_win": "First win",
                 "first_chkobba": "First Chkobba", "friend": "Adding a friend", "profile": "Profile", "signin": "Sign-in sheet",
                 "other": "Other"}


def table(days: int = 30) -> list[dict]:
    """Admin dashboard rows: shown / dismissed / linked by moment (labels in English)."""
    c = counts(days)
    keys = [m for m in MOMENT_LABELS if any(m in c[e] for e in EVENTS)]
    keys += sorted({m for e in EVENTS for m in c[e]} - set(keys))
    return [{"moment": MOMENT_LABELS.get(m, m), "shown": c["prompt_shown"].get(m, 0),
             "dismissed": c["prompt_dismissed"].get(m, 0), "linked": c["linked"].get(m, 0)} for m in keys]


# ── The "save your progress" card (home page) ────────────────────────────────
# Never before the first finished game, never in a game (home page only).
# Moments: the 3rd finished game, Level 2, the first win, the first Chkobba.
# At most once every 3 days; never again after 3 "Not now".

MOMENTS = ("games3", "level2", "first_win", "first_chkobba")
EVERY = timedelta(days=3)
MAX_DISMISSALS = 3
_K_LAST, _K_DISMISSED, _K_SHOWN = "acct_prompt_last", "acct_prompt_dismissed", "acct_prompt_shown"


def _prefs(gid: str) -> dict:
    conn = get_connection()
    try:
        return {r["key"]: r["value"] for r in conn.execute(
            "SELECT key, value FROM player_prefs WHERE guest_id = ? AND key IN (?, ?, ?)",
            (gid, _K_LAST, _K_DISMISSED, _K_SHOWN))}
    finally:
        conn.close()


def _set(gid: str, values: dict) -> None:
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection()
    try:
        for k, v in values.items():
            conn.execute("INSERT INTO player_prefs (guest_id, key, value, updated_at) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT (guest_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                         (gid, k, str(v), now))
        conn.commit()
    finally:
        conn.close()


def reached(gid: str) -> list[str]:
    """The moments this player has reached, in MOMENTS order."""
    from services.stats import finished_games, summary
    st = summary(gid)
    done = set(st.get("goals_done") or [])
    ok = {"games3": finished_games(gid) >= 3, "level2": st.get("level", 1) >= 2,
          "first_win": "win" in done, "first_chkobba": "chkobba" in done}
    return [m for m in MOMENTS if ok[m]]


def pick(gid: str, now: datetime | None = None) -> str | None:
    """The moment to show the card for now (and count it as shown), or None."""
    from services import accounts
    from services.stats import finished_games
    if not gid or accounts.is_saved(gid) or finished_games(gid) < 1:
        return None
    p = _prefs(gid)
    if int(p.get(_K_DISMISSED) or 0) >= MAX_DISMISSALS:
        return None
    now = now or datetime.now(timezone.utc)
    last = p.get(_K_LAST)
    if last:
        try:
            if now - datetime.fromisoformat(last) < EVERY:
                return None
        except ValueError:
            pass
    shown = [m for m in (p.get(_K_SHOWN) or "").split(",") if m]
    moment = next((m for m in reached(gid) if m not in shown), None)
    if not moment:
        return None
    _set(gid, {_K_LAST: now.isoformat(), _K_SHOWN: ",".join(shown + [moment])})
    record("prompt_shown", moment)
    return moment


def dismiss(gid: str, moment: str) -> int:
    """"Not now": returns how many times the player said so."""
    n = int(_prefs(gid).get(_K_DISMISSED) or 0) + 1
    _set(gid, {_K_DISMISSED: n})
    record("prompt_dismissed", moment if moment in MOMENTS else "")  # the card's moments only
    return n


# ── In-app browsers ──────────────────────────────────────────────────────────
# Google refuses sign-ins inside these (embedded web views): the button says
# to open the page in the browser instead. Facebook and the code still work.

import re  # noqa: E402

# Order matters: Messenger's web view also carries Facebook's FBAN / FB_IAB marks.
_IN_APP = [("messenger", re.compile(r"messenger", re.I)),
           ("instagram", re.compile(r"Instagram")),
           ("facebook", re.compile(r"FBAN|FBAV|FB_IAB|FBIOS|FB4A|\[FB")),
           ("whatsapp", re.compile(r"WhatsApp"))]


def in_app_browser(user_agent: str | None) -> str | None:
    """"facebook" | "messenger" | "instagram" | "whatsapp" | None."""
    ua = user_agent or ""
    return next((name for name, rx in _IN_APP if rx.search(ua)), None)
