"""Bans, mutes, name resets, test accounts and account deletion.

What a sanction stops (checked on the server, HTTP and sockets):
- ban:  online play (matchmaking, rooms, friend invites, moves and actions
        in online games), free chat and quick reactions. Games against bots
        stay open.
- mute: free chat only; quick reactions still work.

Every change here is written with its audit entry in one transaction.
blocked(guest_id, what) is called on every guarded request and socket
event; its answers are cached for a few seconds per process, and the cache
of a player is cleared when one of their sanctions changes here.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timezone

from models import admin as A
from models.db import get_connection

logger = logging.getLogger(__name__)

CATEGORIES = ("offensive_name", "abusive_chat", "cheating", "leaving", "other")
DELETED_NAME = "Deleted player"
CACHE_S = 5.0

_cache_lock = threading.Lock()
_cache: dict[str, tuple[float, dict]] = {}       # guest_id -> (time, {kind: sanction|None})


def _now() -> str:
    return A.now_iso()


def _forget(guest_id: str) -> None:
    with _cache_lock:
        _cache.pop(guest_id, None)


# ── Reading ──────────────────────────────────────────────────────────────────

def _active(conn, guest_id: str, kind: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM sanctions WHERE guest_id = ? AND kind = ? AND lifted_at IS NULL "
        "AND starts_at <= ? AND (ends_at IS NULL OR ends_at > ?) ORDER BY ends_at IS NULL DESC, ends_at DESC LIMIT 1",
        (guest_id, kind, _now(), _now())).fetchone()
    return dict(row) if row else None


_refreshing: set[str] = set()


def active(guest_id: str | None) -> dict:
    """{'ban': sanction or None, 'mute': sanction or None}.

    Checked on every move, so it never waits for the database once a player
    has an answer: an answer older than CACHE_S is used as it is and read
    again in the background (a sanction given by the admin clears the cache,
    so it applies at once)."""
    if not guest_id or guest_id in ("bot", "unknown"):
        return {"ban": None, "mute": None}
    t = time.monotonic()
    with _cache_lock:
        hit = _cache.get(guest_id)
        if hit and t - hit[0] < CACHE_S:
            return hit[1]
        if hit and guest_id not in _refreshing:
            _refreshing.add(guest_id)
            threading.Thread(target=_refresh, args=(guest_id,), daemon=True).start()
        if hit:
            return hit[1]
    return _read(guest_id, t)


def _refresh(guest_id: str) -> None:
    try:
        _read(guest_id, time.monotonic())
    finally:
        with _cache_lock:
            _refreshing.discard(guest_id)


def _read(guest_id: str, t: float) -> dict:
    try:
        conn = get_connection()
        try:
            out = {"ban": _active(conn, guest_id, "ban"), "mute": _active(conn, guest_id, "mute")}
        finally:
            conn.close()
    except Exception:
        # The database is down: keep the last answer (a game goes on; a sanction
        # given meanwhile applies as soon as it answers again).
        logger.warning("moderation: could not read sanctions; using the last known answer")
        with _cache_lock:
            hit = _cache.get(guest_id)
        return hit[1] if hit else {"ban": None, "mute": None}
    with _cache_lock:
        if len(_cache) > 20_000:
            _cache.clear()
        _cache[guest_id] = (t, out)
    return out


def public(s: dict | None) -> dict | None:
    """What the player is told: the kind, the reason category and the end (no admin note)."""
    if not s:
        return None
    return {"kind": s["kind"], "category": s["category"], "ends_at": s["ends_at"]}


def blocked(guest_id: str | None, what: str) -> dict | None:
    """The sanction that forbids *what* ('play', 'chat' or 'react'), or None."""
    a = active(guest_id)
    if a["ban"]:
        return a["ban"]
    if what == "chat" and a["mute"]:
        return a["mute"]
    return None


def history(guest_id: str) -> list[dict]:
    conn = get_connection()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM sanctions WHERE guest_id = ? ORDER BY id DESC", (guest_id,))]
    finally:
        conn.close()


def name_history(guest_id: str) -> list[dict]:
    conn = get_connection()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM name_history WHERE guest_id = ? ORDER BY id DESC", (guest_id,))]
    finally:
        conn.close()


def record_name_change(guest_id: str, old: str | None, new: str, by_admin: str | None = None, conn=None) -> None:
    if old == new:
        return
    own = conn is None
    c = conn or get_connection()
    try:
        c.execute("INSERT INTO name_history (guest_id, old_name, new_name, changed_by, changed_at) "
                  "VALUES (?, ?, ?, ?, ?)", (guest_id, old, new, by_admin, _now()))
        if own:
            c.commit()
    finally:
        if own:
            c.close()


# ── Changing (each with its audit entry) ─────────────────────────────────────

def _guest(conn, guest_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM guests WHERE guest_id = ?", (guest_id,)).fetchone()
    return dict(row) if row else None


def sanction(guest_id: str, kind: str, *, category: str, reason: str, ends_at: str | None,
             admin: str, ip: str) -> dict:
    """Ban or mute (ends_at None: permanent). Replaces an active one of the same kind."""
    if kind not in ("ban", "mute") or category not in CATEGORIES:
        raise ValueError("bad sanction")
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        old = _active(conn, guest_id, kind)
        if old:
            conn.execute("UPDATE sanctions SET lifted_at = ?, lifted_by = ?, lift_reason = ? WHERE id = ?",
                         (_now(), admin, "replaced", old["id"]))
        now = _now()
        cur = conn.execute(
            "INSERT INTO sanctions (guest_id, kind, category, reason, starts_at, ends_at, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (guest_id, kind, category, reason, now, ends_at, admin, now))
        new = {"id": cur.lastrowid, "kind": kind, "category": category, "ends_at": ends_at}
        A.audit(admin, kind, target_type="player", target_id=guest_id, reason=reason,
                old=public(old) if old else None, new={"category": category, "ends_at": ends_at or "permanent"},
                ip=ip, conn=conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    _forget(guest_id)
    if kind == "ban":
        # Banned during a game: the 1v1 ends (forfeit), a bot takes the 2v2 seat.
        try:
            from services.admin_games import end_for_ban
            end_for_ban(guest_id, admin=admin, ip=ip)
        except Exception:
            logger.exception("ban: could not stop the live games of %.8s", guest_id)
    return new


def lift(guest_id: str, kind: str, *, reason: str, admin: str, ip: str) -> bool:
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        old = _active(conn, guest_id, kind)
        if not old:
            conn.rollback()
            return False
        conn.execute("UPDATE sanctions SET lifted_at = ?, lifted_by = ?, lift_reason = ? WHERE id = ?",
                     (_now(), admin, reason, old["id"]))
        A.audit(admin, "un" + kind, target_type="player", target_id=guest_id, reason=reason,
                old=public(old), new=None, ip=ip, conn=conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    _forget(guest_id)
    return True


def reset_name(guest_id: str, *, reason: str, admin: str, ip: str) -> str | None:
    """Back to a new random "#1234" and the neutral picture. Returns the new name."""
    from services.avatars import DEFAULT_PLAYER_AVATAR_KEY
    from services.names import random_guest_name
    new = random_guest_name()
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        g = _guest(conn, guest_id)
        if not g:
            conn.rollback()
            return None
        conn.execute("UPDATE guests SET display_name = ?, avatar_key = ?, avatar_chosen = 0, gender = 'neutral' "
                     "WHERE guest_id = ?",
                     (new, DEFAULT_PLAYER_AVATAR_KEY, guest_id))
        conn.execute("DELETE FROM player_photos WHERE guest_id = ?", (guest_id,))   # a provider photo goes too
        record_name_change(guest_id, g["display_name"], new, by_admin=admin, conn=conn)
        A.audit(admin, "reset_name", target_type="player", target_id=guest_id, reason=reason,
                old={"name": g["display_name"], "avatar": g.get("avatar_key")},
                new={"name": new, "avatar": DEFAULT_PLAYER_AVATAR_KEY}, ip=ip, conn=conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return new


def set_test(guest_id: str, on: bool, *, reason: str | None, admin: str, ip: str) -> bool:
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        g = _guest(conn, guest_id)
        if not g:
            conn.rollback()
            return False
        conn.execute("UPDATE guests SET is_test = ? WHERE guest_id = ?", (int(on), guest_id))
        A.audit(admin, "test_account", target_type="player", target_id=guest_id, reason=reason,
                old=bool(g.get("is_test")), new=bool(on), ip=ip, conn=conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return True


def delete_account(guest_id: str, *, reason: str, admin: str, ip: str) -> bool:
    """GDPR erasure. Removes the name, picture, language, identity tokens,
    friends, name history and chat lines; keeps the game results, under
    "Deleted player", so everyone else's history and totals stay right.

    Kept: the random guest id (it identifies nobody once the rest is gone),
    the player's own results and totals (anonymous), sanctions and reports
    (moderation records; their chat lines and report texts are removed from
    them), and the audit log (append-only).
    """
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        g = _guest(conn, guest_id)
        if not g or g.get("deleted_at"):
            conn.rollback()
            return False
        old_names = {g["display_name"]} | {r[0] for r in conn.execute(
            "SELECT old_name FROM name_history WHERE guest_id = ? AND old_name IS NOT NULL", (guest_id,))} | {
            r[0] for r in conn.execute("SELECT new_name FROM name_history WHERE guest_id = ?", (guest_id,))}
        conn.execute("UPDATE guests SET display_name = ?, avatar_key = NULL, locale = NULL, gender = 'neutral', "
                     "city = NULL, city_changed_at = NULL, "
                     "deleted_at = ?, last_seen_at = NULL WHERE guest_id = ?", (DELETED_NAME, _now(), guest_id))
        conn.execute("DELETE FROM guest_tokens WHERE guest_id = ?", (guest_id,))
        from models import identity
        identity.forget_guest(guest_id)
        from services.player_numbers import retire
        retire(conn, guest_id)                         # the number stops working, never reused
        conn.execute("DELETE FROM guest_friends WHERE guest_id = ? OR friend_guest_id = ?", (guest_id, guest_id))
        conn.execute("DELETE FROM guest_friend_requests WHERE from_guest_id = ? OR to_guest_id = ?", (guest_id, guest_id))
        conn.execute("DELETE FROM player_blocks WHERE blocker_id = ? OR blocked_id = ?", (guest_id, guest_id))
        conn.execute("DELETE FROM name_history WHERE guest_id = ?", (guest_id,))
        conn.execute("DELETE FROM player_activity WHERE guest_id = ?", (guest_id,))
        conn.execute("DELETE FROM player_sessions WHERE guest_id = ?", (guest_id,))
        conn.execute("DELETE FROM player_prefs WHERE guest_id = ?", (guest_id,))  # settings, save-card counts
        conn.execute("DELETE FROM daily_claims WHERE guest_id = ?", (guest_id,))  # daily-reward days
        from services import missions
        missions.forget(conn, guest_id)                 # daily missions and weekly chests
        from services.feedback import forget_guest
        forget_guest(conn, guest_id)
        from services.accounts import forget as forget_account
        forget_account(conn, guest_id)                  # sign-in methods, recovery code, photo
        conn.execute("UPDATE accounts SET display_name = ? WHERE guest_id = ?", (DELETED_NAME, guest_id))
        # Other players' history: the deleted player's name becomes "Deleted player".
        keys = [r[0] for r in conn.execute("SELECT match_key FROM player_matches WHERE guest_id = ?", (guest_id,))]
        for key in keys:
            for row in conn.execute("SELECT id, opponents FROM player_matches WHERE match_key = ? AND guest_id != ?",
                                    (key, guest_id)).fetchall():
                try:
                    opp = json.loads(row["opponents"] or "[]")
                except ValueError:
                    continue
                fixed = [DELETED_NAME if o in old_names else o for o in opp]
                if fixed != opp:
                    conn.execute("UPDATE player_matches SET opponents = ? WHERE id = ?", (json.dumps(fixed), row["id"]))
        for row in conn.execute("SELECT id, players_json FROM mp_matches WHERE players_json LIKE ?",
                                (f"%{guest_id}%",)).fetchall():
            players = json.loads(row["players_json"] or "[]")
            for p in players:
                if p.get("guest_id") == guest_id:
                    p["display_name"] = DELETED_NAME
            conn.execute("UPDATE mp_matches SET players_json = ? WHERE id = ?", (json.dumps(players), row["id"]))
        from services.reports import scrub_guest
        scrub_guest(conn, guest_id, DELETED_NAME)
        A.audit(admin, "delete_account", target_type="player", target_id=guest_id, reason=reason,
                old={"name": g["display_name"]}, new={"name": DELETED_NAME}, ip=ip, conn=conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    _scrub_live_rooms(guest_id)
    _forget(guest_id)
    from services import activity
    activity.forget(guest_id)
    return True


def _scrub_live_rooms(guest_id: str) -> None:
    """Live rooms: their chat lines go, their seat shows "Deleted player"."""
    try:
        from ui.app import app
        store = app.game_store
        for rid in store.list_active():
            with store.room_lock(rid):
                blob = store.get(rid)
                if not blob:
                    continue
                changed = False
                chat = blob.get("chat") or []
                kept = [m for m in chat if m.get("guest_id") != guest_id]
                if len(kept) != len(chat):
                    blob["chat"] = kept
                    changed = True
                for p in blob.get("players") or []:
                    if p.get("guest_id") == guest_id:
                        p["display_name"] = DELETED_NAME
                        changed = True
                for s in blob.get("seats") or []:
                    if s and s.get("guest_id") == guest_id:
                        s["name"] = DELETED_NAME
                        changed = True
                if changed:
                    store.set(rid, blob)
    except Exception:
        logger.exception("moderation: could not scrub live rooms")


# ── The admin's view of a player ─────────────────────────────────────────────

def parse_end(value: str | None, permanent: bool) -> str | None:
    """A form's end date (YYYY-MM-DD or YYYY-MM-DDTHH:MM, UTC) as ISO, or None for permanent.
    Raises ValueError for a date that is missing, unreadable or in the past."""
    if permanent:
        return None
    v = (value or "").strip()
    if not v:
        raise ValueError("no end date")
    dt = datetime.fromisoformat(v if "T" in v else v + "T00:00")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    if dt <= datetime.now(timezone.utc):
        raise ValueError("end date in the past")
    return A.now_iso(dt)
