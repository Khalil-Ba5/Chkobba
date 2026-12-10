"""Blocked players: one player blocks another (guests too; no account needed).

A blocked player
- can't send me friend requests: the request is dropped, and they are not told
  (their screen says "Request sent" as usual);
- can't reach me with chat messages or emotes: I don't see them, and they
  are not told;
- stops being my friend (both ways), and pending requests between us go;
- isn't matched with me in random online games (1v1 queue and 2v2 tables):
  the matchmaking skips them while someone else can be found.

Blocking is separate from reporting (services/reports.py): both stay on the
player card. Unblocking (Profile → Settings → Blocked players) undoes the
block only; the friendship does not come back.
"""
from __future__ import annotations

from datetime import datetime, timezone

from models.db import get_connection

MAX_BLOCKS = 500
_NOT_PLAYERS = frozenset({"", "bot", "unknown"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ok(gid: str | None) -> bool:
    return bool(gid) and gid not in _NOT_PLAYERS and len(gid) <= 64


def block(blocker: str, blocked: str) -> str | None:
    """Block *blocked*; None when done, else an error code."""
    if not _ok(blocker) or not _ok(blocked):
        return "invalid_player"
    if blocker == blocked:
        return "cannot_block_self"
    conn = get_connection()
    try:
        if not conn.execute("SELECT 1 FROM guests WHERE guest_id = ?", (blocked,)).fetchone():
            return "invalid_player"
        n = conn.execute("SELECT COUNT(*) FROM player_blocks WHERE blocker_id = ?", (blocker,)).fetchone()[0]
        if n >= MAX_BLOCKS and not is_blocked(blocker, blocked, conn=conn):
            return "too_many_blocks"
        conn.execute("INSERT INTO player_blocks (blocker_id, blocked_id, created_at) VALUES (?, ?, ?) "
                     "ON CONFLICT DO NOTHING", (blocker, blocked, _now()))
        # No longer friends, and no request left between them (either way).
        conn.execute("DELETE FROM guest_friends WHERE (guest_id = ? AND friend_guest_id = ?) "
                     "OR (guest_id = ? AND friend_guest_id = ?)", (blocker, blocked, blocked, blocker))
        conn.execute("DELETE FROM guest_friend_requests WHERE (from_guest_id = ? AND to_guest_id = ?) "
                     "OR (from_guest_id = ? AND to_guest_id = ?)", (blocker, blocked, blocked, blocker))
        conn.commit()
        return None
    finally:
        conn.close()


def unblock(blocker: str, blocked: str) -> bool:
    conn = get_connection()
    try:
        conn.execute("DELETE FROM player_blocks WHERE blocker_id = ? AND blocked_id = ?", (blocker, blocked))
        conn.commit()
        return True
    finally:
        conn.close()


def is_blocked(blocker: str | None, blocked: str | None, *, conn=None) -> bool:
    """True when *blocker* has blocked *blocked*."""
    if not _ok(blocker) or not _ok(blocked) or blocker == blocked:
        return False
    own = conn is None
    c = conn or get_connection()
    try:
        return c.execute("SELECT 1 FROM player_blocks WHERE blocker_id = ? AND blocked_id = ?",
                         (blocker, blocked)).fetchone() is not None
    finally:
        if own:
            c.close()


def either(a: str | None, b: str | None) -> bool:
    """True when one of the two has blocked the other (for matchmaking)."""
    if not _ok(a) or not _ok(b) or a == b:
        return False
    conn = get_connection()
    try:
        return conn.execute(
            "SELECT 1 FROM player_blocks WHERE (blocker_id = ? AND blocked_id = ?) "
            "OR (blocker_id = ? AND blocked_id = ?)", (a, b, b, a)).fetchone() is not None
    finally:
        conn.close()


def blocked_ids(blocker: str | None) -> set[str]:
    """Everyone *blocker* has blocked."""
    if not _ok(blocker):
        return set()
    conn = get_connection()
    try:
        return {r[0] for r in conn.execute("SELECT blocked_id FROM player_blocks WHERE blocker_id = ?",
                                           (blocker,)).fetchall()}
    finally:
        conn.close()


def who_blocked(sender: str | None, among: list[str]) -> set[str]:
    """Those of *among* who blocked *sender* (they must not get sender's chat)."""
    ids = [g for g in among if _ok(g) and g != sender]
    if not _ok(sender) or not ids:
        return set()
    conn = get_connection()
    try:
        marks = ",".join("?" * len(ids))
        return {r[0] for r in conn.execute(
            f"SELECT blocker_id FROM player_blocks WHERE blocked_id = ? AND blocker_id IN ({marks})",
            [sender] + ids).fetchall()}
    finally:
        conn.close()


def listing(blocker: str | None) -> list[dict]:
    """{guest_id, display_name, avatar_key, created_at}, newest first."""
    if not _ok(blocker):
        return []
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT b.blocked_id, b.created_at, g.display_name, g.avatar_key FROM player_blocks b "
            "LEFT JOIN guests g ON g.guest_id = b.blocked_id WHERE b.blocker_id = ? ORDER BY b.created_at DESC",
            (blocker,)).fetchall()
        return [{"guest_id": r["blocked_id"], "display_name": r["display_name"] or "",
                 "avatar_key": r["avatar_key"], "created_at": r["created_at"]} for r in rows]
    finally:
        conn.close()
