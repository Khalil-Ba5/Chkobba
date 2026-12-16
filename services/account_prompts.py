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
TRACKED = ("games3", "level2", "first_win", "first_chkobba", "results",
           "reminder_level3", "reminder_games10", "reminder_streak3", "friend", "profile", "signin", "leaderboard")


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
                 "first_chkobba": "First Chkobba", "results": "Results screen (win or Chkobba)",
                 "reminder_level3": "Loss reminder: Level 3", "reminder_games10": "Loss reminder: 10 games",
                 "reminder_streak3": "Loss reminder: 3-day streak",
                 "friend": "Adding a friend", "profile": "Profile", "signin": "Sign-in sheet",
                 "leaderboard": "Weekly leaderboard",
                 "other": "Other"}


def table(days: int = 30) -> list[dict]:
    """Admin dashboard rows: shown / dismissed / linked by moment (labels in
    English). Every card's moment has a row, at 0 too (home card, results
    screen, loss reminders); the others only once something happened there."""
    c = counts(days)
    cards = set(MOMENTS) | {"results"}
    keys = [m for m in MOMENT_LABELS if m in cards or any(m in c[e] for e in EVENTS)]
    keys += sorted({m for e in EVENTS for m in c[e]} - set(keys))
    return [{"moment": MOMENT_LABELS.get(m, m), "shown": c["prompt_shown"].get(m, 0),
             "dismissed": c["prompt_dismissed"].get(m, 0), "linked": c["linked"].get(m, 0)} for m in keys]


# ── The "save your progress" card (home page) ────────────────────────────────
# Never before the first finished game, never in a game (home page only).
# Moments: the 3rd finished game, Level 2, the first win, the first Chkobba;
# then the loss reminders ("Your N games are only saved in this browser."):
# Level 3, 10 finished games, 3 days in a row with a finished game.
# At most once every 3 days; never again after 3 "Not now".

REMINDERS = ("reminder_level3", "reminder_games10", "reminder_streak3")
MOMENTS = ("games3", "level2", "first_win", "first_chkobba") + REMINDERS
STREAK_DAYS = 3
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


def daily_streak(gid: str, today=None) -> int:
    """Days in a row (UTC dates) with at least one finished game, ending today
    or yesterday (today's game may still come)."""
    today = today or datetime.now(timezone.utc).date()
    conn = get_connection()
    try:
        rows = conn.execute("SELECT ended_at FROM player_matches WHERE guest_id = ? AND abandoned = 0 "
                            "ORDER BY ended_at DESC LIMIT 400", (gid,)).fetchall()
    finally:
        conn.close()
    days = set()
    for r in rows:
        try:
            days.add(datetime.fromisoformat(r["ended_at"]).astimezone(timezone.utc).date())
        except (TypeError, ValueError):
            pass
    day = today if today in days else today - timedelta(days=1)
    n = 0
    while day in days:
        n += 1
        day -= timedelta(days=1)
    return n


def reached(gid: str, now: datetime | None = None) -> list[str]:
    """The moments this player has reached, in MOMENTS order."""
    from services.stats import finished_games, summary
    st = summary(gid)
    done = set(st.get("goals_done") or [])
    games = finished_games(gid)
    lvl = st.get("level", 1)
    ok = {"games3": games >= 3, "level2": lvl >= 2,
          "first_win": "win" in done, "first_chkobba": "chkobba" in done,
          "reminder_level3": lvl >= 3, "reminder_games10": games >= 10,
          "reminder_streak3": daily_streak(gid, (now or datetime.now(timezone.utc)).date()) >= STREAK_DAYS}
    return [m for m in MOMENTS if ok[m]]


