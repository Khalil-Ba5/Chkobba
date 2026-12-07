"""Admin data: the audit log (append-only) and admin settings.

Times are ISO-8601 UTC strings, compared as strings (same format everywhere).
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

from .db import get_connection

logger = logging.getLogger(__name__)


def now_iso(dt: datetime | None = None) -> str:
    return (dt or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")


def ago_iso(**delta) -> str:
    return now_iso(datetime.now(timezone.utc) - timedelta(**delta))


def _s(v) -> str | None:
    if v is None:
        return None
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, sort_keys=True)


# ── Audit log ────────────────────────────────────────────────────────────────

def audit(admin: str, action: str, *, target_type: str | None = None, target_id: str | None = None,
          reason: str | None = None, old=None, new=None, ip: str | None = None, detail=None,
          conn=None) -> None:
    """Append one entry. With *conn*, inside the caller's transaction (the
    change and its audit entry are written together)."""
    own = conn is None
    c = conn or get_connection()
    try:
        c.execute(
            "INSERT INTO admin_audit (at, admin, action, target_type, target_id, reason, old_value, "
            "new_value, ip, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (now_iso(), (admin or "?")[:64], action, target_type, None if target_id is None else str(target_id),
             (reason or None) and reason[:500], _s(old), _s(new), ip, _s(detail)))
        if own:
            c.commit()
    finally:
        if own:
            c.close()


AUDIT_PAGE = 50


def audit_list(*, page: int = 1, action: str | None = None, target_type: str | None = None,
               target_id: str | None = None, per_page: int = AUDIT_PAGE) -> tuple[list[dict], int]:
    where, args = [], []
    if action:
        where.append("action = ?"); args.append(action)
    if target_type:
        where.append("target_type = ?"); args.append(target_type)
    if target_id:
        where.append("target_id = ?"); args.append(target_id)
    w = ("WHERE " + " AND ".join(where)) if where else ""
    conn = get_connection()
    try:
        total = conn.execute(f"SELECT COUNT(*) FROM admin_audit {w}", args).fetchone()[0]
        rows = conn.execute(f"SELECT * FROM admin_audit {w} ORDER BY id DESC LIMIT ? OFFSET ?",
                            args + [per_page, max(0, page - 1) * per_page]).fetchall()
        return [dict(r) for r in rows], total
    finally:
        conn.close()


def recent_login_failures(*, ip: str | None = None, username: str | None = None, minutes: int = 15) -> int:
    """Failed logins in the last *minutes* for this IP or this username,
    counted after the last successful login of that same IP / username."""
    col, val = ("ip", ip) if ip is not None else ("admin", username)
    since = ago_iso(minutes=minutes)
    conn = get_connection()
    try:
        last_ok = conn.execute(
            f"SELECT MAX(at) FROM admin_audit WHERE action = 'login_success' AND {col} = ?", (val,)).fetchone()[0]
        start = max(since, last_ok or "")
        return conn.execute(
            f"SELECT COUNT(*) FROM admin_audit WHERE action = 'login_failed' AND {col} = ? AND at >= ?",
            (val, start)).fetchone()[0]
    finally:
        conn.close()


# ── Settings ─────────────────────────────────────────────────────────────────

def get_setting(key: str, default=None):
    conn = get_connection()
    try:
        row = conn.execute("SELECT value FROM admin_settings WHERE key = ?", (key,)).fetchone()
    finally:
        conn.close()
    if not row:
        return default
    try:
        return json.loads(row[0])
    except ValueError:
        return default


def set_setting(key: str, value, *, by: str | None = None, conn=None) -> None:
    own = conn is None
    c = conn or get_connection()
    try:
        c.execute(
            "INSERT INTO admin_settings (key, value, updated_at, updated_by) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at, "
            "updated_by = excluded.updated_by",
            (key, json.dumps(value, ensure_ascii=False), now_iso(), by))
        if own:
            c.commit()
    finally:
        if own:
            c.close()
