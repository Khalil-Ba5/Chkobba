"""Public player numbers: 8 random digits ("48 213 907"), shown on the profile,
used to add a friend and by the admin search.

- Random (10000000 to 99999999), not derived from any database id, so a
  number says nothing about how many players there are or who came first.
- Unique and never reused. When an account is deleted, its number moves to
  table retired_numbers, which holds the bare number only: no player id, no
  name, no date, so nothing links it to the deleted person. assign() never
  gives a retired number again. (player_numbers.retired_at is no longer used:
  migration 0024 emptied it.)
- One per guest. New guests get one when their row is created
  (models/guests.ensure_guest); everyone else got one in migration 0022, and
  for_guest() gives one to anybody still missing it.
- lookup() is exact: no partial match and no listing. The routes that use it
  are rate limited (ui/app.py: number_lookup, per player and per IP).

The internal "#0042" (guests.player_number) is a different, sequential id used
for default names and the admin; it is never the public number.
"""
from __future__ import annotations

import re
import secrets
from datetime import datetime, timezone

from models.db import get_connection

LOW, HIGH = 10_000_000, 99_999_999
TRIES = 30
_SHAPE = re.compile(r"^\d{8}$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def random_number() -> int:
    return LOW + secrets.randbelow(HIGH - LOW + 1)


def normalize(raw: object) -> int | None:
    """"48 213 907", "48-213-907", "48213907" → 48213907; anything else → None."""
    s = re.sub(r"[\s\-.  ]", "", str(raw or ""))[:20]
    s = s.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))     # Arabic-Indic digits typed on a phone
    if not _SHAPE.match(s):
        return None
    n = int(s)
    return n if LOW <= n <= HIGH else None


def fmt(n: int | None) -> str:
    """48213907 → "48 213 907" (groups of three from the right)."""
    if not n:
        return ""
    s = str(int(n))
    return f"{s[:-6]} {s[-6:-3]} {s[-3:]}"


def assign(conn, guest_id: str) -> int:
    """The guest's number, giving one first if needed (in *conn*'s transaction)."""
    row = conn.execute("SELECT number FROM player_numbers WHERE guest_id = ?", (guest_id,)).fetchone()
    if row:
        return int(row[0])
    for _ in range(TRIES):
        n = random_number()
        if conn.execute("SELECT 1 FROM retired_numbers WHERE number = ?", (n,)).fetchone():
            continue
        conn.execute("INSERT INTO player_numbers (number, guest_id, created_at) VALUES (?, ?, ?) "
                     "ON CONFLICT DO NOTHING", (n, guest_id, _now()))
        row = conn.execute("SELECT number FROM player_numbers WHERE guest_id = ?", (guest_id,)).fetchone()
        if not row:
            continue
        # Retired at the same moment by another transaction (it writes retired_numbers first):
        if conn.execute("SELECT 1 FROM retired_numbers WHERE number = ?", (int(row[0]),)).fetchone():
            conn.execute("DELETE FROM player_numbers WHERE guest_id = ?", (guest_id,))
            continue
        return int(row[0])
    raise RuntimeError("no free player number")      # 90 million numbers: does not happen


def for_guest(guest_id: str | None) -> int | None:
    """The guest's public number (given now if it was missing)."""
    if not guest_id or guest_id in ("bot", "unknown"):
        return None
    conn = get_connection()
    try:
        g = conn.execute("SELECT deleted_at FROM guests WHERE guest_id = ?", (guest_id,)).fetchone()
        if g is not None and g[0]:
            return None                              # deleted: no new number
        n = assign(conn, guest_id)
        conn.commit()
        return n
    finally:
        conn.close()


def lookup(number: int | None) -> str | None:
    """The guest with exactly this number, or None (unknown, retired, deleted
    or merged into another account)."""
    if number is None:
        return None
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT n.guest_id FROM player_numbers n JOIN guests g ON g.guest_id = n.guest_id "
            "WHERE n.number = ? AND g.deleted_at IS NULL AND g.merged_into IS NULL",
            (int(number),)).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def retire(conn, guest_id: str) -> None:
    """Account deleted: the number stops working and is never given again.
    Only the bare number is kept (retired_numbers); the row that tied it to
    the player, with its date, is deleted."""
    conn.execute("INSERT INTO retired_numbers (number) SELECT number FROM player_numbers WHERE guest_id = ? "
                 "ON CONFLICT DO NOTHING", (guest_id,))
    conn.execute("DELETE FROM player_numbers WHERE guest_id = ?", (guest_id,))