def _may_ask(gid: str, now: datetime) -> dict | None:
    """The rules every card shares (home and results screen): a guest, after a
    finished game, at most once every 3 days, never after 3 "Not now".
    Returns the player's prompt prefs when a card may show now."""
    from services import accounts
    from services.stats import finished_games
    if not gid or accounts.is_saved(gid) or finished_games(gid) < 1:
        return None
    p = _prefs(gid)
    if int(p.get(_K_DISMISSED) or 0) >= MAX_DISMISSALS:
        return None
    last = p.get(_K_LAST)
    if last:
        try:
            if now - datetime.fromisoformat(last) < EVERY:
                return None
        except ValueError:
            pass
    return p


def pick(gid: str, now: datetime | None = None) -> str | None:
    """The moment to show the home card for now (and count it as shown), or None."""
    now = now or datetime.now(timezone.utc)
    p = _may_ask(gid, now)
    if p is None:
        return None
    shown = [m for m in (p.get(_K_SHOWN) or "").split(",") if m]
    moment = next((m for m in reached(gid, now) if m not in shown), None)
    if not moment:
        return None
    _set(gid, {_K_LAST: now.isoformat(), _K_SHOWN: ",".join(shown + [moment])})
    record("prompt_shown", moment)
    return moment


# ── The card on the results screen ───────────────────────────────────────────
# After a win or a game with a Chkobba (never after a loss without one), on the
# results screen of the game just finished. Same rules and counters as the
# home card: one card every 3 days at most, wherever it shows.

RESULTS = "results"
RECENT = timedelta(minutes=15)       # "the game just finished"


def last_game(gid: str) -> dict | None:
    """The player's latest finished game that counts: {result, chkobbas, ended_at}."""
    conn = get_connection()
    try:
        r = conn.execute("SELECT result, chkobbas, ended_at FROM player_matches WHERE guest_id = ? "
                         "AND abandoned = 0 AND COALESCE(uncounted, 0) = 0 ORDER BY ended_at DESC, id DESC LIMIT 1",
                         (gid,)).fetchone()
    finally:
        conn.close()
    return {"result": r["result"], "chkobbas": int(r["chkobbas"] or 0), "ended_at": r["ended_at"]} if r else None


def pick_results(gid: str, now: datetime | None = None) -> str | None:
    """"win" | "chkobba" when the results screen shows the card now (counted
    as shown), else None."""
    now = now or datetime.now(timezone.utc)
    p = _may_ask(gid, now)
    if p is None:
        return None
    g = last_game(gid)
    if not g:
        return None
    try:
        if now - datetime.fromisoformat(g["ended_at"]) > RECENT:
            return None
    except (TypeError, ValueError):
        return None
    kind = "win" if g["result"] == "W" else "chkobba" if g["chkobbas"] > 0 else None
    if not kind:
        return None
    _set(gid, {_K_LAST: now.isoformat()})
    record("prompt_shown", RESULTS)
    return kind


CARD_MOMENTS = MOMENTS + (RESULTS,)


def dismiss(gid: str, moment: str) -> int:
    """"Not now" (any card): returns how many times the player said so."""
    n = int(_prefs(gid).get(_K_DISMISSED) or 0) + 1
    _set(gid, {_K_DISMISSED: n})
    record("prompt_dismissed", moment if moment in CARD_MOMENTS else "")  # the cards' moments only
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


# The order of the save buttons: Google, Facebook, then the recovery code
# (always last, in the templates). Inside Facebook's own apps (Facebook,
# Messenger, Instagram) Facebook comes first: Google can't be used there.
ORDER = ("google", "facebook", "apple")
FACEBOOK_FIRST = ("facebook", "messenger", "instagram")


def button_order(providers: list[str], in_app: str | None) -> list[str]:
    out = sorted(providers, key=lambda p: ORDER.index(p) if p in ORDER else len(ORDER))
    if in_app in FACEBOOK_FIRST and "facebook" in out:
        out.remove("facebook")
        out.insert(0, "facebook")
    return out


def in_app_browser(user_agent: str | None) -> str | None:
    """"facebook" | "messenger" | "instagram" | "whatsapp" | None."""
    ua = user_agent or ""
    return next((name for name, rx in _IN_APP if rx.search(ua)), None)
