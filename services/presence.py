"""Who is connected right now (socket count per player), for "players online".

Kept outside ui/sockets.py so app.py can read it without importing the socket
handlers. Per process: with several server workers each counts its own.
"""
from __future__ import annotations

import threading

_lock = threading.Lock()
_sockets: dict[str, int] = {}      # guest_id -> open sockets


def connected(guest_id: str) -> None:
    if not guest_id:
        return
    with _lock:
        _sockets[guest_id] = _sockets.get(guest_id, 0) + 1


def disconnected(guest_id: str) -> None:
    if not guest_id:
        return
    with _lock:
        n = _sockets.get(guest_id, 0) - 1
        if n > 0:
            _sockets[guest_id] = n
        else:
            _sockets.pop(guest_id, None)


def online_count() -> int:
    """Distinct players with at least one open connection."""
    with _lock:
        return len(_sockets)


def online_ids() -> list[str]:
    with _lock:
        return list(_sockets)
