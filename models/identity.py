"""Guest identity tokens (the ``chk_id`` cookie).

A guest is recognised by a long random token the server sets in an HttpOnly
cookie. Only its SHA-256 hash is stored (table ``guest_tokens``), so a copy
of the database cannot be used to sign in as anyone. The token has 256 bits of
randomness, so a plain hash is enough (no salt or slow hash is needed).

- issue(guest_id)   -> a new raw token for that guest (one per browser);
- lookup(raw)       -> the token's row, or None when unknown or expired;
- renew_if_due(row) -> push the expiry 365 days ahead, at most once a day.
"""
from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

from .db import get_connection

logger = logging.getLogger(__name__)

TOKEN_BYTES = 32                    # 256 bits
LIFETIME = timedelta(days=365)
RENEW_EVERY = timedelta(days=1)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _well_formed(raw: str | None) -> bool:
    # token_urlsafe(32) gives 43 characters; refuse anything far off before hashing.
    return bool(raw) and 20 <= len(raw) <= 128 and raw.isascii()


def issue(guest_id: str, *, now: datetime | None = None) -> str:
    """Create a token for *guest_id*; return the raw value (to put in the cookie)."""
    now = now or _now()
    raw = new_token()
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO guest_tokens (token_hash, guest_id, created_at, renewed_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (hash_token(raw), guest_id, now.isoformat(), now.isoformat(), (now + LIFETIME).isoformat()))
        conn.commit()
    finally:
        conn.close()
    return raw


def lookup(raw: str | None, *, now: datetime | None = None) -> dict | None:
    """The token's row ({token_hash, guest_id, renewed_at, expires_at}), or None."""
    if not _well_formed(raw):
        return None
    now = now or _now()
    try:
        conn = get_connection()
        try:
            row = conn.execute(
                "SELECT token_hash, guest_id, renewed_at, expires_at FROM guest_tokens WHERE token_hash = ?",
                (hash_token(raw),)).fetchone()
        finally:
            conn.close()
    except Exception:
        logger.exception("identity lookup failed")
        return None
    if not row:
        return None
    try:
        if datetime.fromisoformat(row["expires_at"]) <= now:
            return None
    except ValueError:
        return None
    return dict(row)


def renew_if_due(row: dict, *, now: datetime | None = None) -> bool:
    """Sliding expiry: extend the token when it was last renewed a day ago or more."""
    now = now or _now()
    try:
        if now - datetime.fromisoformat(row["renewed_at"]) < RENEW_EVERY:
            return False
    except ValueError:
        pass
    conn = get_connection()
    try:
        conn.execute("UPDATE guest_tokens SET renewed_at = ?, expires_at = ? WHERE token_hash = ?",
                     (now.isoformat(), (now + LIFETIME).isoformat(), row["token_hash"]))
        conn.commit()
    finally:
        conn.close()
    return True


def revoke(raw: str | None) -> None:
    """Forget one token (the browser switched to another guest)."""
    if not _well_formed(raw):
        return
    conn = get_connection()
    try:
        conn.execute("DELETE FROM guest_tokens WHERE token_hash = ?", (hash_token(raw),))
        conn.commit()
    finally:
        conn.close()
