"""List the players whose display name is a bot's name (services.names.is_reserved).

Read-only: nobody is renamed. Uses the database the app would use (SQLite
locally; Postgres when DATABASE_URL is set in the environment).

usage: python tools/reserved_names.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from models import dbapi  # noqa: E402
from services.names import is_reserved  # noqa: E402


def main() -> None:
    conn = dbapi.connect()
    try:
        cur = conn.cursor()
        cur.execute("SELECT guest_id, display_name, created_at FROM guests ORDER BY created_at")
        rows = [r for r in cur.fetchall() if r[1] and is_reserved(r[1])]
    finally:
        conn.close()
    print(f"{len(rows)} player(s) use a bot's name")
    for guest_id, name, created in rows:
        print(f"  {guest_id}  {name}  (since {created})")


if __name__ == "__main__":
    main()
