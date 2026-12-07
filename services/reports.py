"""Reports: players report players; admins work through the queue.

Rules (checked here, on the server):
- reasons: offensive_name, abusive_chat, cheating, leaving, other; an
  optional text of at most 300 characters;
- at most 5 reports an hour per player, and one open report per pair
  (reporter, reported);
- made from a game (game_id), the report keeps the last chat lines of that
  game as evidence, if the reporter was at that table; it also keeps the
  name the reported player had then (for offensive names);
- the evidence is emptied 90 days after the report (purge_evidence(), run
  on the way through the queue and by every new report).
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

from models import admin as A
from models.db import get_connection

logger = logging.getLogger(__name__)

REASONS = ("offensive_name", "abusive_chat", "cheating", "leaving", "other")
TEXT_MAX = 300
PER_HOUR = 5
EVIDENCE_DAYS = 90
EVIDENCE_LINES = 20
PER_PAGE = 25
STATUSES = ("open", "resolved", "dismissed")


def _now() -> str:
    return A.now_iso()


class ReportError(ValueError):
    """code: an errors.<code> key the player's page shows."""
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _evidence(game_id: str | None, reporter: str, reported: str, reported_name: str) -> tuple[dict, str | None]:
    ev: dict = {"reported_name": reported_name}
    if not game_id:
        return ev, None
    try:
        from ui.app import app
        blob = app.game_store.get(game_id[:64])
    except Exception:
        blob = None
    if not blob:
        return ev, None
    people = {p.get("guest_id") for p in blob.get("players") or []} | {
        s.get("guest_id") for s in blob.get("seats") or [] if s}
    if reporter not in people:               # only a game the reporter was in
        return ev, None
    ev["in_game"] = reported in people
    ev["chat"] = [{"guest_id": c.get("guest_id"), "name": c.get("display_name") or "?",
                   "message": str(c.get("message", ""))[:200], "ts": c.get("ts", "")}
                  for c in (blob.get("chat") or [])[-EVIDENCE_LINES:]]
    return ev, game_id[:64]


def create(reporter: str, reported: str, reason: str, text: str = "", game_id: str | None = None) -> int:
    """Store a report; returns its id. Raises ReportError."""
    from models.guests import get_guest
    reason = reason if reason in REASONS else ""
    text = " ".join((text or "").split())
    if not reason or len(text) > TEXT_MAX:
        raise ReportError("report_invalid")
    if not reporter or reporter == reported:
        raise ReportError("report_self")
    target = get_guest(reported) if reported and len(reported) <= 64 else None
    if not target or target.get("deleted_at"):
        raise ReportError("player_not_found")
    purge_evidence()
    ev, game = _evidence(game_id, reporter, reported, target.get("display_name") or "")
    now = datetime.now(timezone.utc)
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        recent = conn.execute("SELECT COUNT(*) FROM reports WHERE reporter_id = ? AND created_at >= ?",
                              (reporter, A.now_iso(now - timedelta(hours=1)))).fetchone()[0]
        if recent >= PER_HOUR:
            conn.rollback()
            raise ReportError("report_rate_limited")
        if conn.execute("SELECT 1 FROM reports WHERE reporter_id = ? AND reported_id = ? AND status = 'open'",
                        (reporter, reported)).fetchone():
            conn.rollback()
            raise ReportError("report_already_open")
        cur = conn.execute(
            "INSERT INTO reports (reporter_id, reported_id, reason, text, game_id, evidence, evidence_until, "
            "status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?)",
            (reporter, reported, reason, text or None, game, json.dumps(ev, ensure_ascii=False),
             A.now_iso(now + timedelta(days=EVIDENCE_DAYS)), A.now_iso(now)))
        rid = cur.lastrowid
        conn.commit()
    except ReportError:
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    logger.info("[report] #%s %s -> %s (%s)", rid, reporter[:8], reported[:8], reason)
    return rid


def purge_evidence(now: str | None = None) -> int:
    """Empty the evidence of reports older than 90 days. Returns how many."""
    conn = get_connection()
    try:
        cur = conn.execute("UPDATE reports SET evidence = NULL WHERE evidence IS NOT NULL AND evidence_until < ?",
                           (now or _now(),))
        conn.commit()
        return cur.rowcount or 0
    finally:
        conn.close()


