"""Feedback and bug reports from players ("Feedback / Report a bug").

Each entry: the player's type (bug / idea / other), message (1-1000
characters), an optional e-mail, and what the page attached by itself: page
path, browser, screen size, language, app version and current game id.
Admins see them under Feedback (new / done). Deleting an account removes the
e-mail and the message (services/moderation.delete_account).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from models.db import get_connection

KINDS = ("bug", "idea", "other")
MAX_MESSAGE = 1000
PER_PAGE = 25
_EMAIL = re.compile(r"^[^@\s<>]{1,64}@[^@\s<>]{1,190}\.[A-Za-z]{2,24}$")
_GAME_PATH = re.compile(r"^/(?:play|t)/([A-Za-z0-9_-]{4,64})")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _short(v, n: int) -> str:
    return " ".join(str(v or "").split())[:n]


def validate(data: dict) -> tuple[dict | None, str | None]:
    """The entry to store, or the error code."""
    kind = str(data.get("kind") or "")
    if kind not in KINDS:
        return None, "feedback_kind"
    message = str(data.get("message") or "").strip()
    if not message:
        return None, "feedback_empty"
    if len(message) > MAX_MESSAGE:
        return None, "feedback_too_long"
    email = str(data.get("email") or "").strip()
    if email and not _EMAIL.match(email):
        return None, "feedback_email"
    page = _short(data.get("page"), 200).split("?")[0].split("#")[0]
    return {"kind": kind, "message": message, "email": email or None, "page": page or None,
            "screen": _short(data.get("screen"), 40) or None, "lang": _short(data.get("lang"), 12) or None}, None


def version_line(page_version: object) -> str:
    """The server's version ("a1b2c3d · 2026-12-10"), and the page's when it
    differs (a tab opened before a deploy): "a1b2c3d · 2026-12-10 (page 9f8e7d6)"."""
    from services.version import info, label
    page = str(page_version or "").strip()[:12]
    line = label()
    if re.fullmatch(r"[0-9a-f]{4,12}", page) and page[:7] != info()["hash"]:
        line += f" (page {page[:7]})"
    return line


def game_id_from(page: str | None, session_ids: list[str]) -> str | None:
    """The game the player is in: from the page (/play/<id>, /t/<id>) or the session."""
    m = _GAME_PATH.match(page or "")
    if m:
        return m.group(1)
    return next((s for s in session_ids if s), None)


def add(guest_id: str | None, entry: dict, *, browser: str, version: str, game_id: str | None) -> int:
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO feedback (created_at, guest_id, kind, message, email, page, browser, screen, lang, "
            "app_version, game_id, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new')",
            (_now(), guest_id or None, entry["kind"], entry["message"], entry["email"], entry["page"],
             _short(browser, 300) or None, entry["screen"], entry["lang"], _short(version, 40),
             _short(game_id, 64) or None))
        fid = conn.execute("SELECT MAX(id) FROM feedback").fetchone()[0]
        conn.commit()
        return int(fid)
    finally:
        conn.close()


def _row(r) -> dict:
    return dict(r)


def queue(status: str = "new", page: int = 1, per_page: int = PER_PAGE) -> tuple[list[dict], int]:
    status = "done" if status == "done" else "new"
    conn = get_connection()
    try:
        total = conn.execute("SELECT COUNT(*) FROM feedback WHERE status = ?", (status,)).fetchone()[0]
        rows = conn.execute(
            "SELECT f.*, g.display_name AS player_name FROM feedback f LEFT JOIN guests g ON g.guest_id = f.guest_id "
            "WHERE f.status = ? ORDER BY f.id DESC LIMIT ? OFFSET ?",
            (status, per_page, (page - 1) * per_page)).fetchall()
        return [_row(r) for r in rows], int(total)
    finally:
        conn.close()


def get(fid: int) -> dict | None:
    conn = get_connection()
    try:
        r = conn.execute("SELECT f.*, g.display_name AS player_name FROM feedback f "
                         "LEFT JOIN guests g ON g.guest_id = f.guest_id WHERE f.id = ?", (fid,)).fetchone()
        return _row(r) if r else None
    finally:
        conn.close()


def set_status(fid: int, status: str, admin: str) -> bool:
    if status not in ("new", "done"):
        return False
    conn = get_connection()
    try:
        cur = conn.execute("UPDATE feedback SET status = ?, done_by = ?, done_at = ? WHERE id = ?",
                           (status, admin if status == "done" else None, _now() if status == "done" else None, fid))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def new_count() -> int:
    conn = get_connection()
    try:
        return int(conn.execute("SELECT COUNT(*) FROM feedback WHERE status = 'new'").fetchone()[0])
    finally:
        conn.close()


def forget_guest(conn, guest_id: str) -> None:
    """Account deletion: the e-mail and the message go; the rest (type, page,
    browser, version) stays, without the player."""
    conn.execute("UPDATE feedback SET email = NULL, message = '[deleted]', guest_id = NULL WHERE guest_id = ?",
                 (guest_id,))
