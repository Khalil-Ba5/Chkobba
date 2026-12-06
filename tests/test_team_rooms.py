"""Online 2v2, part 2: friends rooms (seats, host tools, a full match)."""
import unittest

from team_helpers import Base, Player, T, web, store  # noqa: F401


class FriendsRoomTests(Base):
    def test_full_match_four_humans_scores_and_stats(self):
        players, room_id = self.friends_room(4)
        seats = self.by_seat(players, room_id)
        self.assertEqual(sorted(seats), [0, 1, 2, 3])
        self.assertEqual(seats[0], players[0], "the host sits at seat 0")
        self.assertEqual(seats[2], players[1], "the first friend is the host's partner")
        self.assertEqual(players[0].post(f"/api/t/{room_id}/start").status_code, 200)
        for p in players:
            p.connect(room_id)
        points = self.play_match(room_id, seats)
        g = T._game(self.room(room_id))
        self.assertEqual(g.match_scores, [sum(p[0] for p in points), sum(p[1] for p in points)])
        winner = g.match_winner
        self.assertGreaterEqual(g.match_scores[winner], 11)
        for seat, p in seats.items():
            h = self.history(p)
            self.assertEqual(len(h), 1, p.name)
            self.assertEqual(h[0]["category"], "online")
            self.assertEqual(h[0]["result"], "W" if seat % 2 == winner else "L")
            self.assertEqual((h[0]["my_score"], h[0]["opp_score"]),
                             (g.match_scores[seat % 2], g.match_scores[1 - seat % 2]))
        # Every page got the end of the match, with its own team first.
        for seat, p in seats.items():
            view = T.view_for(self.room(room_id), seat)
            self.assertTrue(view["match_over"])
            self.assertEqual(view["match_winner"], 0 if seat % 2 == winner else 1)
            self.assertEqual(view["match_scores"][0], g.match_scores[seat % 2])

    def test_two_humans_two_bots_host_moves_a_player(self):
        players, room_id = self.friends_room(2)
        host, friend = players
        watcher = Player("W")
        watcher.connect(room_id)                 # someone who opened the link
        friend.connect(room_id)
        self.assertEqual(T.seat_of(self.room(room_id), friend.guest_id), 2)
        for seat in (1, 3):
            r = host.post(f"/api/t/{room_id}/seat", action="bot", seat=seat, difficulty="easy")
            self.assertEqual(r.status_code, 200)
        self.assertEqual(friend.post(f"/api/t/{room_id}/seat", action="bot", seat=1).status_code, 403,
                         "only the host arranges seats")
        # The host moves the friend to the other team (seat 2 <-> seat 1).
        self.assertEqual(host.post(f"/api/t/{room_id}/seat", action="swap", a=2, b=1).status_code, 200)
        blob = self.room(room_id)
        self.assertEqual(T.seat_of(blob, friend.guest_id), 1)
        self.assertTrue(blob["seats"][2]["is_bot"] and blob["seats"][3]["is_bot"])
        # Everyone saw it live: the friend's own view puts the host on the other team.
        rooms = [e["args"][0]["room"] for e in friend.drain() if e["name"] == "t_room"]
        last = rooms[-1]
        self.assertEqual(last["seats"][0]["name"], "P1")
        host_rel = next(k for k, s in enumerate(last["seats"]) if s.get("name") == "P0")
        self.assertIn(host_rel, (1, 3), "the host is now an opponent")
        self.assertTrue(any(e["name"] == "t_room" for e in watcher.drain()))
        self.assertTrue(last["seats"][2]["is_bot"] and last["seats"][2]["difficulty"] == "easy")
        # Remove a bot and put it back; start only when the four seats are filled.
        host.post(f"/api/t/{room_id}/seat", action="remove_bot", seat=3)
        self.assertEqual(host.post(f"/api/t/{room_id}/start").get_json()["error"], "seats_empty")
        host.post(f"/api/t/{room_id}/seat", action="bot", seat=3, difficulty="hard")
        self.assertEqual(host.post(f"/api/t/{room_id}/start").status_code, 200)
        host.connect(room_id)
        self.set_target(room_id, 1)
        seats = self.by_seat(players, room_id)
        self.play_match(room_id, seats)
        for p in players:
            h = self.history(p)
            self.assertEqual(h[0]["category"], "bot", "a bot opponent: Vs bots stats")

    def test_leaving_before_the_start_and_host_cancel(self):
        players, room_id = self.friends_room(3)
        for p in players:
            p.connect(room_id)
        self.assertEqual(players[2].post(f"/api/t/{room_id}/leave").get_json()["result"], "left")
        self.assertIsNone(T.seat_of(self.room(room_id), players[2].guest_id))
        self.assertEqual(players[0].post(f"/api/t/{room_id}/leave").get_json()["result"], "closed")
        self.assertIsNone(self.room(room_id))
        self.assertIn("t_closed", players[1].names())

    def test_outsider_cannot_act(self):
        players, room_id = self.friends_room(4)
        players[0].post(f"/api/t/{room_id}/start")
        outsider = Player("X")
        outsider.connect(room_id)
        before = self.room(room_id)["game"]
        outsider.sock.emit("t_play", {"room_id": room_id, "hand_index": 0, "table_indices": []})
        outsider.sock.emit("t_next_round", {"room_id": room_id})
        outsider.sock.emit("t_quick", {"room_id": room_id, "id": "gg"})
        self.assertEqual(self.room(room_id)["game"], before)
        got = outsider.names()
        self.assertNotIn("t_state", got)
        self.assertNotIn("t_event", got)
        self.assertEqual(outsider.post(f"/api/t/{room_id}/join").status_code, 400)


if __name__ == "__main__":
    unittest.main()
