"""Part 3 of social-basics, online 2v2: a blocked player's emotes don't reach
me, and 2v2 matchmaking doesn't seat me at a table with them."""
import unittest

from team_helpers import Base, Player, T, web, store  # noqa: F401
from services import blocks


class TeamBlockTests(Base):
    def test_emotes_from_a_blocked_player_do_not_reach_me(self):
        players, room_id = self.friends_room(4)
        players[0].post(f"/api/t/{room_id}/start")
        for p in players:
            p.connect(room_id)
        seats = self.by_seat(players, room_id)
        self.assertIsNone(blocks.block(seats[0].guest_id, seats[1].guest_id))
        seats[1].sock.emit("t_quick", {"room_id": room_id, "id": "gg"})
        got = lambda p: [e["args"][0] for e in p.drain() if e["name"] == "t_quick"]  # noqa: E731
        self.assertEqual(got(seats[0]), [])                       # I blocked seat 1
        self.assertEqual(len(got(seats[2])), 1)                   # the others still see it
        self.assertEqual(len(got(seats[1])), 1)                   # the sender is not told

    def test_2v2_matchmaking_skips_tables_with_a_blocked_player(self):
        a, b, c = Player("BA"), Player("BB"), Player("BC")
        room_a = a.post("/api/t/quickmatch").get_json()["room_id"]
        self.assertIsNone(blocks.block(a.guest_id, b.guest_id))
        room_b = b.post("/api/t/quickmatch").get_json()["room_id"]
        self.assertNotEqual(room_b, room_a)                       # not seated with the player who blocked them
        self.assertIsNone(T.seat_of(self.room(room_a), b.guest_id))
        self.assertEqual(c.post("/api/t/quickmatch").get_json()["room_id"], room_a)


if __name__ == "__main__":
    unittest.main()
