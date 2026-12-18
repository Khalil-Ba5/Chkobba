"""Rate limits per player (in memory; one server process).

    allowed = rate_limit.hit("game", guest_id)

Each bucket allows LIMITS[bucket] = (count, seconds): at most *count* actions
in any *seconds*-long window.  The limits are far above what a person does by
hand; they stop scripts and stuck buttons.  When one is hit, the server
answers with the error code "rate_limited" (HTTP 429 or a socket error), which
the pages show as a friendly message in the player's language
(locales: errors.rate_limited).

The tests turn the limits off (CHKOBBA_RATE_LIMITS=0, tests/conftest.py) and
test them on purpose; in production (RENDER set) they are always on.
"""
from __future__ import annotations

import os
import threading
import time
from collections import deque

LIMITS: dict[str, tuple[int, float]] = {
    "game":        (40, 10.0),     # moves, cut, next round, rematch: a person makes ~1 a second
    "room_create": (10, 60.0),     # new tables / games
    "matchmaking": (20, 60.0),     # quick match requests (1v1 and 2v2)
    "friend":      (10, 60.0),     # friend requests and play invitations
    "name":        (5, 600.0),     # name changes
    "feedback":    (3, 600.0),     # feedback / bug reports
    "auth":        (20, 600.0),    # starting a Google / Facebook sign-in
    "recovery_ip": (5, 900.0),     # recovery codes typed, per IP (guessing one is hopeless at this pace)
    "recovery_all": (60, 600.0),   # recovery codes typed, everyone together (key "all")
    "recovery_new": (5, 3600.0),
    "pwa_event": (40, 600.0),      # install prompt / app session counts, per IP
    "conn_summary": (30, 600.0),   # connection summaries from the pages, per IP (one every ~3 min per page)
    "missions": (60, 600.0),         # claim / change / chest taps, per player
    "perf_report": (20, 600.0),    # reports from the hidden performance overlay, per IP
    "transfer_new": (6, 3600.0),   # transfer codes made (iPhone guide), per player
    "transfer_ip": (5, 900.0),     # transfer codes typed, per IP
    "transfer_all": (60, 600.0),   # transfer codes typed, everyone together (key "all")   # new recovery codes made / shown again, per player
    "number_lookup": (10, 600.0),  # "add by player number" searches, per player (no enumeration)
    "number_lookup_ip": (30, 600.0),  # the same, per IP (new guests are cheap)
}

_hits: dict[tuple[str, str], deque] = {}
_lock = threading.Lock()
_calls = 0


def enabled() -> bool:
    if os.environ.get("RENDER"):
        return True
    return os.environ.get("CHKOBBA_RATE_LIMITS", "1") != "0"


def hit(bucket: str, key: str | None) -> bool:
    """Count one action; False when the player is over the limit (not counted then)."""
    global _calls
    if not enabled() or not key:
        return True
    count, window = LIMITS[bucket]
    now = time.monotonic()
    with _lock:
        q = _hits.setdefault((bucket, key), deque())
        while q and now - q[0] >= window:
            q.popleft()
        if len(q) >= count:
            return False
        q.append(now)
        _calls += 1
        if _calls % 2000 == 0:
            _prune(now)
        return True


def retry_after(bucket: str, key: str | None) -> int:
    """Seconds until the next action in *bucket* is allowed again."""
    count, window = LIMITS[bucket]
    with _lock:
        q = _hits.get((bucket, key or ""))
        if not q or len(q) < count:
            return 0
        return max(1, int(window - (time.monotonic() - q[0]) + 0.999))


def reset() -> None:
    with _lock:
        _hits.clear()


def _prune(now: float) -> None:
    longest = max(w for _c, w in LIMITS.values())
    for k in [k for k, q in _hits.items() if not q or now - q[-1] >= longest]:
        del _hits[k]
