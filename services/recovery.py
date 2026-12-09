"""Recovery codes: a way to sign in with no Google or Facebook (docs/ACCOUNTS.md).

A code looks like K7Q2-M4P9-XR3T: 12 characters from 31 that cannot be
confused (no 0/O, 1/I/L), about 59 bits. One per player; a new one replaces
the old (which stops working at once).

Stored twice, never in clear:
- code_hash: HMAC-SHA256 of the code, to find the player when it is typed;
- code_enc: the code encrypted (HMAC-SHA256 in counter mode + an HMAC tag),
  so the player can see it again after a confirmation.
Both use RECOVERY_CODE_KEY (or SECRET_KEY when it is not set). Changing that
key makes every code stop working: set it once (docs/ACCOUNTS.md).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import secrets
from datetime import datetime, timezone

from models.db import get_connection

logger = logging.getLogger(__name__)

ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
LENGTH = 12


def _key() -> bytes:
    k = (os.environ.get("RECOVERY_CODE_KEY") or os.environ.get("SECRET_KEY") or "").strip()
    if not k:
        if os.environ.get("RENDER"):
            raise RuntimeError("RECOVERY_CODE_KEY or SECRET_KEY must be set")
        k = "chkobba-dev-recovery-key"            # local runs and tests only
    return k.encode()


def _sub(label: str) -> bytes:
    return hmac.new(_key(), label.encode(), hashlib.sha256).digest()


def new_code() -> str:
    raw = "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))
    return f"{raw[0:4]}-{raw[4:8]}-{raw[8:12]}"


def normalize(code: str | None) -> str | None:
    """"k7q2 m4p9-xr3t" → "K7Q2M4P9XR3T"; None when it cannot be a code."""
    s = "".join(c for c in (code or "").upper() if c.isalnum())
    return s if len(s) == LENGTH and all(c in ALPHABET for c in s) else None


def pretty(norm: str) -> str:
    return f"{norm[0:4]}-{norm[4:8]}-{norm[8:12]}"


def code_hash(norm: str) -> str:
    return hmac.new(_sub("lookup"), norm.encode(), hashlib.sha256).hexdigest()


def _stream(nonce: bytes, n: int) -> bytes:
    k, out, i = _sub("encrypt"), b"", 0
    while len(out) < n:
        out += hmac.new(k, nonce + i.to_bytes(4, "big"), hashlib.sha256).digest()
        i += 1
    return out[:n]


def encrypt(norm: str) -> str:
    nonce = secrets.token_bytes(16)
    ct = bytes(a ^ b for a, b in zip(norm.encode(), _stream(nonce, len(norm))))
    tag = hmac.new(_sub("mac"), nonce + ct, hashlib.sha256).digest()[:16]
    return base64.urlsafe_b64encode(nonce + ct + tag).decode()


def decrypt(blob: str) -> str | None:
    try:
        raw = base64.urlsafe_b64decode(blob.encode())
    except (ValueError, AttributeError):
        return None
    nonce, ct, tag = raw[:16], raw[16:-16], raw[-16:]
    if len(nonce) != 16 or not ct or not hmac.compare_digest(
            tag, hmac.new(_sub("mac"), nonce + ct, hashlib.sha256).digest()[:16]):
        return None
    return bytes(a ^ b for a, b in zip(ct, _stream(nonce, len(ct)))).decode()


def has_code(guest_id: str) -> bool:
    conn = get_connection()
    try:
        return conn.execute("SELECT 1 FROM recovery_codes WHERE guest_id = ?", (guest_id,)).fetchone() is not None
    finally:
        conn.close()


def create(guest_id: str) -> str:
    """A new code for *guest_id* (the old one, if any, stops working). Shown once."""
    from models import admin as A
    code = new_code()
    norm = normalize(code)
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        had = conn.execute("SELECT 1 FROM recovery_codes WHERE guest_id = ?", (guest_id,)).fetchone() is not None
        conn.execute("DELETE FROM recovery_codes WHERE guest_id = ?", (guest_id,))
        conn.execute("INSERT INTO recovery_codes (guest_id, code_hash, code_enc, created_at) VALUES (?, ?, ?, ?)",
                     (guest_id, code_hash(norm), encrypt(norm), datetime.now(timezone.utc).isoformat()))
        A.audit("player", "recovery_code_renew" if had else "recovery_code_new", target_type="player",
                target_id=guest_id, conn=conn)
        from services.accounts import grant_founder
        grant_founder(conn, guest_id)                   # saving progress: the reward, once
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return code


def reveal(guest_id: str) -> str | None:
    """The current code again (after the player confirmed)."""
    conn = get_connection()
    try:
        row = conn.execute("SELECT code_enc FROM recovery_codes WHERE guest_id = ?", (guest_id,)).fetchone()
    finally:
        conn.close()
    norm = decrypt(row["code_enc"]) if row else None
    if norm:
        from models import admin as A
        A.audit("player", "recovery_code_shown", target_type="player", target_id=guest_id)
    return pretty(norm) if norm else None


def find(code: str) -> str | None:
    """The player this code belongs to (not a deleted one), or None."""
    norm = normalize(code)
    if not norm:
        return None
    conn = get_connection()
    try:
        row = conn.execute("SELECT r.guest_id FROM recovery_codes r JOIN guests g ON g.guest_id = r.guest_id "
                           "WHERE r.code_hash = ? AND g.deleted_at IS NULL", (code_hash(norm),)).fetchone()
    finally:
        conn.close()
    return row["guest_id"] if row else None
