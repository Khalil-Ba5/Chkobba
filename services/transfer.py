"""One-time transfer codes: Safari → the iPhone home-screen app (REPORT.md "PWA").

A home-screen app on iPhone starts with its own cookies, not Safari's: it
would open as a new guest. Before installing, the iPhone guide makes a code
here; the installed app's first start asks for it, and the code's guest is
signed in there through the usual sign-in (ui/accounts.sign_in: a guest with
progress is asked keep-or-merge, nothing is lost).

- 6 digits, valid 15 minutes, used once; one live code per player (a new
  one replaces the old).
- Stored as an HMAC with the server's key (services/recovery._sub), never in
  clear: a copy of the database cannot be turned back into codes.
- Rate limits in ui/pwa.py: a few new codes per player per hour; typing is
  limited per IP and for everyone together (10^6 codes: guessing is hopeless).
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from models.db import get_connection

DIGITS = 6
TTL = timedelta(minutes=15)
KEEP_USED = timedelta(days=1)          # used / expired rows are removed after this


def _now() -> datetime:
    return datetime.now(timezone.utc)


def normalize(code: str | None) -> str | None:
    """"123 456" / "123-456" → "123456"; None when it cannot be a code."""
    s = "".join(c for c in str(code or "") if not c.isspace() and c != "-")
    return s if len(s) == DIGITS and s.isascii() and s.isdigit() else None


def code_hash(norm: str) -> str:
    from services.recovery import _sub
    return hmac.new(_sub("transfer"), norm.encode(), hashlib.sha256).hexdigest()


def create(guest_id: str, now: datetime | None = None) -> tuple[str, datetime]:
    """A new code for *guest_id* (its earlier live code stops working)."""
    now = now or _now()
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM transfer_codes WHERE guest_id = ? OR expires_at < ?",
                     (guest_id, (now - KEEP_USED).isoformat()))
        for _ in range(20):
            code = f"{secrets.randbelow(10 ** DIGITS):0{DIGITS}d}"
            h = code_hash(code)
            if not conn.execute("SELECT 1 FROM transfer_codes WHERE code_hash = ?", (h,)).fetchone():
                break
        else:                                            # 20 collisions in a row: cannot happen in practice
            raise RuntimeError("transfer: no free code")
        expires = now + TTL
        conn.execute("INSERT INTO transfer_codes (code_hash, guest_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                     (h, guest_id, now.isoformat(), expires.isoformat()))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return code, expires


def redeem(code: str | None, now: datetime | None = None) -> str | None:
    """The guest of a live, unused code, which is used up now; else None.
    A wrong try does not burn anyone's code (the rate limits stop guessing)."""
    norm = normalize(code)
    if not norm:
        return None
    now = now or _now()
    h = code_hash(norm)
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT guest_id FROM transfer_codes WHERE code_hash = ? AND used_at IS NULL "
                           "AND expires_at > ?", (h, now.isoformat())).fetchone()
        if not row:
            conn.rollback()
            return None
        cur = conn.execute("UPDATE transfer_codes SET used_at = ? WHERE code_hash = ? AND used_at IS NULL",
                           (now.isoformat(), h))
        if cur.rowcount != 1:                            # used by someone else a moment ago
            conn.rollback()
            return None
        conn.commit()
        return row["guest_id"]
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def forget(conn, guest_id: str) -> None:
    """Account deletion and merges, in their transaction."""
    conn.execute("DELETE FROM transfer_codes WHERE guest_id = ?", (guest_id,))
