"""Time-based one-time passwords (RFC 6238: HMAC-SHA1, 6 digits, 30 s steps),
the codes Google Authenticator, Microsoft Authenticator and Aegis show.

- new_secret()                 -> a random base32 secret (160 bits)
- code(secret, step)           -> the 6-digit code of one time step
- match(secret, code, now)     -> the time step the code belongs to (now, or
                                  one step before or after, for clock drift),
                                  or None. The caller refuses a step it has
                                  already accepted, so a code works only once.
- provisioning_uri(...)        -> the otpauth:// link a QR code carries
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

STEP_SECONDS = 30
DIGITS = 6


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _key(secret: str) -> bytes:
    s = (secret or "").strip().replace(" ", "").upper()
    return base64.b32decode(s + "=" * (-len(s) % 8))


def valid_secret(secret: str | None) -> bool:
    try:
        return len(_key(secret or "")) >= 10
    except Exception:
        return False


def step_at(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // STEP_SECONDS)


def code(secret: str, step: int) -> str:
    digest = hmac.new(_key(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    off = digest[-1] & 0x0F
    n = struct.unpack(">I", digest[off:off + 4])[0] & 0x7FFFFFFF
    return str(n % 10 ** DIGITS).zfill(DIGITS)


def match(secret: str, given: str, now: float | None = None, drift: int = 1) -> int | None:
    """The step *given* is the code of (within +-drift steps of now), or None.
    Every candidate is compared, in constant time, so timing says nothing."""
    given = (given or "").strip().replace(" ", "")
    if len(given) != DIGITS or not given.isdigit():
        return None
    base = step_at(now)
    found = None
    for st in range(base - drift, base + drift + 1):
        if hmac.compare_digest(code(secret, st), given) and found is None:
            found = st
    return found


def provisioning_uri(secret: str, account: str, issuer: str = "Chkobba admin") -> str:
    label = quote(f"{issuer}:{account}")
    return (f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}"
            f"&algorithm=SHA1&digits={DIGITS}&period={STEP_SECONDS}")
