"""A player banned during a game (services/admin_games.end_for_ban, called by
moderation.sanction): 1v1 ends at once with a forfeit, 2v2 gets a bot."""
from __future__ import annotations

import unittest
from unittest import mock

from team_helpers import Base, Player as TeamPlayer, T, web  # noqa: F401
from admin_helpers import audit_rows
from services import moderation
from services.stats import history

app = web.app


def ban(guest_id):
    moderation.sanction(guest_id, "ban", category="abusive_chat", reason="insults in chat",
                        ends_at=None, admin="admin", ip="127.0.0.1")


class Browser:
    def __init__(self):
        self.http = app.test_client()
        self.http.get("/lobby")
        with self.http.session_transaction() as s:
            s.setdefault("_csrf_token", "tok")
            self.csrf, self.guest_id = s["_csrf_token"], s["guest_id"]
        self.sock = None

    def post(self, url, **body):
        return self.http.post(url, json={"_csrf_token": self.csrf, **body})

    def join(self, room_id):
        self.sock = web.socketio.test_client(app, flask_test_client=self.http)
        self.sock.emit("game_join", {"room_id": room_id})
        self.sock.get_received()


def _ended(sock):
    return [e["args"][0] for e in sock.get_received() if e["name"] == "admin_game_ended"]


class Ban1v1Tests(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(web.socketio, "start_background_task")
        p.start()
        self.addCleanup(p.stop)

    def test_1v1_ends_with_a_forfeit_for_the_banned_player(self):
        a, b = Browser(), Browser()
        room_id = a.post("/api/rooms/invite").get_json()["room_id"]
        self.assertEqual(b.post(f"/api/rooms/{room_id}/join").status_code, 200)
        m = web.GameManager.create_mp(room_id, 11, app.game_store, 0)
        m.commit_opening_cut_choice(True, 0)
        a.join(room_id)
        b.join(room_id)

        ban(b.guest_id)

        self.assertIsNone(app.game_store.get(room_id), "the game ended at once")
        won, lost = _ended(a.sock), _ended(b.sock)
        self.assertEqual(won[-1]["outcome"], "banned")
        self.assertEqual(won[-1]["you"], "won")
        self.assertEqual(lost[-1]["you"], "lost")
        ha, hb = history(a.guest_id)[0], history(b.guest_id)[0]
        self.assertEqual(ha["result"], "W")
        self.assertEqual((hb["result"], hb["abandoned"]), ("L", True))
        rows = audit_rows("end_game", target_id=room_id)
        self.assertEqual(rows[0]["reason"], "player banned")

    def test_a_game_against_the_bot_stays_open(self):
        p = Browser()
        room_id = p.post("/api/rooms/create-bot").get_json()["room_id"]
        web.GameManager.create(room_id, 11, app.game_store)
        ban(p.guest_id)
        self.assertIsNotNone(app.game_store.get(room_id))

    def test_texts_exist_in_every_language(self):
        import json
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        for lang in ("en", "fr", "ar-TN"):
            d = json.loads((root / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
            for text in (d["moderation"]["opp_banned_title"], d["moderation"]["opp_banned_won"],
                         d["t2"]["banned_bot"], d["t2"]["closed"]["banned"]):
                self.assertTrue(text.strip(), lang)


class Ban2v2Tests(Base):
    def test_a_bot_takes_the_seat_and_the_match_goes_on(self):
        players, room_id = self.friends_room(4)
        self.assertEqual(players[0].post(f"/api/t/{room_id}/start").status_code, 200)
        for p in players:
            p.connect(room_id)
        seats = self.by_seat(players, room_id)
        gone = seats[1]
        for p in seats.values():
            p.drain()

        ban(gone.guest_id)

        blob = self.room(room_id)
        self.assertTrue(blob["seats"][1]["is_bot"])
        self.assertEqual(blob["left"]["1"], gone.guest_id)
        for seat in (0, 2, 3):
            notes = [e["args"][0] for e in seats[seat].drain() if e["name"] == "t_notice"]
            self.assertEqual((notes[-1]["kind"], notes[-1]["reason"], notes[-1]["name"]),
                             ("replaced", "banned", gone.name))
        closed = [e["args"][0] for e in gone.drain() if e["name"] == "t_closed"]
        self.assertEqual(closed, [{"reason": "banned"}])
        h = self.history(gone)
        self.assertEqual((h[0]["result"], h[0]["abandoned"]), ("L", True))
        # The rest of the match is played with the bot.
        self.set_target(room_id, 1)
        del seats[1]
        self.play_match(room_id, seats)
        self.assertEqual(self.room(room_id)["status"], "match_over")
        self.assertEqual(len(self.history(seats[0])), 1)


if __name__ == "__main__":
    unittest.main()
