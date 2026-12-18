"""Stale games (services/stale_games.py): a live game where no person has been
connected for 15 minutes ends on its own, at startup for restored rooms and
while running. Vs bots: recorded as "Abandoned"; online: no stats change
unless the forfeit rule already applied. The count is logged and shown on
the admin Games page."""
from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from tests.admin_helpers import AdminTestCase, Player, app, unittest  # noqa: E402
from tests.test_web import web  # noqa: E402
from services import stale_games as S  # noqa: E402
from services.stats import history  # noqa: E402
import team_helpers as TH  # noqa: E402
import test_restart as R  # noqa: E402

STALE = S.STALE_AFTER_S


def bot_game(p=None):
    p = p or Player()
    room_id = p.post("/api/rooms/create-bot").get_json()["room_id"]
    from ui.sockets import _start_bot_game
    _start_bot_game(room_id, app.game_store)
    return p, room_id


def online_game():
    a, b = Player(), Player()
    room_id = a.post("/api/rooms/invite").get_json()["room_id"]
    b.post(f"/api/rooms/{room_id}/join")
    m = web.GameManager.create_mp(room_id, 11, app.game_store, 0)
    m.commit_opening_cut_choice(True, 0)
    return a, b, room_id


class Base(AdminTestCase):
    def setUp(self):
        super().setUp()
        S.reset()
        self.addCleanup(S.reset)
        self.t0 = time.time()

    def sweep(self, after: float, **kw):
        return S.sweep(self.t0 + after, **kw)

    def gone(self, room_id):
        return app.game_store.get(room_id) is None


class RunningTests(Base):
    def test_bot_game_ends_after_15_minutes_as_abandoned(self):
        p, room_id = bot_game()
        self.sweep(0)                                      # first seen: the clock starts
        self.sweep(STALE - 1)
        self.assertFalse(self.gone(room_id))
        self.sweep(STALE + 1)
        self.assertTrue(self.gone(room_id))
        self.assertEqual(history(p.guest_id), [])         # nothing was played: not listed
        h = history(p.guest_id, include_hidden=True)      # ...but the row is kept
        self.assertEqual((h[0]["result"], h[0]["abandoned"], h[0]["uncounted"]), ("L", True, True))
        self.assertGreaterEqual(S.counts["running"], 1)
        from services.stats import summary
        self.assertEqual(summary(p.guest_id)["games"], 0)  # never counted

    def test_a_connected_player_keeps_the_game(self):
        p, room_id = bot_game()
        sock = p.socket()
        sock.emit("game_join", {"room_id": room_id})
        self.sweep(0)
        self.sweep(STALE * 3)
        self.assertFalse(self.gone(room_id))
        sock.disconnect()
        self.sweep(STALE * 3 + 10)                         # last seen just now
        self.assertFalse(self.gone(room_id))
        self.sweep(STALE * 4 + 20)
        self.assertTrue(self.gone(room_id))

    def test_online_game_without_a_forfeit_changes_no_stats(self):
        a, b, room_id = online_game()
        self.sweep(0)
        self.sweep(STALE + 1)
        self.assertTrue(self.gone(room_id))
        self.assertEqual(history(a.guest_id), [])
        self.assertEqual(history(b.guest_id), [])

    def test_online_game_with_an_expired_reconnect_window_is_a_forfeit(self):
        a, b, room_id = online_game()
        blob = app.game_store.get(room_id)
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        blob["disconnect"] = {"seat": 1, "guest_id": b.guest_id, "deadline": past}
        app.game_store.set(room_id, blob)
        self.sweep(0)
        self.sweep(STALE + 1)
        self.assertTrue(self.gone(room_id))
        self.assertEqual(history(a.guest_id)[0]["result"], "W")
        hb = history(b.guest_id)[0]
        self.assertEqual((hb["result"], hb["abandoned"]), ("L", True))

    def test_team_table_against_bots(self):
        p = Player()
        p.http.post("/team/start", data={"target_score": 11, "_csrf_token": p.csrf})
        with p.http.session_transaction() as s:
            room_id = s["team_room_id"]
        S.touch(room_id, self.t0)
        self.sweep(STALE - 1)
        self.assertFalse(self.gone(room_id))
        S.touch(room_id, self.t0 + STALE)                  # the player made a move
        self.sweep(STALE + 1)
        self.assertFalse(self.gone(room_id))
        self.sweep(2 * STALE + 1)
        self.assertTrue(self.gone(room_id))
        h = history(p.guest_id, include_hidden=True)
        self.assertEqual((h[0]["mode"], h[0]["uncounted"]), ("2v2", True))

    def test_admin_games_list_shows_the_count(self):
        S.counts.update(startup=3, running=2)
        html = self.signed_in().get("/admin/games").get_data(as_text=True)
        self.assertIn("Stale games ended since start: <strong>5</strong>", html)
        self.assertIn("3 at startup, 2 while running", html)

    def test_admin_games_list_shows_each_stale_game_with_its_reason(self):
        a, b, online = online_game()                       # no record: listed from the audit
        p, bots = bot_game()                               # recorded as Abandoned
        self.sweep(0)
        self.sweep(STALE + 1)
        self.assertTrue(self.gone(online) and self.gone(bots))
        from models import admin as A
        entries = [e for e in A.audit_list(action="stale_end", per_page=200)[0] if e["target_id"] in (online, bots)]
        self.assertEqual(len(entries), 2)
        self.assertEqual({e["admin"] for e in entries}, {"system"})
        self.assertEqual({e["target_id"]: e["new_value"].strip('"') for e in entries},
                         {online: "none", bots: "abandoned"})
        html = self.signed_in().get("/admin/games").get_data(as_text=True)
        table = html[html.index('id="stale-list"'):html.index("Recently finished")]
        self.assertIn(online[:8], table)
        self.assertIn(bots[:8], table)
        self.assertIn("Abandoned (vs bots)", table)
        self.assertGreaterEqual(table.count(">stale</td>"), 2)
        done = html[html.index("Recently finished"):]
        self.assertIn(">stale</td>", done)                 # the bot game's match row

    def test_log_line(self):
        with self.assertLogs("services.stale_games", "INFO") as log:
            self.sweep(0, startup=True)
        self.assertTrue(any("stale game(s) ended at startup" in m for m in log.output))


