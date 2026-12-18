"""The three 1v1 waiting screens (Part 3): Find a game, friends table and
public table; the timer; chat rules (free text only at friends tables, enforced
on the server); friends tables never listed in the lobby."""
from __future__ import annotations

import os
import re
import sys
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from ui import sockets
import ui.team_online as team_online

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _page(player, room_id, **args):
    q = "?" + "&".join(f"{k}={v}" for k, v in args.items()) if args else ""
    return player.http.get(f"/play/{room_id}{q}").get_data(as_text=True)


def _screen(html):
    return re.search(r'<div id="waiting-screen".*?<!-- ════════════════ GAME BOARD', html, re.S).group(0)


class WaitingKindsTests(WebTestCase):
    def setUp(self):
        super().setUp()
        app.matchmaking_queue._queue.clear()       # each test starts a fresh search

    def test_find_a_game(self):
        a = Player()
        with mock.patch.dict(os.environ, {"ONLINE_TARGET_POINTS": "21"}):
            room_id = a.post("/api/rooms/quickmatch").get_json()["room_id"]
        s = _screen(_page(a, room_id))
        self.assertIn('data-kind="search"', s)
        self.assertIn("1v1 · to 21", s)
        self.assertIn("Find a game", s)
        self.assertIn("Looking for an opponent…", s)
        self.assertIn('id="wait-bot-offer"', s)                 # shown by the script after 20 s
        self.assertIn("Invite a friend instead", s)
        self.assertNotIn('id="whatsapp-invite-btn"', s)          # no share box as main content
        self.assertLess(s.index('id="waiting-status-msg"'), s.index('id="cancel-room-btn"'))
        self.assertLess(s.index('id="cancel-room-btn"'), s.index('id="invite-instead-btn"'))

    def test_friends_table(self):
        a = Player()
        room_id = a.post("/api/rooms/invite").get_json()["room_id"]
        s = _screen(_page(a, room_id, copied=1))
        self.assertIn('data-kind="friends"', s)
        self.assertIn("Friends table", s)
        # WhatsApp first and biggest, copy second, the whole link shown.
        self.assertLess(s.index('id="whatsapp-invite-btn"'), s.index('id="copy-invite-btn"'))
        self.assertNotIn(f"/play/{room_id}</p>", s)        # the raw link is not printed (WhatsApp and Copy have it)
        self.assertRegex(s, rf'data-url="https?://[^"]+/play/{room_id}"')      # Copy link still has it
        self.assertRegex(s, r'id="wait-copied" role="status">Link copied ✓')
        self.assertIn('id="bot-instead-btn"', s)

    def test_public_table(self):
        a = Player()
        room_id = a.post("/api/rooms/public").get_json()["room_id"]
        s = _screen(_page(a, room_id))
        self.assertIn('data-kind="public"', s)
        self.assertIn("Your table is open in the lobby (1v1 · to 11). Waiting for a player…", s)
        self.assertIn('id="share-link-btn"', s)

    def test_no_joined_badge_under_your_own_picture(self):
        a, b = Player(), Player()
        room_id = a.post("/api/rooms/invite").get_json()["room_id"]
        self.assertNotIn("waiting-badge", _screen(_page(a, room_id)))
        b.post(f"/api/rooms/{room_id}/join")
        s = _screen(_page(a, room_id))
        wp0 = re.search(r'id="wp-0">(.*?)<div class="waiting-vs">', s, re.S).group(1)
        self.assertNotIn("waiting-badge", wp0)                   # me
        self.assertIn("waiting-badge joined", s)                 # the friend who joined
        wp1 = re.search(r'id="wp-1">(.*?)<div class="wait-status"', _screen(_page(b, room_id)), re.S).group(1)
        self.assertNotIn("waiting-badge", wp1)                   # seen by the friend: not under them

    def test_chat_hidden_until_someone_joins(self):
        a, b = Player(), Player()
        room_id = a.post("/api/rooms/invite").get_json()["room_id"]
        self.assertRegex(_screen(_page(a, room_id)), r'id="waiting-chat" hidden')
        b.post(f"/api/rooms/{room_id}/join")
        s = _screen(_page(a, room_id))
        self.assertNotRegex(s, r'id="waiting-chat" hidden')
        self.assertIn('id="chat-input"', s)                      # friends table: free text

    def test_no_text_box_at_random_or_public_tables(self):
        for url in ("/api/rooms/quickmatch", "/api/rooms/public"):
            a, b = Player(), Player()
            room_id = a.post(url).get_json()["room_id"]
            b.post(f"/api/rooms/{room_id}/join")
            s = _screen(_page(a, room_id))
            self.assertNotIn('id="chat-input"', s, url)
            self.assertIn('class="wait-quick"', s, url)


