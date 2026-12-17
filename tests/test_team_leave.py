"""Online 2v2, part 4: disconnects, leaving, rematch."""
import unittest

from team_helpers import Base, Player, T, web, store  # noqa: F401


class DisconnectTests(Base):
    def test_disconnect_then_bot_then_forfeit(self):
        players, room_id = self.friends_room(4)
        players[0].post(f"/api/t/{room_id}/start")
        for p in players:
            p.connect(room_id)
        seats = self.by_seat(players, room_id)
        gone = seats[1]
        gone.sock.disconnect()
        T.tick(room_id, self.clock.advance(1))
        self.assertNotIn("t_notice", seats[0].names(), "a reload is not announced")
        T.tick(room_id, self.clock.advance(T.DISCONNECT_NOTICE_AFTER))
        for seat in (0, 2, 3):
            notes = [e["args"][0] for e in seats[seat].drain() if e["name"] == "t_notice"]
            self.assertEqual(notes[-1]["kind"], "disconnected")
            self.assertEqual(notes[-1]["name"], gone.name)
            self.assertEqual(notes[-1]["seat"], (1 - seat) % 4)
        T.tick(room_id, self.clock.advance(T.reconnect_window(self.room(room_id))))
        blob = self.room(room_id)
        self.assertTrue(blob["seats"][1]["is_bot"])
        self.assertEqual(blob["seats"][1]["replaced"], gone.guest_id)
        notes = [e["args"][0] for e in seats[3].drain() if e["name"] == "t_notice"]
        self.assertEqual(notes[-1]["kind"], "replaced")
        h = self.history(gone)
        self.assertEqual((h[0]["result"], h[0]["abandoned"]), ("L", True))
        # The page they come back to says a bot took the seat.
        self.assertIn("the computer took your seat", gone.http.get(f"/t/{room_id}").get_data(as_text=True))
        # The rest of the match: the bot plays; the partner's result is marked.
        self.set_target(room_id, 1)
        del seats[1]
        self.play_match(room_id, seats)
        partner = self.history(seats[3])[0]
        self.assertTrue(partner["partner_left"])
        self.assertIn("Partner left", seats[3].http.get("/profile").get_data(as_text=True))
        self.assertFalse(self.history(seats[0])[0]["partner_left"])
        self.assertEqual(len(self.history(gone)), 1, "the leaver is recorded once")

    def test_back_in_time(self):
        players, room_id = self.friends_room(4)
        players[0].post(f"/api/t/{room_id}/start")
        for p in players:
            p.connect(room_id)
        seats = self.by_seat(players, room_id)
        seats[2].sock.disconnect()
        T.tick(room_id, self.clock.advance(5))
        seats[2].connect(room_id)
        self.assertIn("t_notice", seats[0].names())
        T.tick(room_id, self.clock.advance(T.reconnect_window(self.room(room_id)) + 5))
        self.assertFalse(self.room(room_id)["seats"][2]["is_bot"])


class RematchTests(Base):
    def finished(self, kind="friends"):
        players, room_id = self.friends_room(4)
        players[0].post(f"/api/t/{room_id}/start")
        for p in players:
            p.connect(room_id)
        self.set_target(room_id, 1)
        seats = self.by_seat(players, room_id)
        self.play_match(room_id, seats)
        self.assertEqual(self.room(room_id)["status"], "match_over")
        return players, room_id, seats

    def test_all_accept_starts_a_new_match(self):
        _players, room_id, seats = self.finished()
        for p in seats.values():
            p.sock.emit("t_rematch", {"room_id": room_id, "accept": True})
        blob = self.room(room_id)
        self.assertEqual((blob["status"], blob["match_no"]), ("active", 2))

    def test_one_declines_host_fills_with_a_bot(self):
        players, room_id, seats = self.finished()
        decliner = seats[3]
        for seat in (0, 1):
            seats[seat].sock.emit("t_rematch", {"room_id": room_id, "accept": True})
        decliner.sock.emit("t_rematch", {"room_id": room_id, "accept": False})
        blob = self.room(room_id)
        self.assertEqual(blob["status"], "waiting")
        self.assertIsNone(blob["seats"][3])
        self.assertIn("t_closed", decliner.names())
        self.assertIn("t_back_to_room", seats[2].names(), "the one still deciding stays in the room")
        host = players[0]
        self.assertEqual(host.post(f"/api/t/{room_id}/seat", action="bot", seat=3).status_code, 200)
        self.assertEqual(host.post(f"/api/t/{room_id}/start").status_code, 200)
        self.assertEqual(self.room(room_id)["status"], "active")

    def test_online_decline_closes_the_table(self):
        players = [Player(f"R{i}") for i in range(4)]
        room_id = [p.post("/api/t/quickmatch").get_json()["room_id"] for p in players][0]
        for p in players:
            p.connect(room_id)
        self.set_target(room_id, 1)
        seats = self.by_seat(players, room_id)
        self.play_match(room_id, seats)
        seats[0].sock.emit("t_rematch", {"room_id": room_id, "accept": True})
        seats[1].sock.emit("t_rematch", {"room_id": room_id, "accept": False})
        self.assertIsNone(self.room(room_id))
        self.assertIn("t_closed", seats[0].names())

    def test_no_answer_counts_as_no(self):
        _players, room_id, seats = self.finished()
        seats[0].sock.emit("t_rematch", {"room_id": room_id, "accept": True})
        T.tick(room_id, self.clock.advance(T.REMATCH_SECONDS + 10))
        blob = self.room(room_id)
        self.assertEqual(blob["status"], "waiting")
        self.assertEqual([s is not None for s in blob["seats"]], [True, False, False, False])


if __name__ == "__main__":
    unittest.main()
