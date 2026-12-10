"""Players as the admin area sees them: search and the player page."""
from __future__ import annotations

import json
import re

from models import admin as A
from models.db import get_connection

PER_PAGE = 25
FILTERS = ("recent", "banned", "muted", "reported", "test")

# Takes two parameters: now, now.
_ACTIVE = ("EXISTS (SELECT 1 FROM sanctions s WHERE s.guest_id = g.guest_id AND s.kind = '{kind}' "
           "AND s.lifted_at IS NULL AND s.starts_at <= ? AND (s.ends_at IS NULL OR s.ends_at > ?))")


def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def search(q: str = "", filt: str = "", page: int = 1, per_page: int = PER_PAGE) -> tuple[list[dict], int]:
    """By display name (part of it), by "#1234" (every player with that name or
    that internal number), by public player number ("48 213 907", exact), or by
    internal id (or its start); then an optional filter."""
    from services.player_numbers import normalize
    q = (q or "").strip()[:64]
    now = A.now_iso()
    where, args = ["1 = 1"], []
    public = normalize(q) if not q.startswith("#") else None
    if q:
        m = re.fullmatch(r"#?(\d{1,7})", q)
        if public is not None:
            where.append("EXISTS (SELECT 1 FROM player_numbers n WHERE n.guest_id = g.guest_id AND n.number = ?)")
            args.append(public)
        elif m and q.startswith("#"):
            where.append("(g.display_name = ? OR g.player_number = ?)")
            args += ["#" + m.group(1).zfill(4) if len(m.group(1)) < 4 else q, int(m.group(1))]
        elif re.fullmatch(r"[0-9a-f]{6,64}", q):
            where.append("(g.guest_id LIKE ? OR LOWER(g.display_name) LIKE LOWER(?) ESCAPE '\\')")
            args += [q + "%", _like(q)]
        else:
            where.append("LOWER(g.display_name) LIKE LOWER(?) ESCAPE '\\'")
            args.append(_like(q))
    order = "g.created_at DESC"
    conn = get_connection()
    try:
        if filt == "recent":
            where.append("g.last_seen_at >= ?")
            args.append(A.ago_iso(hours=24))
            order = "g.last_seen_at DESC"
        elif filt == "banned":
            where.append(_ACTIVE.format(kind="ban"))
            args += [now, now]
        elif filt == "muted":
            where.append(_ACTIVE.format(kind="mute"))
            args += [now, now]
        elif filt == "test":
            where.append("g.is_test = 1")
        elif filt == "reported":
            where.append("EXISTS (SELECT 1 FROM reports r WHERE r.reported_id = g.guest_id AND r.status = 'open')")
        w = " AND ".join(where)
        total = conn.execute(f"SELECT COUNT(*) FROM guests g WHERE {w}", args).fetchone()[0]
        rows = conn.execute(
            f"SELECT g.guest_id, g.display_name, g.player_number, "
            f"(SELECT n.number FROM player_numbers n WHERE n.guest_id = g.guest_id) AS public_number, g.created_at, g.last_seen_at, g.is_test, "
            f"g.deleted_at, g.avatar_key, {_ACTIVE.format(kind='ban')} AS banned, {_ACTIVE.format(kind='mute')} AS muted, "
            f"(SELECT COUNT(*) FROM player_matches pm WHERE pm.guest_id = g.guest_id) AS games "
            f"FROM guests g WHERE {w} ORDER BY {order} LIMIT ? OFFSET ?",
            [now, now, now, now] + args + [per_page, max(0, page - 1) * per_page]).fetchall()
        from services.player_numbers import fmt
        return [{**dict(r), "public_number": fmt(r["public_number"])} for r in rows], total
    finally:
        conn.close()


def last_games(guest_id: str, limit: int = 20) -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT match_key, mode, category, opponents, my_score, opp_score, result, abandoned, forfeit_win, "
            "duration_s, ended_at FROM player_matches WHERE guest_id = ? ORDER BY ended_at DESC, id DESC LIMIT ?",
            (guest_id, limit)).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["opponents"] = ", ".join(json.loads(d["opponents"] or "[]")) or "?"
        except ValueError:
            d["opponents"] = "?"
        out.append(d)
    return out


def profile(guest_id: str) -> dict | None:
    from services import moderation, stats
    from services.avatars import player_avatar_static_path
    conn = get_connection()
    try:
        g = conn.execute("SELECT * FROM guests WHERE guest_id = ?", (guest_id,)).fetchone()
        if not g:
            return None
        g = dict(g)
        friends = conn.execute("SELECT COUNT(*) FROM guest_friends WHERE guest_id = ?", (guest_id,)).fetchone()[0]
        pn = conn.execute("SELECT number, retired_at FROM player_numbers WHERE guest_id = ?", (guest_id,)).fetchone()
        reports_against = [dict(r) for r in conn.execute(
            "SELECT id, reporter_id, reason, status, created_at FROM reports WHERE reported_id = ? "
            "ORDER BY id DESC LIMIT 50", (guest_id,))]
        reports_by = [dict(r) for r in conn.execute(
            "SELECT id, reported_id, reason, status, created_at FROM reports WHERE reporter_id = ? "
            "ORDER BY id DESC LIMIT 50", (guest_id,))]
    finally:
        conn.close()
    path = player_avatar_static_path(g.get("avatar_key"))
    from services import accounts
    from services.avatars import photo_url_path
    from services.player_numbers import fmt
    return {
        "g": g,
        "avatar_url": photo_url_path(g.get("avatar_key")) or (("/static/" + path) if path else None),
        "methods": accounts.methods(guest_id),
        "stats": stats.summary(guest_id, recent=0),
        "games": last_games(guest_id),
        "friends": friends,
        "public_number": fmt(pn["number"]) if pn else "",
        "public_number_retired": bool(pn and pn["retired_at"]),
        "sanctions": moderation.history(guest_id),
        "active": moderation.active(guest_id),
        "names": moderation.name_history(guest_id),
        "reports_against": reports_against,
        "reports_by": reports_by,
    }
