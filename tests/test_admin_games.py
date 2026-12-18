"""Admin games: the lists, the game page, the full state (admins only) and
"End game" (cancel / forfeit) for 1v1, 2v2 and games against the bots."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))

from tests.admin_helpers import ENV, AdminClient, AdminTestCase, Player, app, audit_rows, clear_admin_state, unittest  # noqa: E402
from services.stats import history  # noqa: E402
import team_helpers as TH  # noqa: E402


def events(sock, name):
    return [e["args"][0] for e in sock.get_received() if e["name"] == name]


class OneVsOneTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.admin = self.signed_in()

    def table(self):
        a, b, room_id, _m = self.room_1v1()
        sa, sb = a.socket(), b.socket()
        sa.emit("game_join", {"room_id": room_id})
        sb.emit("game_join", {"room_id": room_id})
        sa.get_received(); sb.get_received()
        return a, b, sa, sb, room_id

    def end(self, room_id, **form):
        return self.admin.post(f"/admin/games/{room_id}/end", data={"reason": "stuck table", **form})

    def test_lists_and_game_page(self):
        a, b, sa, sb, room_id = self.table()
        sa.emit("room_chat", {"room_id": room_id, "message": "salut"})
        html = self.admin.get("/admin/games").get_data(as_text=True)
        self.assertIn(room_id[:8], html)
        self.assertIn("Friends room (1v1)", html)
        page = self.admin.get(f"/admin/games/{room_id}").get_data(as_text=True)
        for text in ("salut", "End game", "Full state", a.guest_id, b.guest_id):
            self.assertIn(text, page)
        state = self.admin.get(f"/admin/api/games/{room_id}/state").get_json()
        self.assertIn("deck", str(state["state"]))

    def test_full_state_is_for_admin_sessions_only(self):
        """No player can get the state: not by HTTP, not on a socket."""
        a, b, sa, sb, room_id = self.table()
        hand = self.load(room_id).state.players[1].hand          # b's cards: a must never see them
        for client in (a.http, b.http, app.test_client()):
            r = client.get(f"/admin/api/games/{room_id}/state")
            self.assertIn(r.status_code, (401, 404))
            self.assertNotIn("deck", r.get_data(as_text=True))
            self.assertIn(client.get(f"/admin/games/{room_id}").status_code, (302, 404))
        # The admin reading it pushes nothing to anyone's socket.
        self.admin.get(f"/admin/games/{room_id}")
        self.admin.get(f"/admin/api/games/{room_id}/state")
        self.assertEqual(sa.get_received(), [])
        self.assertEqual(sb.get_received(), [])
        # Admin socket events do not exist: a player asking for one gets nothing.
        for ev in ("admin_state", "admin_game_state", "admin_end_game"):
            sa.emit(ev, {"room_id": room_id})
        self.assertEqual(sa.get_received(), [])
        self.assertTrue(hand)

    def test_a_moderator_sees_the_game_but_not_the_hands(self):
        _a, _b, _sa, _sb, room_id = self.table()
        from models.db import get_connection
        conn = get_connection()
        conn.execute("UPDATE admin_sessions SET role = 'moderator'")
        conn.commit(); conn.close()
        page = self.admin.get(f"/admin/games/{room_id}").get_data(as_text=True)
        self.assertNotIn("Full state", page)
        self.assertEqual(self.admin.get(f"/admin/api/games/{room_id}/state").status_code, 403)

    def test_cancel(self):
        a, b, sa, sb, room_id = self.table()
        r = self.end(room_id, outcome="cancel")
        self.assertIn("ended", r.headers["Location"])
        self.assertIsNone(app.game_store.get(room_id))
        for s in (sa, sb):
            self.assertEqual(events(s, "admin_game_ended")[0]["outcome"], "cancel")
        self.assertEqual((history(a.guest_id), history(b.guest_id)), ([], []))
        entry = audit_rows("end_game", target_id=room_id)[0]
        self.assertEqual((entry["new_value"], entry["reason"]), ("cancel", "stuck table"))
        # The game page now says who ended it.
        self.assertIn("ended by an admin", self.admin.get(f"/admin/games/{room_id}").get_data(as_text=True))

    def test_forfeit(self):
        a, b, sa, sb, room_id = self.table()
        self.end(room_id, outcome="forfeit", loser=b.guest_id)
        self.assertIsNone(app.game_store.get(room_id))
        self.assertEqual(events(sb, "admin_game_ended")[0]["you"], "lost")
        got = events(sa, "admin_game_ended")[0]
        self.assertEqual(got["you"], "won")
        self.assertTrue(got["loser_name"])
        ha, hb = history(a.guest_id)[0], history(b.guest_id)[0]
        self.assertEqual((ha["result"], ha["forfeit"]), ("W", True))
        self.assertEqual((hb["result"], hb["abandoned"]), ("L", True))
        self.assertEqual(len(history(a.guest_id)), 1)
        # The finished game is listed and has its page.
        html = self.admin.get("/admin/games?q=" + a.guest_id[:12]).get_data(as_text=True)
        self.assertIn("forfeit", html)
        from services.admin_players import last_games
        key = last_games(a.guest_id)[0]["match_key"]
        page = self.admin.get(f"/admin/matches/{key}").get_data(as_text=True)
        self.assertIn("ended by an admin (forfeit)", page)
        self.assertIn("won by forfeit", page)

    def test_forfeit_needs_a_player_at_the_table_and_a_reason(self):
        _a, _b, _sa, _sb, room_id = self.table()
        self.assertIn("bad_input", self.end(room_id, outcome="forfeit", loser=Player().guest_id).headers["Location"])
        r = self.admin.post(f"/admin/games/{room_id}/end", data={"outcome": "cancel", "reason": ""})
        self.assertIn("need_reason", r.headers["Location"])
        self.assertIsNotNone(app.game_store.get(room_id))
        self.assertIn("gone", self.end("nope", outcome="cancel").headers["Location"])

    def test_a_bot_game(self):
        p = Player()
        room_id = p.post("/api/rooms/create-bot").get_json()["room_id"]
        from ui.sockets import _start_bot_game
        _start_bot_game(room_id, app.game_store)
        self.assertIn("Vs bots", self.admin.get("/admin/games").get_data(as_text=True))
        self.end(room_id, outcome="forfeit", loser=p.guest_id)
        h = history(p.guest_id, include_hidden=True)      # a bot game left before any score is not listed
        self.assertEqual((h[0]["result"], h[0]["abandoned"]), ("L", True))


class TwoVsTwoTests(TH.Base):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {**ENV, "ADMIN_USERNAME": "owner2v2"})
        env.start()
        self.addCleanup(env.stop)
        clear_admin_state()
        self.admin = AdminClient()
        self.assertEqual(self.admin.login().status_code, 302)

    def test_forfeit_a_team(self):
        players, room_id = self.friends_room(4)
        players[0].post(f"/api/t/{room_id}/start")
        for p in players:
            p.connect(room_id)
        seats = self.by_seat(players, room_id)
        self.step(room_id, seats)
        for p in players:
            p.drain()
        r = self.admin.post(f"/admin/games/{room_id}/end",
                            data={"outcome": "forfeit", "loser": seats[1].guest_id, "reason": "stuck"})
        self.assertIn("ended", r.headers["Location"])
        self.assertIsNone(self.room(room_id))
        self.assertFalse(T_tick_alive(room_id))
        for seat, p in seats.items():
            got = [e["args"][0] for e in p.drain() if e["name"] == "admin_game_ended"]
            self.assertEqual(got[0]["you"], "lost" if seat % 2 == 1 else "won", seat)
            h = self.history(p)[0]
            self.assertEqual(h["result"], "L" if seat % 2 == 1 else "W")
            self.assertEqual(h["abandoned"], seat == 1)
            self.assertEqual(h["forfeit"], seat % 2 == 0)

    def test_cancel(self):
        players, room_id = self.friends_room(4)
        players[0].post(f"/api/t/{room_id}/start")
        for p in players:
            p.connect(room_id)
        self.admin.post(f"/admin/games/{room_id}/end", data={"outcome": "cancel", "reason": "stuck"})
        for p in players:
            self.assertEqual(self.history(p), [])
            self.assertIn("admin_game_ended", p.names())


def T_tick_alive(room_id):
    return TH.T.tick(room_id)


if __name__ == "__main__":
    unittest.main()
