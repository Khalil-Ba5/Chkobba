"""What every player is told: announcements and maintenance.

Announcements: a banner (info / warning) with a text in en, fr and ar-TN,
shown between starts_at and ends_at (or until an admin ends it). Players
can close one; that is remembered in their browser (js/notices.js).

Maintenance (admin_settings key "maintenance", so it survives a restart;
the env var MAINTENANCE_MODE=1 is an emergency switch that wins):
- warning: a start time is set in the future: everyone sees "Maintenance in
  N minutes";
- active: no new game or room can start (HTTP and socket, checked in
  ui/app.py and ui/sockets.py); games already running go on to their end;
  every page shows the maintenance message. The admin area keeps working.

Changes are pushed live to every connected page (socket event "notices").
"""
from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone

from models import admin as A
from models.db import get_connection

logger = logging.getLogger(__name__)

KINDS = ("info", "warning")
LANGS = ("en", "fr", "ar")
TEXT_MAX = 300
MAX_WARN_MINUTES = 240
CACHE_S = 5.0

_lock = threading.Lock()
_cache: tuple[float, dict] | None = None


def _forget() -> None:
    global _cache
    with _lock:
        _cache = None


def _parse(iso: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(iso) if iso else None
    except ValueError:
        return None


# ── Maintenance ──────────────────────────────────────────────────────────────

def maintenance(now: datetime | None = None) -> dict:
    """{phase: off|warning|active, starts_at, env}."""
    if os.environ.get("MAINTENANCE_MODE", "").strip() == "1":
        return {"phase": "active", "starts_at": None, "env": True}
    m = A.get_setting("maintenance") or {}
    starts = _parse(m.get("starts_at"))
    if not m.get("on") or not starts:
        return {"phase": "off", "starts_at": None, "env": False}
    now = now or datetime.now(timezone.utc)
    return {"phase": "active" if starts <= now else "warning", "starts_at": m["starts_at"], "env": False}


def maintenance_active() -> bool:
    return public()["maintenance"]["phase"] == "active"


def set_maintenance(on: bool, minutes: int, *, admin: str, reason: str, ip: str) -> dict:
    old = maintenance()
    value = {"on": False}
    if on:
        minutes = max(0, min(MAX_WARN_MINUTES, int(minutes)))
        value = {"on": True, "starts_at": A.now_iso(datetime.now(timezone.utc) + timedelta(minutes=minutes))}
    conn = get_connection()
    try:
        A.set_setting("maintenance", value, by=admin, conn=conn)
        A.audit(admin, "maintenance_on" if on else "maintenance_off", target_type="setting",
                target_id="maintenance", reason=reason, old=old, new=value, ip=ip, conn=conn)
        conn.commit()
    finally:
        conn.close()
    _forget()
    push()
    return value


# ── Announcements ────────────────────────────────────────────────────────────

def _row(r) -> dict:
    return dict(r)


def live_announcements(now: str | None = None) -> list[dict]:
    now = now or A.now_iso()
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM announcements WHERE ended_at IS NULL AND starts_at <= ? AND (ends_at IS NULL OR ends_at > ?) "
            "ORDER BY id DESC", (now, now)).fetchall()
        return [_row(r) for r in rows]
    finally:
        conn.close()


def all_announcements(page: int = 1, per_page: int = 20) -> tuple[list[dict], int]:
    conn = get_connection()
    try:
        total = conn.execute("SELECT COUNT(*) FROM announcements").fetchone()[0]
        rows = conn.execute("SELECT * FROM announcements ORDER BY id DESC LIMIT ? OFFSET ?",
                            (per_page, max(0, page - 1) * per_page)).fetchall()
    finally:
        conn.close()
    now = A.now_iso()
    out = []
    for r in rows:
        d = _row(r)
        d["state"] = ("ended" if d["ended_at"] or (d["ends_at"] and d["ends_at"] <= now)
                      else "scheduled" if d["starts_at"] > now else "live")
        out.append(d)
    return out, total


def create(texts: dict, kind: str, starts_at: str | None, ends_at: str | None, *, admin: str, ip: str) -> int:
    """texts: {'en','fr','ar'} (all required, ≤300 chars). Raises ValueError."""
    clean = {k: " ".join((texts.get(k) or "").split()) for k in LANGS}
    if kind not in KINDS or not all(clean.values()) or any(len(v) > TEXT_MAX for v in clean.values()):
        raise ValueError("bad announcement")
    starts = starts_at or A.now_iso()
    if ends_at and ends_at <= starts:
        raise ValueError("ends before it starts")
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO announcements (text_en, text_fr, text_ar, kind, starts_at, ends_at, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (clean["en"], clean["fr"], clean["ar"], kind, starts, ends_at, admin, A.now_iso()))
        aid = cur.lastrowid
        A.audit(admin, "announcement_create", target_type="announcement", target_id=str(aid), reason=None,
                new={**clean, "kind": kind, "starts_at": starts, "ends_at": ends_at}, ip=ip, conn=conn)
        conn.commit()
    finally:
        conn.close()
    _forget()
    push()
    return aid


def end(aid: int, *, admin: str, ip: str) -> bool:
    conn = get_connection()
    try:
        r = conn.execute("SELECT ended_at FROM announcements WHERE id = ?", (aid,)).fetchone()
        if not r or r["ended_at"]:
            return False
        conn.execute("UPDATE announcements SET ended_at = ?, ended_by = ? WHERE id = ?", (A.now_iso(), admin, aid))
        A.audit(admin, "announcement_end", target_type="announcement", target_id=str(aid),
                old="live", new="ended", ip=ip, conn=conn)
        conn.commit()
    finally:
        conn.close()
    _forget()
    push()
    return True


# ── What pages get ───────────────────────────────────────────────────────────

def public() -> dict:
    """{announcements: [{id, kind, text: {en, fr, ar-TN}, ends_at}], maintenance: {...}} (cached a few seconds)."""
    global _cache
    t = time.monotonic()
    with _lock:
        if _cache and t - _cache[0] < CACHE_S:
            return _cache[1]
    try:
        anns = [{"id": a["id"], "kind": a["kind"], "ends_at": a["ends_at"],
                 "text": {"en": a["text_en"], "fr": a["text_fr"], "ar-TN": a["text_ar"]}}
                for a in live_announcements()]
        m = maintenance()
        value = {"announcements": anns, "maintenance": {"phase": m["phase"], "starts_at": m["starts_at"]}}
    except Exception:
        logger.exception("notices: could not read")
        value = {"announcements": [], "maintenance": {"phase": "off", "starts_at": None}}
    with _lock:
        _cache = (t, value)
    return value


def push() -> None:
    """Send the current notices to every connected page."""
    try:
        from ui.sockets import socketio
        socketio.emit("notices", public())
    except Exception:
        logger.exception("notices: push failed")