class TwoVsTwoTests(TH.Base):
    def setUp(self):
        super().setUp()
        S.reset()
        self.addCleanup(S.reset)

    def test_nobody_connected_ends_without_stats(self):
        players, room_id = self.friends_room(4)
        players[0].post(f"/api/t/{room_id}/start")
        t0 = time.time()
        S.sweep(t0)
        S.sweep(t0 + STALE + 1)
        self.assertIsNone(self.room(room_id))
        for p in players:
            self.assertEqual(self.history(p), [])


class StartupTests(Base):
    def setUp(self):
        super().setUp()
        p = R.mock.patch.object(web.socketio, "start_background_task")
        p.start()
        self.addCleanup(p.stop)

    def test_restored_rooms_saved_over_15_minutes_ago_end_at_startup(self):
        p, old = bot_game()
        a, b, online = online_game()
        R._age_saved_rooms(STALE + 60)
        _q, fresh = bot_game()                             # saved just now
        R._restart(self)
        ended_before = S.counts["startup"]
        S.sweep(startup=True)
        self.assertGreaterEqual(S.counts["startup"] - ended_before, 2)
        self.assertTrue(self.gone(old))
        self.assertTrue(self.gone(online))
        self.assertFalse(self.gone(fresh))                 # its 15 minutes run from when it was saved
        self.assertEqual(history(p.guest_id, include_hidden=True)[0]["uncounted"], True)
        self.assertEqual(history(a.guest_id), [])          # a restart is no one's forfeit
        S.sweep(time.time() + STALE + 5)
        self.assertTrue(self.gone(fresh))

    def test_a_disconnect_from_the_restart_itself_is_not_a_forfeit(self):
        a, b, room_id = online_game()
        blob = app.game_store.get(room_id)
        soon = (datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat()
        blob["disconnect"] = {"seat": 1, "guest_id": b.guest_id, "deadline": soon}
        app.game_store.set(room_id, blob)
        R._age_saved_rooms(0)
        R._restart(self)
        S.sweep(time.time() + STALE + 60, startup=True)
        self.assertTrue(self.gone(room_id))
        self.assertEqual(history(b.guest_id), [])


if __name__ == "__main__":
    unittest.main()
