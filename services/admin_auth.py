"""Admin sign-in: the owner account from the environment, sessions, lockout
and permissions.

The owner is defined by three environment variables, so it survives any
database reset:

    ADMIN_USERNAME        the login name
    ADMIN_PASSWORD_HASH   an argon2id hash (tools/admin_setup.py prints one)
    ADMIN_TOTP_SECRET     the base32 TOTP secret (same script)

If one of them is missing or unusable, the admin area does not exist: every
/admin URL answers 404 (enabled() is False).

Sign-in takes two steps, password then TOTP code, but says nothing until the
end: a wrong password still leads to the code page, and any failure gives the
same "Invalid login". Five failures in 15 minutes for one IP or one username
lock that IP / username for the rest of the window. Every attempt goes to the
audit log (with the IP; that is the only place admin IPs are kept), which is
also what the lockout counts.

Sessions live in the admin_sessions table, found by the SHA-256 of a random
cookie value (chk_admin, HttpOnly, SameSite=Strict, Secure in production,
path /admin, separate from the players' cookies). They end after 30 minutes
without a request, 8 hours after sign-in, or at logout. Each carries a role
and a CSRF token; permissions are checked per action (can()).
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone

from models import admin as A
from models.db import get_connection
from services import totp

logger = logging.getLogger(__name__)

IDLE = timedelta(minutes=30)
MAX_AGE = timedelta(hours=8)
PENDING_MAX_AGE = timedelta(minutes=5)
LOCK_WINDOW_MIN = 15
LOCK_AFTER = 5

# What each role may do. The owner may do everything; a moderator (not
# created yet) would get the day-to-day moderation actions only.
PERMISSIONS: dict[str, set[str]] = {
    "owner": {"*"},
    "moderator": {
        "dashboard.view", "audit.view", "players.view", "players.rename", "players.mute",
        "players.ban", "games.view", "games.end", "reports.view", "reports.resolve",
        "feedback.view", "feedback.manage", "leaderboard.view", "leaderboard.exclude", "connection.view",
    },
}


def can(role: str | None, perm: str) -> bool:
    allowed = PERMISSIONS.get(role or "", set())
    return "*" in allowed or perm in allowed


# ── Configuration ────────────────────────────────────────────────────────────

def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def config() -> dict | None:
    """The owner account, or None when the admin area is off."""
    user, pw_hash, secret = _env("ADMIN_USERNAME"), _env("ADMIN_PASSWORD_HASH"), _env("ADMIN_TOTP_SECRET")
    if not (user and pw_hash and secret):
        return None
    if not pw_hash.startswith("$argon2") or not totp.valid_secret(secret):
        logger.error("admin area off: ADMIN_PASSWORD_HASH must be an argon2 hash and "
                     "ADMIN_TOTP_SECRET a base32 secret (tools/admin_setup.py)")
        return None
    return {"username": user, "password_hash": pw_hash, "totp_secret": secret, "role": "owner"}


def enabled() -> bool:
    return config() is not None


# ── Password ─────────────────────────────────────────────────────────────────

def _hasher():
    from argon2 import PasswordHasher
    return PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher().hash(password)


_DUMMY_HASH: str | None = None


def _dummy_hash() -> str:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_urlsafe(16))
    return _DUMMY_HASH


def check_password(cfg: dict, username: str, password: str) -> bool:
    """Name and password, taking the same time whether the name is right or not."""
    from argon2.exceptions import Argon2Error, InvalidHashError
    name_ok = hmac.compare_digest((username or "").encode("utf-8"), cfg["username"].encode("utf-8"))
    target = cfg["password_hash"] if name_ok else _dummy_hash()
    try:
        pw_ok = _hasher().verify(target, password or "")
    except (Argon2Error, InvalidHashError):
        pw_ok = False
    return bool(name_ok and pw_ok)


# ── TOTP (each code works once) ──────────────────────────────────────────────

def check_totp(cfg: dict, code: str, now: float | None = None) -> bool:
    st = totp.match(cfg["totp_secret"], code, now)
    if st is None:
        return False
    last = A.get_setting("admin.totp_last_step", 0) or 0
    if st <= int(last):
        return False                          # this code (or an older one) was already used
    A.set_setting("admin.totp_last_step", st, by="login")
    return True


# ── Lockout ──────────────────────────────────────────────────────────────────

def locked(ip: str, username: str) -> bool:
    return (A.recent_login_failures(ip=ip, minutes=LOCK_WINDOW_MIN) >= LOCK_AFTER
            or A.recent_login_failures(username=(username or "")[:64], minutes=LOCK_WINDOW_MIN) >= LOCK_AFTER)


# ── Sessions ─────────────────────────────────────────────────────────────────

def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(s: str) -> datetime:
    return datetime.fromisoformat(s)


def start_pending(username: str, password_ok: bool, role: str = "owner") -> str:
    """After the password step (right or wrong): a short-lived pending login."""
    raw = secrets.token_urlsafe(32)
    now = A.now_iso()
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO admin_sessions (token_hash, username, role, stage, password_ok, csrf, created_at, "
            "last_seen_at) VALUES (?, ?, ?, 'pending', ?, ?, ?, ?)",
            (_hash(raw), (username or "")[:64], role, int(password_ok), secrets.token_urlsafe(32), now, now))
        conn.commit()
    finally:
        conn.close()
    return raw


def _row(raw: str | None) -> dict | None:
    if not raw or not 20 <= len(raw) <= 128 or not raw.isascii():
        return None
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM admin_sessions WHERE token_hash = ?", (_hash(raw),)).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def pending(raw: str | None) -> dict | None:
    row = _row(raw)
    if not row or row["stage"] != "pending":
        return None
    if _now() - _parse(row["created_at"]) > PENDING_MAX_AGE:
        end(raw)
        return None
    return row


def activate(raw_pending: str) -> str:
    """The code was right: the pending login becomes a session (a new cookie value)."""
    row = _row(raw_pending)
    end(raw_pending)
    raw = secrets.token_urlsafe(32)
    now = A.now_iso()
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO admin_sessions (token_hash, username, role, stage, password_ok, csrf, created_at, "
            "last_seen_at) VALUES (?, ?, ?, 'active', 1, ?, ?, ?)",
            (_hash(raw), row["username"], row["role"], secrets.token_urlsafe(32), now, now))
        conn.commit()
    finally:
        conn.close()
    return raw


def session(raw: str | None, *, touch: bool = True, now: datetime | None = None) -> dict | None:
    """The live admin session for this cookie, or None (unknown, idle 30 min,
    older than 8 h). A live one has its idle clock reset."""
    row = _row(raw)
    if not row or row["stage"] != "active":
        return None
    now = now or _now()
    if now - _parse(row["last_seen_at"]) > IDLE or now - _parse(row["created_at"]) > MAX_AGE:
        end(raw)
        return None
    cfg = config()
    if not cfg or row["username"] != cfg["username"]:
        end(raw)                              # the owner account changed: old sessions end
        return None
    if touch:
        conn = get_connection()
        try:
            conn.execute("UPDATE admin_sessions SET last_seen_at = ? WHERE token_hash = ?",
                         (A.now_iso(now), row["token_hash"]))
            conn.commit()
        finally:
            conn.close()
    return row


def end(raw: str | None) -> None:
    if not raw:
        return
    conn = get_connection()
    try:
        conn.execute("DELETE FROM admin_sessions WHERE token_hash = ?", (_hash(raw),))
        # Old rows of anyone: expired pending logins and sessions.
        conn.execute("DELETE FROM admin_sessions WHERE created_at < ?", (A.now_iso(_now() - MAX_AGE),))
        conn.commit()
    finally:
        conn.close()