def scrub_guest(conn, guest_id: str, deleted_name: str) -> None:
    """Account deletion (inside its transaction): their report texts and
    their chat lines leave every report; their name in evidence is replaced."""
    conn.execute("UPDATE reports SET text = NULL WHERE reporter_id = ?", (guest_id,))
    rows = conn.execute("SELECT id, evidence FROM reports WHERE evidence IS NOT NULL AND (reported_id = ? "
                        "OR evidence LIKE ?)", (guest_id, f"%{guest_id}%")).fetchall()
    for r in rows:
        try:
            ev = json.loads(r["evidence"])
        except ValueError:
            continue
        ev["chat"] = [c for c in ev.get("chat") or [] if c.get("guest_id") != guest_id]
        if ev.get("reported_name") is not None and conn.execute(
                "SELECT 1 FROM reports WHERE id = ? AND reported_id = ?", (r["id"], guest_id)).fetchone():
            ev["reported_name"] = deleted_name
        conn.execute("UPDATE reports SET evidence = ? WHERE id = ?", (json.dumps(ev, ensure_ascii=False), r["id"]))


# ── Admin side ───────────────────────────────────────────────────────────────

_NAMES = ("SELECT r.*, a.display_name AS reporter_name, b.display_name AS reported_name "
          "FROM reports r LEFT JOIN guests a ON a.guest_id = r.reporter_id "
          "LEFT JOIN guests b ON b.guest_id = r.reported_id")


def queue(status: str = "open", page: int = 1, per_page: int = PER_PAGE) -> tuple[list[dict], int]:
    """Newest first. status: open, or 'closed' (resolved and dismissed)."""
    purge_evidence()
    where, args = ("r.status = 'open'", []) if status == "open" else ("r.status != 'open'", [])
    conn = get_connection()
    try:
        total = conn.execute(f"SELECT COUNT(*) FROM reports r WHERE {where}", args).fetchone()[0]
        rows = conn.execute(f"{_NAMES} WHERE {where} ORDER BY r.id DESC LIMIT ? OFFSET ?",
                            args + [per_page, max(0, page - 1) * per_page]).fetchall()
        return [dict(r) for r in rows], total
    finally:
        conn.close()


def open_count() -> int:
    conn = get_connection()
    try:
        return conn.execute("SELECT COUNT(*) FROM reports WHERE status = 'open'").fetchone()[0]
    finally:
        conn.close()


def get(report_id: int) -> dict | None:
    conn = get_connection()
    try:
        r = conn.execute(f"{_NAMES} WHERE r.id = ?", (report_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["others_open"] = conn.execute(
            "SELECT COUNT(*) FROM reports WHERE reported_id = ? AND status = 'open' AND id != ?",
            (d["reported_id"], report_id)).fetchone()[0]
    finally:
        conn.close()
    try:
        d["evidence"] = json.loads(d["evidence"]) if d["evidence"] else None
    except ValueError:
        d["evidence"] = None
    return d


ACTIONS = ("dismiss", "none", "reset_name", "mute", "ban")


def close(report_id: int, *, action: str, note: str, admin: str, ip: str) -> bool:
    """Mark a report resolved (or dismissed) with the admin's note. The
    action itself (ban, mute, name reset) is done by the caller first."""
    status = "dismissed" if action == "dismiss" else "resolved"
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        r = conn.execute("SELECT status, reported_id FROM reports WHERE id = ?", (report_id,)).fetchone()
        if not r or r["status"] != "open":
            conn.rollback()
            return False
        conn.execute("UPDATE reports SET status = ?, resolved_at = ?, resolved_by = ?, resolution = ?, action = ? "
                     "WHERE id = ?", (status, _now(), admin, note, action, report_id))
        A.audit(admin, "report_" + status, target_type="report", target_id=str(report_id), reason=note,
                old="open", new={"status": status, "action": action, "player": r["reported_id"]}, ip=ip, conn=conn)
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
