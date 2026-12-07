"""Players as the admin area sees them: search and the player page."""
from __future__ import annotations

import json
import re

from models import admin as A
from models.db import get_connection

PER_PAGE = 25
FILTERS = ("recent", "banned", "muted", "reported", "test")

_ACTIVE = ("EXISTS (SELECT 1 FROM sanctions s WHERE s.guest_id = g.guest_id AND s.kind = '{kind}' "
           "AND s.lifted_at IS NULL AND s.starts_at <= :now AND (s.ends_at IS NULL OR s.ends_at > :now))")


def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _has_reports(conn) -> bool:
    import sqlite3
    if not isinstance(conn, sqlite3.Connection):
        return True
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'reports'").fetchone())


def search(q: str = "", filt: str = "", page: int = 1, per_page: int = PER_PAGE) -> tuple[list[dict], int]:
    """By display name (part of it), by "#1234" (every player with that name or
    that number), or by internal id (or its start); then an optional filter."""
    q = (q or "").strip()[:64]
    where, args = ["1 = 1"], {"now": A.now_iso()}
    if q:
        m = re.fullmatch(r"#?(\d{1,7})", q)
        if m and q.startswith("#"):
            where.append("(g.display_name = :exact OR g.player_number = :num)")
            args.update(exact="#" + m.group(1).zfill(4) if len(m.group(1)) < 4 else q, num=int(m.group(1)))
        elif re.fullmatch(r"[0-9a-f]{6,64}", q):
            where.append("(g.guest_id LIKE :idp OR g.display_name LIKE :like ESCAPE '\\')")
            args.update(idp=q + "%", like=_like(q))
        else:
            where.append("g.display_name LIKE :like ESCAPE '\\'")
            args["like"] = _like(q)
    order = "g.created_at DESC"
    conn = get_connection()
    try:
        if filt == "recent":
            where.append("g.last_seen_at >= :since")
            args["since"] = A.ago_iso(hours=24)
            order = "g.last_seen_at DESC"
        elif filt == "banned":
            where.append(_ACTIVE.format(kind="ban"))
        elif filt == "muted":
            where.append(_ACTIVE.format(kind="mute"))
        elif filt == "test":
            where.append("g.is_test = 1")
        elif filt == "reported":
            if not _has_reports(conn):
                return [], 0
            where.append("EXISTS (SELECT 1 FROM reports r WHERE r.reported_id = g.guest_id AND r.status = 'open')")
        w = " AND ".join(where)
        total = conn.execute(f"SELECT COUNT(*) FROM guests g WHERE {w}", args).fetchone()[0]
        rows = conn.execute(
            f"SELECT g.guest_id, g.display_name, g.player_number, g.created_at, g.last_seen_at, g.is_test, "
            f"g.deleted_at, g.avatar_key, {_ACTIVE.format(kind='ban')} AS banned, {_ACTIVE.format(kind='mute')} AS muted, "
            f"(SELECT COUNT(*) FROM player_matches pm WHERE pm.guest_id = g.guest_id) AS games "
            f"FROM guests g WHERE {w} ORDER BY {order} LIMIT :lim OFFSET :off",
            {**args, "lim": per_page, "off": max(0, page - 1) * per_page}).fetchall()
        return [dict(r) for r in rows], total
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
        reports_against = reports_by = []
        if _has_reports(conn):
            reports_against = [dict(r) for r in conn.execute(
                "SELECT id, reporter_id, reason, status, created_at FROM reports WHERE reported_id = ? "
                "ORDER BY id DESC LIMIT 50", (guest_id,))]
            reports_by = [dict(r) for r in conn.execute(
                "SELECT id, reported_id, reason, status, created_at FROM reports WHERE reporter_id = ? "
                "ORDER BY id DESC LIMIT 50", (guest_id,))]
    finally:
        conn.close()
    path = player_avatar_static_path(g.get("avatar_key"))
    return {
        "g": g,
        "avatar_url": ("/static/" + path) if path else None,
        "stats": stats.summary(guest_id, recent=0),
        "games": last_games(guest_id),
        "friends": friends,
        "sanctions": moderation.history(guest_id),
        "active": moderation.active(guest_id),
        "names": moderation.name_history(guest_id),
        "reports_against": reports_against,
        "reports_by": reports_by,
    }
