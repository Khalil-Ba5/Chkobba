"""A move sent again after a reconnect is played once (REPORT.md, connection
hardening part 4): the page keeps the move's action id when it resends it,
and the room remembers the ids of the moves it applied (saved with the room,
so also after a restart or on another instance)."""
from __future__ import annotations

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from team_helpers import Base, T
from services.game_store import PersistentGameStore


def _card(c):
    return web.card_to_data(c)


class Resend1v1Tests(WebTestCase):
    def game(self):
        a, b, room_id, manager = self.room_1v1()
        sa, sb = a.socket(), b.socket()
        sa.emit("game_join", {"room_id": room_id})
        sb.emit("game_join", {"room_id": room_id})
        seat = manager.state.current_player
        players, socks = (a, b), (sa, sb)
        return players[seat], socks[seat], seat, room_id, socks[1 - seat]

    def move_payload(self, room_id, action_id):
        m = web.GameManager.load(room_id, app.game_store)
        mv = m.state.legal_moves()[0]
        return {"room_id": room_id, "card": _card(mv.played_card),
                "captures": [_card(c) for c in mv.captured_cards], "action_id": action_id}

    def hand(self, room_id, seat):
        return len(web.GameManager.load(room_id, app.game_store).state.players[seat].hand)

    def test_the_first_send_arrived_but_the_answer_was_lost(self):
        mover, first, seat, room_id, other_sock = self.game()
        payload = self.move_payload(room_id, "move-1")
        before = self.hand(room_id, seat)
        other_sock.get_received()
        first.emit("play_card", payload)            # applied; its answer never reaches the page
        first.disconnect()
        self.assertEqual(self.hand(room_id, seat), before - 1)
        again = mover.socket()                      # the reconnect: join, then the same move again
        again.emit("game_join", {"room_id": room_id})
        ack = again.emit("play_card", payload, callback=True)
        self.assertEqual(ack, {"ok": True, "repeat": True})
        self.assertEqual(self.hand(room_id, seat), before - 1, "played once")
        played = [e for e in other_sock.get_received() if e["name"] == "card_played"]
        self.assertLessEqual(len(played), 1, "the opponent sees it once")

    def test_still_once_after_a_restart(self):
        mover, first, seat, room_id, _s = self.game()
        payload = self.move_payload(room_id, "move-2")
        before = self.hand(room_id, seat)
        first.emit("play_card", payload)
        first.disconnect()
        old = app.game_store
        from test_restart import _released
        _released()                                                  # the old instance let go
        app.game_store = PersistentGameStore(write_behind=False)     # the room only from the database
        self.addCleanup(setattr, app, "game_store", old)
        s = mover.socket()
        s.emit("game_join", {"room_id": room_id})
        self.assertEqual(s.emit("play_card", payload, callback=True), {"ok": True, "repeat": True})
        self.assertEqual(self.hand(room_id, seat), before - 1)

    def test_a_refused_move_is_answered_again(self):
        mover, _other, seat, room_id, _s = self.game()
        payload = dict(self.move_payload(room_id, "move-3"), turn_key="an-old-turn")
        s = mover.socket()
        s.emit("game_join", {"room_id": room_id})
        self.assertEqual(s.emit("play_card", payload, callback=True)["code"], "stale_turn")
        again = s.emit("play_card", payload, callback=True)
        self.assertFalse(again["ok"], "not 'already played': it never was")
        self.assertEqual(again["code"], "stale_turn")


class Resend2v2Tests(Base):
    def test_the_first_send_arrived_but_the_answer_was_lost(self):
        players, room_id = self.friends_room(4)
        players[0].post(f"/api/t/{room_id}/start")
        for p in players:
            p.connect(room_id)
        seats = self.by_seat(players, room_id)
        blob = self.room(room_id)
        g = T._game(blob)
        cur = g.state.current_player
        move = g.state.legal_moves()[0]
        hi, ti = web._move_to_indices(g.state, move, cur)
        payload = {"room_id": room_id, "hand_index": hi, "table_indices": ti,
                   "key": blob["clock"]["key"], "action_id": "t-move-1"}
        before = len(g.state.players[cur].hand)
        self.assertEqual(seats[cur].sock.emit("t_play", payload, callback=True), {"ok": True})
        seats[cur].sock.disconnect()                       # the answer was lost
        sock = seats[cur].connect(room_id)
        self.assertEqual(sock.emit("t_play", payload, callback=True), {"ok": True, "repeat": True})
        self.assertEqual(len(T._game(self.room(room_id)).state.players[cur].hand), before - 1)

    def test_a_refused_move_is_answered_again(self):
        players, room_id = self.friends_room(4)
        players[0].post(f"/api/t/{room_id}/start")
        for p in players:
            p.connect(room_id)
        seats = self.by_seat(players, room_id)
        g = T._game(self.room(room_id))
        idle = (g.state.current_player + 1) % 4
        payload = {"room_id": room_id, "hand_index": 0, "table_indices": [], "action_id": "t-move-2"}
        first = seats[idle].sock.emit("t_play", payload, callback=True)
        second = seats[idle].sock.emit("t_play", payload, callback=True)
        self.assertFalse(first["ok"])
        self.assertEqual(second, first)
