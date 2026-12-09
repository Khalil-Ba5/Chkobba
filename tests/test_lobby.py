"""The lobby (Part 4): one list of 1v1 and 2v2 tables, your own table, the
create dialog, the Friends page, and ghost tables closing (15 s after the host
left the waiting screen, or after 10 minutes)."""
from __future__ import annotations

import json
import os
import re
from unittest import mock
from datetime import datetime, timedelta, timezone

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
import ui.team_online as team_online


def _ago(seconds: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()


def _tables(player):
    return player.http.get("/api/lobby/tables").get_json()["tables"]


def _edit(room_id, fn):
    blob = app.game_store.get(room_id)
    fn(blob)
    app.game_store.set(room_id, blob)


def _host_here(room_id):
    _edit(room_id, lambda b: b["players"][0].update(connected=True))


class LobbyListTests(WebTestCase):
    def setUp(self):
        super().setUp()
        app.matchmaking_queue._queue.clear()

    def test_one_list_with_1v1_and_2v2_tables(self):
        host, other = Player(), Player()
        # Lobby tables are online games: the target is the config value.
        with mock.patch.dict(os.environ, {"ONLINE_TARGET_POINTS": "21"}):
            r1 = host.post("/api/rooms/public", target_score=31).get_json()["room_id"]
        _host_here(r1)
        with mock.patch.dict(os.environ, {"ONLINE_TARGET_POINTS": "31"}):
            r2 = other.post("/api/t/public", target_score=11).get_json()["room_id"]
        rows = {t["room_id"]: t for t in _tables(Player())}
        self.assertEqual((rows[r1]["mode"], rows[r1]["target"], rows[r1]["seats_taken"], rows[r1]["seats_total"]),
                         ("1v1", 21, 1, 2))
        self.assertEqual((rows[r2]["mode"], rows[r2]["target"], rows[r2]["seats_taken"], rows[r2]["seats_total"]),
                         ("2v2", 31, 1, 4))
        for r in rows.values():
            self.assertGreaterEqual(r["waited_s"], 0)
            self.assertEqual(r["host_level"], 1)
            self.assertNotIn("host_id", r)                       # guest ids stay on the server
            self.assertFalse(r["mine"])

    def test_your_own_table_is_marked(self):
        host = Player()
        r1 = host.post("/api/rooms/public").get_json()["room_id"]
        _host_here(r1)
        mine = {t["room_id"]: t["mine"] for t in _tables(host)}
        self.assertTrue(mine[r1])

    def test_page_has_no_friends_card_and_no_play_to_rows(self):
        html = Player().http.get("/lobby").get_data(as_text=True)
        self.assertNotIn("lobby-friends", html)
        self.assertNotIn('name="lobby_target"', html)
        self.assertNotIn('name="friend_invite_target"', html)
        self.assertNotIn('name="target"', html)            # online target only: no choice
        self.assertIn("11-point game", html)                  # the create dialog says it
        for s in ('id="lobby-create-btn"', 'data-tab="all"', 'data-tab="1v1"', 'data-tab="2v2"',
                  'id="lobby-live"', 'id="lobby-empty"', 'id="lobby-find-btn"', 'class="site-footer"'):
            self.assertIn(s, html)
        self.assertIn("No open tables right now.", html)

    def test_rows_are_embedded_for_the_first_paint(self):
        host = Player()
        r1 = host.post("/api/rooms/public").get_json()["room_id"]
        _host_here(r1)
        html = Player().http.get("/lobby").get_data(as_text=True)
        data = json.loads(re.search(r'id="lobby-data">(.*?)</script>', html, re.S).group(1))
        self.assertIn(r1, [t["room_id"] for t in data])


class GhostTablesTests(WebTestCase):
    def setUp(self):
        super().setUp()
        app.matchmaking_queue._queue.clear()

    def public(self):
        host = Player()
        room_id = host.post("/api/rooms/public").get_json()["room_id"]
        return host, room_id

    def test_host_left_closes_after_the_grace(self):
        _host, room_id = self.public()
        _edit(room_id, lambda b: b["players"][0].update(connected=False, disc_at=_ago(5)))
        self.assertIn(room_id, [t["room_id"] for t in _tables(Player())])     # a reload: still open
        _edit(room_id, lambda b: b["players"][0].update(disc_at=_ago(16)))
        self.assertNotIn(room_id, [t["room_id"] for t in _tables(Player())])
        self.assertIsNone(app.game_store.get(room_id))

    def test_never_opened_its_page(self):
        _host, room_id = self.public()
        _edit(room_id, lambda b: b.update(created_at=_ago(20)))
        self.assertEqual(web.sweep_waiting_rooms(), 1)
        self.assertIsNone(app.game_store.get(room_id))

    def test_ten_minutes_even_with_the_host_there(self):
        _host, room_id = self.public()
        _edit(room_id, lambda b: (b.update(created_at=_ago(601)), b["players"][0].update(connected=True)))
        self.assertEqual(web.waiting_close_reason(app.game_store.get(room_id)), "expired")
        web.sweep_waiting_rooms()
        self.assertIsNone(app.game_store.get(room_id))

    def test_a_table_with_two_players_or_a_game_is_left_alone(self):
        host, room_id = self.public()
        Player().post(f"/api/rooms/{room_id}/join")
        _edit(room_id, lambda b: b["players"][0].update(connected=False, disc_at=_ago(60)))
        self.assertIsNone(web.waiting_close_reason(app.game_store.get(room_id)))

    def test_leaving_the_waiting_screen_starts_the_grace_and_a_reload_ends_it(self):
        host, room_id = self.public()
        sock = host.socket()
        sock.emit("game_join", {"room_id": room_id})
        p = app.game_store.get(room_id)["players"][0]
        self.assertTrue(p["connected"])
        self.assertNotIn("disc_at", p)
        sock.disconnect()
        p = app.game_store.get(room_id)["players"][0]
        self.assertFalse(p["connected"])
        self.assertIn("disc_at", p)
        again = host.socket()
        again.emit("game_join", {"room_id": room_id})
        p = app.game_store.get(room_id)["players"][0]
        self.assertTrue(p["connected"])
        self.assertNotIn("disc_at", p)

    def test_find_a_game_never_pairs_with_a_ghost(self):
        a, b = Player(), Player()
        ghost = a.post("/api/rooms/quickmatch").get_json()["room_id"]
        _edit(ghost, lambda bl: bl["players"][0].update(connected=False, disc_at=_ago(30)))
        res = b.post("/api/rooms/quickmatch").get_json()
        self.assertFalse(res["matched"])
        self.assertNotEqual(res["room_id"], ghost)
        self.assertIsNone(app.game_store.get(ghost))


class TeamLobbyTests(WebTestCase):
    def test_public_2v2_table_closes_after_ten_minutes(self):
        p = Player()
        with mock.patch.dict(os.environ, {"ONLINE_TARGET_POINTS": "21"}):
            room_id = p.post("/api/t/public").get_json()["room_id"]
        blob = team_online.load_room(room_id)
        self.assertEqual((blob["kind"], blob["target"]), ("online", 21))
        blob["seats"][0]["connected"] = True
        blob["created_ts"] -= team_online.WAITING_MAX + 1
        app.game_store.set(room_id, blob)
        self.assertNotIn(room_id, [t["room_id"] for t in team_online.open_tables()])
        self.assertFalse(team_online.tick(room_id))
        self.assertIsNone(team_online.load_room(room_id))

    def test_own_2v2_table_is_marked(self):
        p = Player()
        room_id = p.post("/api/t/public").get_json()["room_id"]
        rows = {t["room_id"]: t for t in _tables(p)}
        self.assertTrue(rows[room_id]["mine"])
        self.assertEqual(rows[room_id]["url"], f"/t/{room_id}")


class FriendsPageTests(WebTestCase):
    def test_friends_page_from_the_account_menu(self):
        p = Player()
        html = p.http.get("/lobby").get_data(as_text=True)
        self.assertRegex(html, r'<a href="/friends" class="hud-user-menu-item" id="hud-menu-friends"')
        page = p.http.get("/friends").get_data(as_text=True)
        self.assertIn('id="friends-hub-modal"', page)
        self.assertEqual(page.count('id="friends-hub-modal"'), 1)
        self.assertIn("friends-page", page)
        self.assertIn('class="site-footer"', page)
