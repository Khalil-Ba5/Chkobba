"""Admin dashboard numbers (services/admin_stats.py, services/admin_games.py)."""
from __future__ import annotations

import re
from datetime import datetime, timezone

from tests.admin_helpers import AdminTestCase, Player, app, unittest
from models.db import get_connection
from services import activity, admin_games, admin_stats, presence
from services.stats import record_game


def mark_test(guest_id, on=True):
    conn = get_connection()
    conn.execute("UPDATE guests SET is_test = ? WHERE guest_id = ?", (int(on), guest_id))
    conn.commit()
    conn.close()


class DashboardTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        for rid in app.game_store.list_active():
            app.game_store.delete(rid)

    def test_page_shows_the_numbers(self):
        c = self.signed_in()
        html = c.get("/admin/").get_data(as_text=True)
        for label in ("players online now", "games finished today", "new players today",
                      "Daily active players", "Version", "Up for", "1v1 online", "2v2 online", "Friends room", "Vs bots"):
            self.assertIn(label, html)

    def test_games_and_players_counted_without_test_accounts(self):
        real, tester = Player(), Player()
        mark_test(tester.guest_id)
        before_new = admin_stats.new_players_since(admin_stats._today())
        before_fin = admin_stats.finished_since(admin_stats._today())
        record_game(real.guest_id, match_key="dash:1", mode="1v1", category="online", opponents=["x"],
                    my_score=11, opp_score=3, result="W")
        record_game(tester.guest_id, match_key="dash:2", mode="1v1", category="online", opponents=["x"],
                    my_score=11, opp_score=3, result="W")
        self.assertEqual(admin_stats.finished_since(admin_stats._today()), before_fin + 1)
        mark_test(tester.guest_id, False)
        self.assertEqual(admin_stats.new_players_since(admin_stats._today()), before_new + 1)

        presence.connected(real.guest_id); presence.connected(tester.guest_id)
        self.addCleanup(presence.disconnected, real.guest_id)
        self.addCleanup(presence.disconnected, tester.guest_id)
        mark_test(tester.guest_id)
        self.assertEqual(admin_stats.online_now(), len(presence.online_ids()) - 1)

    def test_live_games_by_mode(self):
        _a, _b, room_id, _m = self.room_1v1()
        app.game_store.set("solo-x", {"room_id": "solo-x", "mode": "solo", "status": "active",
                                      "players": [{"guest_id": _a.guest_id, "display_name": "A", "seat": 0},
                                                  {"guest_id": "bot", "display_name": "Bot", "seat": 1, "is_bot": True}],
                                      "game": {"match_scores": [3, 5], "target_score": 11}})
        games = admin_games.live_games()
        modes = admin_stats.live_by_mode(games)
        self.assertEqual(modes["friends"], 1)            # an invite room
        self.assertEqual(modes["bots"], 1)
        s = next(g for g in games if g["room_id"] == "solo-x")
        self.assertEqual(s["score"], [3, 5])
        mark_test(_a.guest_id)
        self.assertEqual(admin_stats.live_by_mode(games)["bots"], 0)

    def test_daily_active_players(self):
        p = Player()
        activity.forget(p.guest_id)
        activity.seen(p.guest_id)
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        dau = dict(admin_stats.daily_active(7))
        self.assertEqual(len(dau), 7)
        self.assertGreaterEqual(dau[today], 1)
        conn = get_connection()
        self.assertTrue(conn.execute("SELECT last_seen_at FROM guests WHERE guest_id = ?", (p.guest_id,)).fetchone()[0])
        # Only the day is stored: no time, no IP.
        from models.dbapi import table_columns
        cols = table_columns(conn, "player_activity")
        conn.close()
        self.assertEqual(cols, {"day", "guest_id"})
        c = self.signed_in()
        self.assertTrue(re.search(today, c.get("/admin/").get_data(as_text=True)))


if __name__ == "__main__":
    unittest.main()
