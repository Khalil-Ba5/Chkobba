"""The few settings the admin area may change (stored in admin_settings,
audited). Nothing here can break a game.

- name_blocklist: extra words refused in player names, on top of the
  built-in list in services/names.py; matched as whole words, any script.
- min_online_to_show: the home page's "players online" pill is shown only
  from this many players (0 = always). Default: env MIN_ONLINE_TO_SHOW, else 0.

Reads are cached a few seconds per process; a change made here clears this
process's cache at once (other workers follow within CACHE_S).
"""
from __future__ import annotations

import os
import re
import threading
import time

from models import admin as A
from models.db import get_connection

CACHE_S = 5.0
WORD_RE = re.compile(r"^\w{2,40}$")
MAX_WORDS = 500
MAX_MIN_ONLINE = 1000

_lock = threading.Lock()
_cache: dict[str, tuple[float, object]] = {}


def _get(key: str, default):
    t = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and t - hit[0] < CACHE_S:
            return hit[1]
    try:
        value = A.get_setting(key, default)
    except Exception:
        value = default
    with _lock:
        _cache[key] = (t, value)
    return value


def _set(key: str, old, new, *, action: str, admin: str, ip: str, reason: str | None = None) -> None:
    conn = get_connection()
    try:
        A.set_setting(key, new, by=admin, conn=conn)
        A.audit(admin, action, target_type="setting", target_id=key, reason=reason, old=old, new=new, ip=ip, conn=conn)
        conn.commit()
    finally:
        conn.close()
    with _lock:
        _cache.pop(key, None)


# ── Name blocklist ───────────────────────────────────────────────────────────

def blocklist() -> list[str]:
    words = _get("name_blocklist", [])
    return sorted(w for w in words if isinstance(w, str)) if isinstance(words, list) else []


def normalize_word(word: str) -> str | None:
    w = (word or "").strip().lower()
    return w if WORD_RE.match(w) else None


def add_word(word: str, *, admin: str, ip: str) -> bool:
    w = normalize_word(word)
    old = blocklist()
    if not w or w in old or len(old) >= MAX_WORDS:
        return False
    _set("name_blocklist", old, sorted(old + [w]), action="name_word_add", admin=admin, ip=ip, reason=w)
    return True


def remove_word(word: str, *, admin: str, ip: str) -> bool:
    old = blocklist()
    if word not in old:
        return False
    _set("name_blocklist", old, [w for w in old if w != word], action="name_word_remove", admin=admin, ip=ip,
         reason=word)
    return True


# ── Players online pill ──────────────────────────────────────────────────────

def min_online_to_show() -> int:
    try:
        default = int(os.environ.get("MIN_ONLINE_TO_SHOW", "0") or 0)
    except ValueError:
        default = 0
    v = _get("min_online_to_show", None)
    return v if isinstance(v, int) and v >= 0 else max(0, default)


def set_min_online_to_show(n: int, *, admin: str, ip: str) -> None:
    n = max(0, min(MAX_MIN_ONLINE, int(n)))
    _set("min_online_to_show", min_online_to_show(), n, action="setting_change", admin=admin, ip=ip)
