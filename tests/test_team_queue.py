"""Online 2v2, part 3: matchmaking, the lobby, bots after the wait."""
import unittest

from team_helpers import Base, Player, T, web, store  # noqa: F401


class OnlineQueueTests(Base):
    def test_four_people_make_a_table(self):
        players = [Player(f"Q{i}") for i in range(4)]
        rooms = {p.post("/api/t/quickmatch").get_json()["room_id"] for p in players}
        self.assertEqual(len(rooms), 1)
        room_id = rooms.pop()
        blob = self.room(room_id)
        self.assertEqual(blob["status"], "active")
        self.assertEqual(sorted(T.seat_of(blob, p.guest_id) for p in players), [0, 1, 2, 3])
        self.assertTrue(all(T.counts_online(blob, s) for s in range(4)))

    def test_lobby_lists_open_tables(self):
        a, b = Player("L1"), Player("L2")
        room_id = a.post("/api/t/quickmatch").get_json()["room_id"]
        tables = b.http.get("/api/t/open").get_json()["tables"]
        self.assertEqual([(t["room_id"], t["open_seats"]) for t in tables if t["room_id"] == room_id],
                         [(room_id, 3)])
        self.assertIn(room_id, b.http.get("/lobby").get_data(as_text=True))
        self.assertEqual(b.post(f"/api/t/{room_id}/join").status_code, 200)
        self.assertEqual(T.seat_of(self.room(room_id), b.guest_id), 1)

    def test_bots_offered_after_20_s_and_stats_go_to_vs_bots(self):
        a, b = Player("O1"), Player("O2")
        room_id = a.post("/api/t/quickmatch").get_json()["room_id"]
        self.assertEqual(b.post("/api/t/quickmatch").get_json()["room_id"], room_id)
        a.connect(room_id)
        b.connect(room_id)
        self.assertEqual(a.post(f"/api/t/{room_id}/fill_bots").status_code, 400, "not offered yet")
        T.tick(room_id, self.clock() + T.BOT_OFFER_AFTER - 1)
        self.assertFalse(self.room(room_id).get("offer_bots"))
        T.tick(room_id, self.clock.advance(T.BOT_OFFER_AFTER))
        offers = [e["args"][0]["room"]["offer_bots"] for e in b.drain() if e["name"] == "t_room"]
        self.assertEqual(offers[-1], True)
        self.assertEqual(b.post(f"/api/t/{room_id}/fill_bots").status_code, 200)
        blob = self.room(room_id)
        self.assertEqual(blob["status"], "active")
        self.assertEqual(sum(1 for s in blob["seats"] if s["is_bot"]), 2)
        self.assertTrue(all(s["name"] for s in blob["seats"]))
        self.set_target(room_id, 1)
        self.play_match(room_id, self.by_seat([a, b], room_id))
        for p in (a, b):
            self.assertEqual(self.history(p)[0]["category"], "bot")


if __name__ == "__main__":
    unittest.main()