class TimerTests(WebTestCase):
    """The old screen counted from the phone's clock: a clock ahead of the
    server showed "Waiting - 3s". Now the server sends the seconds waited."""

    def _set_created(self, room_id, delta_s):
        blob = app.game_store.get(room_id)
        blob["created_at"] = (datetime.now(timezone.utc) + timedelta(seconds=delta_s)).isoformat()
        app.game_store.set(room_id, blob)

    def elapsed(self, player, room_id):
        return int(re.search(r'data-elapsed="(-?\d+)"', _page(player, room_id)).group(1))

    def test_server_elapsed_is_never_negative(self):
        a = Player()
        room_id = a.post("/api/rooms/invite").get_json()["room_id"]
        self._set_created(room_id, +30)                          # clocks disagree
        self.assertEqual(self.elapsed(a, room_id), 0)
        self._set_created(room_id, -75)
        self.assertIn(self.elapsed(a, room_id), (75, 76))
        self.assertIn('id="waiting-timer" class="waiting-timer">0:00<', _page(a, room_id))

    def test_seconds_since(self):
        self.assertEqual(web.seconds_since(None), 0)
        self.assertEqual(web.seconds_since("garbled"), 0)
        future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        self.assertEqual(web.seconds_since(future), 0)


def _chrome():
    sys.path.insert(0, os.path.join(ROOT, "tools", "perf"))
    import harness as H
    return H if os.path.exists(H.CHROME) else None


@unittest.skipUnless(_chrome(), "Chrome is not installed")
class TimerJsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.H = _chrome()
        cls.c = cls.H.browser(w=400, h=300)
        cls.c.js(open(os.path.join(ROOT, "ui", "static", "js", "wait-screen.js"), encoding="utf-8").read())

    @classmethod
    def tearDownClass(cls):
        cls.H.cleanup()

    def test_format(self):
        got = self.c.js("[0, 12, 59, 60, 75, 600, -3, NaN, 'x'].map(ChkWait.fmt).join(' ')")
        self.assertEqual(got, "0:00 0:12 0:59 1:00 1:15 10:00 0:00 0:00 0:00")

    def test_elapsed_uses_the_server_count_and_a_monotonic_clock(self):
        self.assertEqual(self.c.js("ChkWait.elapsed(10, 1000, 4500)"), 13)
        self.assertEqual(self.c.js("ChkWait.elapsed(-5, 1000, 500)"), 0)    # never negative


class ChatRulesTests(WebTestCase):
    def setUp(self):
        super().setUp()
        sockets._quick_chat_sent.clear()

    def pair(self, url):
        app.matchmaking_queue._queue.clear()
        a, b = Player(), Player()
        room_id = a.post(url).get_json()["room_id"]
        self.assertEqual(b.post(f"/api/rooms/{room_id}/join").status_code, 200)
        socks = [a.socket(), b.socket()]
        for s in socks:
            s.emit("game_join", {"room_id": room_id})
            s.get_received()
        return room_id, socks

    def received(self, sock, name):
        return [e["args"][0] for e in sock.get_received() if e["name"] == name]

    def test_free_text_rejected_at_random_and_public_tables(self):
        for url in ("/api/rooms/quickmatch", "/api/rooms/public"):
            room_id, (sa, sb) = self.pair(url)
            sa.emit("room_chat", {"room_id": room_id, "message": "hello"})
            self.assertIn({"code": "chat_friends_only"}, self.received(sa, "error"), url)
            self.assertEqual(self.received(sb, "chat_message"), [], url)
            self.assertFalse(app.game_store.get(room_id).get("chat"), url)

    def test_free_text_at_friends_tables(self):
        room_id, (sa, sb) = self.pair("/api/rooms/invite")
        sa.emit("room_chat", {"room_id": room_id, "message": "hello"})
        self.assertEqual([m["message"] for m in self.received(sb, "chat_message")], ["hello"])

    def test_quick_phrases_on_the_waiting_screen(self):
        room_id, (sa, sb) = self.pair("/api/rooms/public")
        app.game_store.get(room_id)  # still waiting: nobody started the game
        sa.emit("quick_chat", {"room_id": room_id, "id": "salam"})
        self.assertEqual(self.received(sb, "quick_chat"), [{"seat": 0, "id": "salam"}])

    def test_rematch_keeps_the_table_kind(self):
        blob = {"source": "matchmaking", "mode": "1v1"}
        self.assertFalse(web.free_chat_allowed(blob))
        self.assertTrue(web.free_chat_allowed({"mode": "1v1"}))   # older tables: friends


class FriendsTablesNotInLobbyTests(WebTestCase):
    def test_friends_tables_never_listed(self):
        app.matchmaking_queue._queue.clear()
        a = Player()
        friends_1v1 = a.post("/api/rooms/invite").get_json()["room_id"]
        search_1v1 = Player().post("/api/rooms/quickmatch").get_json()["room_id"]
        public_1v1 = Player().post("/api/rooms/public").get_json()["room_id"]
        friends_2v2 = Player().post("/api/t/create", target_score=11).get_json()["room_id"]
        html = Player().http.get("/lobby").get_data(as_text=True)
        self.assertNotIn(friends_1v1, html)
        self.assertNotIn(search_1v1, html)
        self.assertNotIn(friends_2v2, html)
        self.assertIn(public_1v1, html)
        self.assertNotIn(friends_2v2, [t["room_id"] for t in team_online.open_tables()])


if __name__ == "__main__":
    unittest.main()
