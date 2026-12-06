"""Online 2v2, part 1: the shared match core (hidden hands, the clock, reactions)."""
import json
import unittest

from engine.game_state import Card, Rank, Suit
from engine.utils import card_to_str
from team_helpers import Base, Player, T, web, store  # noqa: F401


class HiddenHandTests(Base):
    def test_no_payload_carries_another_hand(self):
        """Cards in another player's hand (or in the deck) were never public:
        they must not appear anywhere in what a page received."""
        players, room_id = self.friends_room(4)
        players[0].post(f"/api/t/{room_id}/start")
        for p in players:
            p.connect(room_id)
        seats = self.by_seat(players, room_id)
        checked = 0
        for _ in range(30):                       # past the first re-deal
            self.step(room_id, seats)
            g = T._game(self.room(room_id))
            if g.state is None or self.room(room_id)["status"] != "active":
                break
            for seat, p in seats.items():
                p.drain()
                text = json.dumps([e["args"] for e in p.seen], ensure_ascii=False)
                hidden = [c for s in range(4) if s != seat for c in g.state.players[s].hand]
                hidden += list(g.state.deck)
                for c in hidden:
                    self.assertNotIn(f'"{card_to_str(c)}"', text, f"seat {seat} saw {c}")
                own = [card_to_str(c) for c in g.state.players[seat].hand]
                views = [e["args"][0]["view"] for e in p.seen if e["name"] in ("t_state", "t_event")]
                self.assertEqual(views[-1]["hand"], own)
                self.assertEqual(sorted(views[-1]["counts"]), ["1", "2", "3"])
                checked += 1
        self.assertGreater(checked, 50)

    def test_views_are_relative_to_each_seat(self):
        players, room_id = self.friends_room(4)
        players[0].post(f"/api/t/{room_id}/start")
        blob = self.room(room_id)
        g = T._game(blob)
        for viewer in range(4):
            v = T.view_for(blob, viewer)
            self.assertEqual(v["current_seat"], (g.state.current_player - viewer) % 4)
            self.assertEqual(v["seats"][0]["abs"], viewer)
            self.assertEqual(v["seats"][2]["abs"], (viewer + 2) % 4, "partner across")


class ClockTests(Base):
    def start4(self):
        players, room_id = self.friends_room(4)
        players[0].post(f"/api/t/{room_id}/start")
        for p in players:
            p.connect(room_id)
        return players, room_id, self.by_seat(players, room_id)

    def test_twelve_seconds_then_the_server_plays(self):
        _players, room_id, seats = self.start4()
        clock = self.room(room_id)["clock"]
        self.assertEqual(clock["deadline"] - clock["ready_at"], 12)
        cur = clock["seat"]
        T.tick(room_id, clock["deadline"] - 0.5)
        self.assertEqual(T._game(self.room(room_id)).moves_played, 0)
        T.tick(room_id, clock["deadline"] + T.TURN_GRACE + 0.1)
        g = T._game(self.room(room_id))
        self.assertEqual(g.moves_played, 1)
        self.assertEqual(g.last_action["seat"], cur)
        ev = [e for e in seats[cur].drain() if e["name"] == "t_event"][-1]["args"][0]["event"]
        self.assertTrue(ev["timed_out"])

    def test_celebration_pauses_the_clock(self):
        _players, room_id, seats = self.start4()
        seven = Card(Suit.DENARI, Rank.SEVEN)
        with store.room_lock(room_id):
            blob = self.room(room_id)
            g = T._game(blob)
            cur = g.state.current_player
            from ui.test_hooks import rig_state
            rig_state(g.state, {cur: [seven]}, [Card(Suit.CLUBS, Rank.SEVEN)])
            g.table_slots = web._tslot_populate(list(g.state.table_cards))
            T._put_game(blob, g)
            T._save(blob)
        now = self.clock.advance(1)
        hi = T._game(self.room(room_id)).state.players[cur].hand.index(seven)
        seats[cur].sock.emit("t_play", {"room_id": room_id, "hand_index": hi, "table_indices": [0]})
        blob = self.room(room_id)
        ev = [e for e in seats[cur].drain() if e["name"] == "t_event"][-1]["args"][0]["event"]
        self.assertTrue(ev["chkobba"] and ev["haya"])
        wait = blob["clock"]["ready_at"] - now
        self.assertGreaterEqual(wait, T._CAPTURE_ANIM + web.CHKOBBA_PAUSE_SECONDS)

    def test_every_view_carries_the_absolute_deadline(self):
        """Pages count down to the server's deadline, not to "now + remaining"."""
        _players, room_id, seats = self.start4()
        clock = self.room(room_id)["clock"]
        for later in (0, 3.7):
            for seat in range(4):
                turn = T.view_for(self.room(room_id), seat, self.clock() + later)["turn"]
                self.assertEqual(turn["deadline_ms"], int(round(clock["deadline"] * 1000)))
                self.assertEqual(turn["key"], clock["key"])
        # The same deadline whoever looks and whenever: only "remaining" shrinks.
        early = T.view_for(self.room(room_id), 0, self.clock())["turn"]["remaining"]
        late = T.view_for(self.room(room_id), 0, self.clock() + 3.7)["turn"]["remaining"]
        self.assertAlmostEqual(early - late, 3.7, places=1)

    def test_clock_sync_answers_with_server_time(self):
        import time
        _players, _room_id, seats = self.start4()
        before = time.time() * 1000
        r = seats[0].sock.emit("clock_sync", {}, callback=True)
        after = time.time() * 1000
        self.assertTrue(before - 1 <= r["t"] <= after + 1, r)

    def test_quick_reaction_names_the_sender(self):
        players, room_id, seats = self.start4()
        seats[1].sock.emit("t_quick", {"room_id": room_id, "id": "gg"})
        got = [e["args"][0] for e in seats[0].drain() if e["name"] == "t_quick"]
        self.assertEqual(got, [{"seat": 1, "name": seats[1].name, "id": "gg"}])
        got = [e["args"][0] for e in seats[3].drain() if e["name"] == "t_quick"]
        self.assertEqual(got[0]["seat"], 2, "seat 1 is across the table from seat 3")


if __name__ == "__main__":
    unittest.main()
