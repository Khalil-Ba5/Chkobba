"""Part 1 of social-basics: the public player number (services/player_numbers.py).
8 random digits, unique, never reused, not the database id; on the profile with
a copy button; found by the admin search; given to existing players by
migration 0022."""
from __future__ import annotations

import sqlite3
import unittest
from unittest import mock

from tests.admin_helpers import AdminTestCase, Player
from models.db import get_connection
from models.migrations import _m0022_player_numbers, _m0024_retired_numbers
from services import moderation, player_numbers as N


def number_of(guest_id):
    conn = get_connection()
    try:
        row = conn.execute("SELECT number FROM player_numbers WHERE guest_id = ?", (guest_id,)).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


class FormatTests(unittest.TestCase):
    def test_normalize_and_format(self):
        for raw in ("48 213 907", "48213907", " 48-213-907 ", "48.213.907", "٤٨٢١٣٩٠٧", "48 213 907"):
            self.assertEqual(N.normalize(raw), 48213907, raw)
        for raw in ("4821390", "482139070", "0821 3907", "4821390x", "", None, "%", "4821*"):
            self.assertIsNone(N.normalize(raw), raw)
        self.assertEqual(N.fmt(48213907), "48 213 907")
        self.assertEqual(N.fmt(None), "")

    def test_random_in_range(self):
        for _ in range(2000):
            self.assertTrue(N.LOW <= N.random_number() <= N.HIGH)


class NumberTests(AdminTestCase):
    def test_every_new_player_gets_a_unique_random_number(self):
        players = [Player() for _ in range(25)]
        nums = [number_of(p.guest_id) for p in players]
        self.assertTrue(all(n and 10_000_000 <= n <= 99_999_999 for n in nums), nums)
        self.assertEqual(len(set(nums)), len(nums))
        conn = get_connection()
        try:
            internal = [conn.execute("SELECT player_number FROM guests WHERE guest_id = ?", (p.guest_id,)).fetchone()[0]
                        for p in players]
        finally:
            conn.close()
        # Not derived from the database: not in creation order, nothing like the internal numbers.
        self.assertNotEqual(nums, sorted(nums))
        self.assertFalse(set(nums) & set(internal))

    def test_stable(self):
        p = Player()
        n = number_of(p.guest_id)
        p.http.get("/profile")
        self.assertEqual(N.for_guest(p.guest_id), n)
        self.assertEqual(number_of(p.guest_id), n)

    def test_profile_shows_it_with_a_copy_button(self):
        p = Player()
        html = p.http.get("/profile").get_data(as_text=True)
        shown = N.fmt(number_of(p.guest_id))
        self.assertIn(f'id="pf-number-value" dir="ltr">{shown}</b>', html)
        self.assertIn(f'data-number="{shown.replace(" ", "")}"', html)
        self.assertIn('id="pf-number-copy"', html)

    def test_a_collision_takes_another_number(self):
        p = Player()
        taken = number_of(p.guest_id)
        q = Player()
        conn = get_connection()
        try:
            conn.execute("DELETE FROM player_numbers WHERE guest_id = ?", (q.guest_id,))
            with mock.patch.object(N, "random_number", side_effect=[taken, taken, 55_555_555]):
                self.assertEqual(N.assign(conn, q.guest_id), 55_555_555)
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(number_of(p.guest_id), taken)

    def test_deleted_account_number_is_retired_never_reused(self):
        p = Player()
        n = number_of(p.guest_id)
        self.assertEqual(N.lookup(n), p.guest_id)
        moderation.delete_account(p.guest_id, reason="asked by the player", admin="owner", ip="127.0.0.1")
        self.assertIsNone(N.lookup(n))
        self.assertIsNone(N.for_guest(p.guest_id))                 # a deleted account gets no new number
        conn = get_connection()
        try:
            # Nothing links the number to the deleted account: no row with its id, the number alone is kept.
            self.assertIsNone(conn.execute("SELECT 1 FROM player_numbers WHERE guest_id = ? OR number = ?",
                                           (p.guest_id, n)).fetchone())
            row = conn.execute("SELECT * FROM retired_numbers WHERE number = ?", (n,)).fetchone()
            self.assertEqual(dict(row), {"number": n})
            q = Player()
            conn.execute("DELETE FROM player_numbers WHERE guest_id = ?", (q.guest_id,))
            with mock.patch.object(N, "random_number", side_effect=[n, 66_666_666]):
                self.assertEqual(N.assign(conn, q.guest_id), 66_666_666)   # never given again
            conn.commit()
        finally:
            conn.close()

    def test_a_number_retired_while_being_given_is_dropped(self):
        q = Player()
        conn = get_connection()
        try:
            conn.execute("DELETE FROM player_numbers WHERE guest_id = ?", (q.guest_id,))
            conn.execute("DELETE FROM retired_numbers WHERE number IN (55555556, 44444444)")

            class Racy:                     # the number is retired between the check and the insert
                def execute(self, sql, params=()):
                    if sql.startswith("INSERT INTO player_numbers") and params[0] == 55_555_556:
                        conn.execute("INSERT INTO retired_numbers (number) VALUES (?)", (55_555_556,))
                    return conn.execute(sql, params)

            with mock.patch.object(N, "random_number", side_effect=[55_555_556, 44_444_444]):
                self.assertEqual(N.assign(Racy(), q.guest_id), 44_444_444)
            self.assertEqual(conn.execute("SELECT number FROM player_numbers WHERE guest_id = ?",
                                          (q.guest_id,)).fetchone()[0], 44_444_444)
            conn.commit()
        finally:
            conn.close()

    def test_lookup_is_exact(self):
        p = Player()
        n = number_of(p.guest_id)
        self.assertEqual(N.lookup(n), p.guest_id)
        self.assertIsNone(N.lookup(None))
        s = str(n)
        for partial in (s[:7], s[1:], s[:4]):
            self.assertIsNone(N.lookup(N.normalize(partial)))

    def test_admin_search_by_number(self):
        admin = self.signed_in()
        p = Player()
        p.post("/api/profile/name", name="Mounira Saidi")
        shown = N.fmt(number_of(p.guest_id))
        for q in (shown, shown.replace(" ", "")):
            html = admin.get("/admin/players", query_string={"q": q}).get_data(as_text=True)
            self.assertIn("Mounira Saidi", html, q)
            self.assertIn(shown, html)
        html = admin.get("/admin/players", query_string={"q": str(number_of(p.guest_id))[:6]}).get_data(as_text=True)
        self.assertNotIn("Mounira Saidi", html)                    # no partial numbers
        page = admin.get(f"/admin/players/{p.guest_id}").get_data(as_text=True)
        self.assertIn(f'id="public-number">{shown}', page)


