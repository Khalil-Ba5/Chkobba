"""Player stats: win rate, streaks, totals and the 0001 migration.

Run: venv/Scripts/python -m pytest tests/test_stats.py -q
"""
from __future__ import annotations

import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from services.stats import apply_result, level, streaks, win_rate  # noqa: E402
from models.migrations import MIGRATIONS, run_migrations  # noqa: E402


class WinRateTests(unittest.TestCase):
    def test_no_games_is_zero(self):
        self.assertEqual(win_rate(0, 0), 0)

    def test_rounds_to_whole_percent(self):
        self.assertEqual(win_rate(2, 3), 67)
        self.assertEqual(win_rate(1, 3), 33)
        self.assertEqual(win_rate(1, 8), 13)    # 12.5 rounds up

    def test_all_and_none(self):
        self.assertEqual(win_rate(5, 5), 100)
        self.assertEqual(win_rate(0, 4), 0)


class StreakTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(streaks([]), (0, 0))

    def test_current_and_best(self):
        self.assertEqual(streaks(list("WWLW")), (1, 2))
        self.assertEqual(streaks(list("WWW")), (3, 3))
        self.assertEqual(streaks(list("LWWWLWW")), (2, 3))

    def test_loss_last_ends_the_current_streak(self):
        self.assertEqual(streaks(list("WWWL")), (0, 3))

    def test_draw_breaks_a_streak(self):
        self.assertEqual(streaks(list("WWDW")), (1, 2))

    def test_order_matters(self):
        self.assertEqual(streaks(list("LWW")), (2, 2))
        self.assertEqual(streaks(list("WWL")), (0, 2))


class ApplyResultTests(unittest.TestCase):
    def test_counts(self):
        t = None
        for r in "WLWDW":
            t = apply_result(t, r)
        self.assertEqual((t["games"], t["wins"], t["losses"], t["draws"]), (5, 3, 1, 1))
        self.assertEqual((t["current_streak"], t["best_streak"]), (1, 1))

    def test_does_not_change_its_input(self):
        t = apply_result(None, "W")
        apply_result(t, "W")
        self.assertEqual(t["wins"], 1)

    def test_rejects_unknown_result(self):
        with self.assertRaises(ValueError):
            apply_result(None, "X")


class LevelTests(unittest.TestCase):
    def test_new_player_is_level_one(self):
        self.assertEqual(level(0, 0), {"level": 1, "xp": 0, "progress": 0})

    def test_levels_grow(self):
        self.assertEqual(level(3, 1)["level"], 2)        # 50 XP
        self.assertEqual(level(10, 5)["level"], 3)       # 200 XP
        self.assertLess(level(10, 5)["level"], level(40, 20)["level"])


class IsolationTests(unittest.TestCase):
    def test_tests_never_use_the_real_database(self):
        import engine.persistence as persistence
        real = Path(__file__).resolve().parent.parent / "chkobba_games.db"
        self.assertNotEqual(Path(persistence.DB_PATH).resolve(), real)


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("""CREATE TABLE mp_matches (id INTEGER PRIMARY KEY AUTOINCREMENT, room_id TEXT,
            mode TEXT, players_json TEXT, scores_json TEXT, winner TEXT, was_forfeit INTEGER, ended_at TEXT)""")

        def add(room, mode, a_seat_score, b_seat_score, winner, forfeit=0, b="bob"):
            players = [{"guest_id": "alice", "display_name": "Alice", "seat": 0},
                       {"guest_id": b, "display_name": b.title(), "seat": 1}]
            self.conn.execute("INSERT INTO mp_matches (room_id, mode, players_json, scores_json, winner, "
                              "was_forfeit, ended_at) VALUES (?,?,?,?,?,?,?)",
                              (room, mode, json.dumps(players), json.dumps([a_seat_score, b_seat_score]),
                               winner, forfeit, f"2026-11-0{len(room)}T10:00:00"))
        add("r1", "1v1", 11, 5, "alice")
        add("r22", "1v1", 11, 9, "alice", forfeit=1)
        add("r333", "solo", 4, 11, "bot", b="bot")
        add("r4444", "1v1", 8, 11, "bob")
        self.conn.commit()

    def test_backfills_history_and_totals_without_touching_the_old_table(self):
        self.assertEqual(run_migrations(self.conn), [m[0] for m in MIGRATIONS])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM mp_matches").fetchone()[0], 4)
        rows = {(r["guest_id"], r["category"]): r for r in self.conn.execute("SELECT * FROM player_stats")}
        online = rows[("alice", "online")]
        self.assertEqual((online["games"], online["wins"], online["losses"]), (3, 2, 1))
        self.assertEqual((online["current_streak"], online["best_streak"]), (0, 2))
        bot = rows[("alice", "bot")]
        self.assertEqual((bot["games"], bot["losses"]), (1, 1))
        self.assertNotIn(("bot", "bot"), rows)                     # bots get no stats
        bob = rows[("bob", "online")]
        self.assertEqual((bob["games"], bob["wins"], bob["current_streak"]), (3, 1, 1))
        forfeit = self.conn.execute(
            "SELECT forfeit_win, my_score, opp_score FROM player_matches WHERE guest_id='alice' "
            "AND match_key='mp:r22'").fetchone()
        self.assertEqual(tuple(forfeit), (1, 11, 9))

    def test_runs_once(self):
        run_migrations(self.conn)
        self.assertEqual(run_migrations(self.conn), [])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM player_matches").fetchone()[0], 7)

    def test_fresh_database_without_old_table(self):
        conn = sqlite3.connect(":memory:")
        run_migrations(conn)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM player_stats").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
