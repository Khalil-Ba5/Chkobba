"""Guest identity tokens (the ``chk_id`` cookie).

A guest is recognised by a long random token the server sets in an HttpOnly
cookie. Only its SHA-256 hash is stored (table ``guest_tokens``), so a copy
of the database cannot be used to sign in as anyone. The token has 256 bits of
randomness, so a plain hash is enough (no salt or slow hash is needed).

- issue(guest_id)   -> a new raw token for that guest (one per browser);
- lookup(raw)       -> the token's row, or None when unknown or expired;
- renew_if_due(row) -> push the expiry 365 days ahead, at most once a day.

Lookups are cached in memory (cookie hash -> row) for CACHE_S, so a page that
reconnects does not wait for the database; while the database fails, an
answer up to STALE_OK_S old is used, so reconnects keep working during an
outage. Every token deletion goes through forget()/forget_guest().
"""
from __future__ import annotations

import hashlib
import logging
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

from .db import get_connection

logger = logging.getLogger(__name__)

TOKEN_BYTES = 32                    # 256 bits
LIFETIME = timedelta(days=365)
RENEW_EVERY = timedelta(days=1)
CACHE_S = 120.0                     # a cached answer is used without asking the database
STALE_OK_S = 3600.0                 # ...and up to this old while the database fails

_cache: dict[str, tuple[float, dict]] = {}     # token hash -> (when read, row)
_cache_lock = threading.Lock()


def _remember(h: str, row: dict) -> None:
    with _cache_lock:
        if len(_cache) > 50_000:
            _cache.clear()
        _cache[h] = (time.monotonic(), dict(row))


def forget(h: str | None = None) -> None:
    """Drop one cached token hash (None: all)."""
    with _cache_lock:
        if h is None:
            _cache.clear()
        else:
            _cache.pop(h, None)


def forget_guest(guest_id: str) -> None:
    """Drop every cached token of a guest (its tokens were deleted)."""
    with _cache_lock:
        for h in [h for h, (_t, r) in _cache.items() if r.get("guest_id") == guest_id]:
            _cache.pop(h, None)


def _valid(row: dict | None, now: datetime) -> dict | None:
    if not row:
        return None
    try:
        return dict(row) if datetime.fromisoformat(row["expires_at"]) > now else None
    except (TypeError, ValueError):
        return None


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
    h = hash_token(raw)
    with _cache_lock:
        hit = _cache.get(h)
    age = time.monotonic() - hit[0] if hit else None
    if hit and age < CACHE_S:
        return _valid(hit[1], now)
    try:
        conn = get_connection()
        try:
            row = conn.execute(
                "SELECT token_hash, guest_id, renewed_at, expires_at FROM guest_tokens WHERE token_hash = ?",
                (h,)).fetchone()
        finally:
            conn.close()
    except Exception:
        if hit and age < STALE_OK_S:
            logger.warning("identity lookup failed; using the answer from %.0f s ago", age)
            return _valid(hit[1], now)
        logger.exception("identity lookup failed")
        return None
    if not row:
        forget(h)
        return None
    _remember(h, dict(row))
    return _valid(dict(row), now)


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
    forget(row["token_hash"])
    return True


def revoke(raw: str | None) -> None:
    """Forget one token (the browser switched to another guest)."""
    if not _well_formed(raw):
        return
    forget(hash_token(raw))
    conn = get_connection()
    try:
        conn.execute("DELETE FROM guest_tokens WHERE token_hash = ?", (hash_token(raw),))
        conn.commit()
    finally:
        conn.close()