class MigrationTests(unittest.TestCase):
    def test_backfill_gives_everyone_a_number_and_retires_deleted(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE guests (guest_id TEXT PRIMARY KEY, display_name TEXT, deleted_at TEXT)")
        conn.executemany("INSERT INTO guests VALUES (?, ?, ?)",
                         [(f"g{i:03d}", f"P{i}", "2026-01-01" if i == 7 else None) for i in range(300)])
        cur = conn.cursor()
        _m0022_player_numbers(cur)
        rows = conn.execute("SELECT number, guest_id, retired_at FROM player_numbers").fetchall()
        self.assertEqual(len(rows), 300)
        self.assertEqual(len({r[0] for r in rows}), 300)
        self.assertTrue(all(10_000_000 <= r[0] <= 99_999_999 for r in rows))
        self.assertEqual([r[1] for r in rows if r[2]], ["g007"])
        _m0022_player_numbers(cur)                                     # again: nothing changes
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM player_numbers").fetchone()[0], 300)

    def test_0024_unlinks_retired_numbers(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE guests (guest_id TEXT PRIMARY KEY, display_name TEXT, deleted_at TEXT)")
        conn.executemany("INSERT INTO guests VALUES (?, ?, ?)",
                         [("alive", "A", None), ("gone", "Deleted player", "2026-12-01"), ("gone2", "Deleted player", "2026-12-02")])
        cur = conn.cursor()
        _m0022_player_numbers(cur)
        conn.execute("UPDATE player_numbers SET retired_at = NULL WHERE guest_id = 'gone2'")   # never retired
        nums = dict(conn.execute("SELECT guest_id, number FROM player_numbers").fetchall())
        _m0024_retired_numbers(cur)
        _m0024_retired_numbers(cur)                                    # again: nothing changes
        self.assertEqual(conn.execute("SELECT guest_id, number FROM player_numbers").fetchall(), [("alive", nums["alive"])])
        self.assertEqual(sorted(r[0] for r in conn.execute("SELECT * FROM retired_numbers")),
                         sorted([nums["gone"], nums["gone2"]]))


if __name__ == "__main__":
    unittest.main()
