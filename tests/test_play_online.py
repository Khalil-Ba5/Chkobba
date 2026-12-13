"""Play online: one fixed target for random online games (ONLINE_TARGET_POINTS),
a remembered choice of 11, 21 or 31 for friends tables and games against bots."""
from __future__ import annotations

import os
import re
from unittest import mock

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
import ui.team_online as team_online
from services.stats import get_pref


def _target(env: str):
    """Set ONLINE_TARGET_POINTS for a block."""
    return mock.patch.dict(os.environ, {"ONLINE_TARGET_POINTS": env})


class OnlineTargetTests(WebTestCase):
    def setUp(self):
        super().setUp()
        app.matchmaking_queue._queue.clear()
        os.environ.pop("ONLINE_TARGET_POINTS", None)

    def test_config_value_and_fallbacks(self):
        self.assertEqual(web.online_target(), 11)
        for raw, want in (("21", 21), ("31", 31), ("15", 11), ("abc", 11), ("", 11)):
            with _target(raw):
                self.assertEqual(web.online_target(), want, raw)

    def test_1v1_matchmaking_ignores_the_client_target(self):
        a, b = Player(), Player()
        with _target("21"):
            room = a.post("/api/rooms/quickmatch", target_score=31).get_json()["room_id"]
            self.assertEqual(app.game_store.get(room)["target_score_mp"], 21)
            # A second player asking for another target still joins: one queue.
            res = b.post("/api/rooms/quickmatch", target_score=11).get_json()
        self.assertTrue(res.get("matched"))
        self.assertEqual(app.game_store.get(res["room_id"])["target_score_mp"], 21)

    def test_1v1_matchmaking_default_is_11(self):
        room = Player().post("/api/rooms/quickmatch", target_score=31).get_json()["room_id"]
        self.assertEqual(app.game_store.get(room)["target_score_mp"], 11)

    def test_2v2_matchmaking_uses_the_config_target(self):
        with _target("31"):
            room = Player().post("/api/t/quickmatch", target_score=11).get_json()["room_id"]
        self.assertEqual(team_online.load_room(room)["target"], 31)

    def test_lobby_tables_use_the_config_target(self):
        # 2v2 matchmaking fills lobby tables, so they share the online target.
        with _target("21"):
            r1 = Player().post("/api/rooms/public", target_score=31).get_json()["room_id"]
            r2 = Player().post("/api/t/public", target_score=31).get_json()["room_id"]
        self.assertEqual(app.game_store.get(r1)["target_score_mp"], 21)
        self.assertEqual(team_online.load_room(r2)["target"], 21)

    def test_home_shows_play_online_and_the_target(self):
        p = Player()
        with _target("21"):
            html = p.http.get("/").get_data(as_text=True)
        self.assertIn(">Play online</span>", html)
        self.assertIn('id="m-play-target"><span aria-hidden="true">21 pts</span><span class="sr-only">21-point game</span>', html)
        self.assertIn('id="online-target">21-point game<', html)
        fr = Player().http.get("/", headers={"Accept-Language": "fr"}).get_data(as_text=True)
        self.assertIn(">Jouer en ligne</span>", fr)
        self.assertIn(">Partie en 11 points<", fr)
        ar = Player().http.get("/", headers={"Accept-Language": "ar-TN"}).get_data(as_text=True)
        self.assertIn(">العب أونلاين</span>", ar)
        self.assertIn(">طرح على 11 نقطة<", ar)

class ChosenTargetTests(WebTestCase):
    def test_friends_1v1_uses_the_chosen_target_and_remembers_it(self):
        p = Player()
        room = p.post("/api/rooms/invite", target_score=21).get_json()["room_id"]
        self.assertEqual(app.game_store.get(room)["target_score_mp"], 21)
        self.assertEqual(get_pref(p.guest_id, "friends_target"), "21")

    def test_friends_2v2_uses_the_chosen_target_and_remembers_it(self):
        p = Player()
        room = p.post("/api/t/create", target_score=31).get_json()["room_id"]
        self.assertEqual(team_online.load_room(room)["target"], 31)
        self.assertEqual(get_pref(p.guest_id, "friends_target"), "31")

    def test_bots_1v1_uses_the_chosen_target_and_remembers_it(self):
        p = Player()
        p.http.post("/start", data={"_csrf_token": p.csrf, "target_score": 31})
        with p.http.session_transaction() as s:
            room_id = s["solo_room_id"]
        self.assertEqual(self.load(room_id).target_score, 31)
        self.assertEqual(get_pref(p.guest_id, "bots_target"), "31")

    def test_bots_2v2_uses_the_chosen_target_and_remembers_it(self):
        p = Player()
        p.http.post("/team/start", data={"_csrf_token": p.csrf, "target_score": 21})
        with p.http.session_transaction() as s:
            room_id = s["team_room_id"]
        self.assertEqual(web.TeamGame.load(room_id).target, 21)
        self.assertEqual(get_pref(p.guest_id, "bots_target"), "21")

    def test_a_bad_target_is_not_remembered(self):
        p = Player()
        p.post("/api/rooms/invite", target_score=99)
        self.assertEqual(get_pref(p.guest_id, "friends_target"), "11")
        self.assertEqual(p.post("/api/prefs", key="bots_target", value="15").status_code, 400)

    def test_choice_is_saved_and_preselected_in_the_sheets(self):
        p = Player()
        html = p.http.get("/").get_data(as_text=True)
        self.assertEqual(self._pressed(html), ["11", "11"])            # default 11
        self.assertTrue(p.post("/api/prefs", key="friends_target", value="31").get_json()["ok"])
        self.assertTrue(p.post("/api/prefs", key="bots_target", value="21").get_json()["ok"])
        html = p.http.get("/").get_data(as_text=True)
        self.assertEqual(self._pressed(html), ["31", "21"])
        # The script starts from the server's values, not from this browser.
        self.assertIn("friendsTarget: '31', practiceTarget: '21'", html)

    @staticmethod
    def _pressed(html):
        """The pressed target in the friends card, then in the bots card."""
        return re.findall(r'data-target="(\d+)" aria-pressed="true"', html)

    def test_invite_page_shows_the_target_before_joining(self):
        host, guest = Player(), Player()
        room = host.post("/api/rooms/invite", target_score=31).get_json()["room_id"]
        html = guest.http.get(f"/play/{room}").get_data(as_text=True)
        self.assertIn('id="confirm-join-room-btn"', html)                # not joined yet
        self.assertIn('id="join-target">1v1 · to 31<', html)

    def test_2v2_invite_page_shows_the_target_before_joining(self):
        host, guest = Player(), Player()
        room = host.post("/api/t/create", target_score=21).get_json()["room_id"]
        html = guest.http.get(f"/t/{room}").get_data(as_text=True)
        self.assertIn('id="t2-join"', html)
        self.assertIn("2v2 · to 21", html)
