"""Chaos test 10 (REPORT.md, connection hardening part 4): the messages that
end a game, and the daily claim, sent twice are counted once.

- 1v1 and 2v2: the move that ends the match arrives, its answer is lost, the
  page sends it again after the reconnect: one result per player.
- The daily reward claimed twice in a row, and from two devices at the same
  moment: one claim, its XP once.
"""
from __future__ import annotations

import threading

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from team_helpers import Base, T
from models.db import get_connection
from services.stats import summary


def _rows(sql, args):
    conn = get_connection()
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


class GameEndTwiceTests(WebTestCase):
    def test_the_last_move_sent_twice_is_one_result(self):
        a, b, room_id, manager = self.room_1v1()
        manager.match_scores = [12, 3]                     # this round ends the match
        st = manager.state
        while not (len(st.deck) == 0 and sum(len(p.hand) for p in st.players) == 1):
            manager._execute_human_move(st.legal_moves()[0], seat=st.current_player)
            st = manager.state
        seat = st.current_player
        players = (a, b)
        mover = players[seat]
        s = mover.socket()
        s.emit("game_join", {"room_id": room_id})
        mv = st.legal_moves()[0]
        payload = {"room_id": room_id, "card": web.card_to_data(mv.played_card),
                   "captures": [web.card_to_data(c) for c in mv.captured_cards], "action_id": "last-move"}
        self.assertEqual(s.emit("play_card", payload, callback=True), {"ok": True})
        s.disconnect()                                     # the answer never reached the page
        again = mover.socket()
        again.emit("game_join", {"room_id": room_id})
        self.assertEqual(again.emit("play_card", payload, callback=True), {"ok": True, "repeat": True})
        self.assertEqual(self.load(room_id).phase, web.GamePhase.MATCH_OVER)
        for p in players:
            online = summary(p.guest_id)["online"]
            self.assertEqual(online["wins"] + online["losses"] + online["draws"], 1, "one result per player")
            self.assertEqual(len(_rows("SELECT 1 FROM player_matches WHERE guest_id = ?", (p.guest_id,))), 1)


class GameEndTwice2v2Tests(Base):
    def test_the_last_move_sent_twice_is_one_result(self):
        players, room_id = self.friends_room(4)
        players[0].post(f"/api/t/{room_id}/start")
        for p in players:
            p.connect(room_id)
        seats = self.by_seat(players, room_id)
        blob = self.room(room_id)
        g = T._game(blob)
        g.match_scores = [12, 3]                           # this round ends the match
        T._put_game(blob, g)
        T._save(blob)
        while True:
            blob = self.room(room_id)
            g = T._game(blob)
            if len(g.state.deck) == 0 and sum(len(p.hand) for p in g.state.players) == 1:
                break
            T._apply(blob, g, g.state.legal_moves()[0], T._now())
        blob = self.room(room_id)
        g = T._game(blob)
        cur = g.state.current_player
        hi, ti = web._move_to_indices(g.state, g.state.legal_moves()[0], cur)
        payload = {"room_id": room_id, "hand_index": hi, "table_indices": ti,
                   "key": blob["clock"]["key"], "action_id": "t-last-move"}
        self.assertEqual(seats[cur].sock.emit("t_play", payload, callback=True), {"ok": True})
        seats[cur].sock.disconnect()                       # the answer was lost
        sock = seats[cur].connect(room_id)
        self.assertEqual(sock.emit("t_play", payload, callback=True), {"ok": True, "repeat": True})
        self.assertTrue(T._game(self.room(room_id)).match_over)
        counts = [len(_rows("SELECT 1 FROM player_matches WHERE guest_id = ?", (p.guest_id,))) for p in players]
        self.assertEqual(counts, [1, 1, 1, 1], "one result per player")


class DailyClaimTwiceTests(WebTestCase):
    def xp_rows(self, guest_id):
        return _rows("SELECT xp FROM daily_claims WHERE guest_id = ?", (guest_id,))

    def test_claimed_twice_in_a_row(self):
        p = Player()
        first = p.post("/api/daily/claim").get_json()
        second = p.post("/api/daily/claim").get_json()
        self.assertTrue(first["ok"] and not first["already"])
        self.assertTrue(second["ok"] and second["already"])
        self.assertEqual(second["xp"], 0)
        self.assertEqual(len(self.xp_rows(p.guest_id)), 1)

    def test_claimed_from_two_devices_at_once(self):
        from services import daily
        p = Player()
        p.post("/api/daily/claim")                         # (yesterday's would be a different day)
        conn = get_connection()
        conn.execute("DELETE FROM daily_claims WHERE guest_id = ?", (p.guest_id,))
        conn.commit()
        conn.close()
        go, out = threading.Barrier(2), []

        def claim():
            go.wait()
            out.append(daily.claim(p.guest_id))
        ts = [threading.Thread(target=claim) for _ in range(2)]
        [t.start() for t in ts]
        [t.join(10) for t in ts]
        self.assertEqual(sorted(bool(o.get("already")) for o in out), [False, True])
        self.assertEqual(sum(o.get("xp", 0) for o in out), out[0]["xp"] or out[1]["xp"])
        self.assertEqual(len(self.xp_rows(p.guest_id)), 1)
