"""Part 3 of social-basics: blocked players (services/blocks.py). A blocked
player can't send me friend requests, chat messages or emotes (I don't see
them; they aren't told), stops being my friend, and isn't matched with me in
random online games. Guests can block. Unblocking undoes it."""
from __future__ import annotations

import unittest
from unittest import mock

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from models.social import add_mutual_friends, get_friend_relation, is_friend
from services import blocks
from services.matchmaking import MatchmakingQueue
from ui import sockets


def save(p):
    assert p.post("/api/account/recovery", action="create").status_code == 200
    return p


def block(a, b):
    r = a.post("/api/blocks", guest_id=b.guest_id)
    assert r.status_code == 200, r.get_json()
    return r


def received(sock, name):
    return [e["args"][0] for e in sock.get_received() if e["name"] == name]


class BlockApiTests(WebTestCase):
    def test_guests_can_block_and_unblock(self):
        a, b = Player(), Player()
        b.post("/api/profile/name", name="Spammy")
        block(a, b)
        self.assertTrue(blocks.is_blocked(a.guest_id, b.guest_id))
        self.assertFalse(blocks.is_blocked(b.guest_id, a.guest_id))
        listed = a.http.get("/api/blocks").get_json()["blocked"]
        self.assertEqual([(x["guest_id"], x["display_name"]) for x in listed], [(b.guest_id, "Spammy")])
        html = a.http.get("/settings").get_data(as_text=True)
        self.assertIn('id="blocked-list"', html)
        self.assertIn(f'class="lobby-btn lobby-btn-ghost js-unblock" data-guest-id="{b.guest_id}"', html)
        self.assertEqual(a.post("/api/blocks/remove", guest_id=b.guest_id).status_code, 200)
        self.assertFalse(blocks.is_blocked(a.guest_id, b.guest_id))
        self.assertEqual(a.http.get("/api/blocks").get_json()["blocked"], [])
        self.assertIn('id="blocked-empty">', a.http.get("/settings").get_data(as_text=True))

    def test_bad_targets(self):
        a = Player()
        for gid, err in ((a.guest_id, "cannot_block_self"), ("bot", "invalid_player"), ("", "invalid_player"),
                         ("nobody-like-this", "invalid_player")):
            r = a.post("/api/blocks", guest_id=gid)
            self.assertEqual((r.status_code, r.get_json()["error"]), (400, err), gid)
        self.assertEqual(a.http.post("/api/blocks", json={"guest_id": Player().guest_id}).status_code, 403)  # CSRF

    def test_block_ends_the_friendship_and_pending_requests(self):
        a, b, c = save(Player()), save(Player()), save(Player())
        add_mutual_friends(a.guest_id, b.guest_id)
        self.assertEqual(c.post("/api/friends/add", guest_id=a.guest_id).status_code, 200)
        block(a, b)
        block(a, c)
        self.assertFalse(is_friend(a.guest_id, b.guest_id))
        self.assertEqual(a.http.get("/api/friends/list").get_json()["friends"], [])
        self.assertEqual(a.http.get("/api/friends/requests").get_json()["requests"], [])
        self.assertEqual(get_friend_relation(c.guest_id, a.guest_id)["status"], "none")
        a.post("/api/blocks/remove", guest_id=b.guest_id)
        self.assertFalse(is_friend(a.guest_id, b.guest_id))            # unblocking does not make friends again

    def test_player_card_says_blocked_and_has_both_buttons(self):
        a, b, room_id, _m = self.room_1v1()
        html = a.http.get(f"/play/{room_id}").get_data(as_text=True)
        self.assertIn('id="pp-block-btn"', html)
        self.assertIn('id="player-profile-report-btn"', html)          # Report stays
        self.assertFalse(a.http.get(f"/api/players/{b.guest_id}/summary").get_json()["blocked"])
        block(a, b)
        self.assertTrue(a.http.get(f"/api/players/{b.guest_id}/summary").get_json()["blocked"])
        self.assertFalse(b.http.get(f"/api/players/{a.guest_id}/summary").get_json()["blocked"])

    def test_account_deletion_clears_blocks(self):
        from services import moderation
        a, b = Player(), Player()
        block(a, b)
        block(b, a)
        moderation.delete_account(b.guest_id, reason="asked by the player", admin="owner", ip="127.0.0.1")
        self.assertEqual(blocks.listing(a.guest_id), [])
        self.assertEqual(blocks.blocked_ids(b.guest_id), set())

    def test_delete_my_account_removes_blocks_both_ways_and_retires_the_number(self):
        from services import player_numbers as N
        a, b, c = Player(), Player(), Player()
        block(b, a)                                    # b blocked a
        block(a, c)                                    # a blocked c
        number = N.for_guest(a.guest_id)
        self.assertEqual(N.lookup(number), a.guest_id)
        self.assertEqual(a.post("/api/account/delete", confirm="DELETE").status_code, 200)
        self.assertFalse(blocks.either(a.guest_id, b.guest_id))
        self.assertFalse(blocks.either(a.guest_id, c.guest_id))
        self.assertEqual(blocks.listing(b.guest_id), [])
        self.assertIsNone(N.lookup(number))            # retired: no longer found
        self.assertEqual(c.post("/api/friends/lookup", number=str(number)).get_json()["error"], "number_not_found")


class MergeTests(WebTestCase):
    def test_blocks_follow_a_merged_guest(self):
        from services import accounts
        src, dst, x, y = Player(), Player(), Player(), Player()
        block(src, x)                                  # src blocked x
        block(y, src)                                  # y blocked src
        add_mutual_friends(dst.guest_id, y.guest_id)
        accounts.merge(src.guest_id, dst.guest_id)
        self.assertTrue(blocks.is_blocked(dst.guest_id, x.guest_id))
        self.assertTrue(blocks.is_blocked(y.guest_id, dst.guest_id))
        self.assertEqual(blocks.blocked_ids(src.guest_id), set())
        self.assertFalse(is_friend(dst.guest_id, y.guest_id))    # y blocked the player: no friendship left


class FriendRequestTests(WebTestCase):
    def test_blocked_player_cannot_send_me_a_request_and_is_not_told(self):
        a, b = save(Player()), save(Player())
        block(a, b)
        sock = a.socket()
        sock.get_received()
        r = b.post("/api/friends/add", guest_id=a.guest_id)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["friend_status"], "pending_sent")       # looks sent
        self.assertEqual(get_friend_relation(a.guest_id, b.guest_id)["status"], "none")
        self.assertEqual(a.http.get("/api/friends/requests").get_json()["requests"], [])
        self.assertEqual(received(sock, "friend_request_received"), [])

    def test_by_number_too(self):
        from services import player_numbers as N
        a, b = save(Player()), save(Player())
        block(a, b)
        n = N.fmt(N.for_guest(a.guest_id))
        self.assertEqual(b.post("/api/friends/lookup", number=n).status_code, 200)
        self.assertEqual(b.post("/api/friends/add", number=n).status_code, 200)
        self.assertEqual(a.http.get("/api/friends/requests").get_json()["requests"], [])

    def test_i_must_unblock_before_adding(self):
        a, b = save(Player()), save(Player())
        block(a, b)
        r = a.post("/api/friends/add", guest_id=b.guest_id)
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "you_blocked"))
        a.post("/api/blocks/remove", guest_id=b.guest_id)
        self.assertEqual(a.post("/api/friends/add", guest_id=b.guest_id).status_code, 200)
        self.assertEqual(get_friend_relation(b.guest_id, a.guest_id)["status"], "pending_received")


class ChatAndEmoteTests(WebTestCase):
    def setUp(self):
        super().setUp()
        sockets._quick_chat_sent.clear()

    def table(self):
        a, b, room_id, _m = self.room_1v1()
        socks = [a.socket(), b.socket()]
        for s in socks:
            s.emit("game_join", {"room_id": room_id})
            s.get_received()
        return a, b, room_id, socks

    def test_chat_from_a_blocked_player_does_not_reach_me(self):
        a, b, room_id, (sa, sb) = self.table()
        block(a, b)
        sb.emit("room_chat", {"room_id": room_id, "message": "you are bad"})
        self.assertEqual(received(sa, "chat_message"), [])
        self.assertEqual([m["message"] for m in received(sb, "chat_message")], ["you are bad"])   # not told
        sa.emit("room_chat", {"room_id": room_id, "message": "gg"})
        self.assertEqual([m["message"] for m in received(sb, "chat_message")], ["gg"])           # one way only
        # Nor in the page's chat history.
        self.assertNotIn("you are bad", a.http.get(f"/play/{room_id}").get_data(as_text=True))
        self.assertIn("you are bad", b.http.get(f"/play/{room_id}").get_data(as_text=True))

    def test_unblock_lets_chat_through_again(self):
        a, b, room_id, (sa, sb) = self.table()
        block(a, b)
        a.post("/api/blocks/remove", guest_id=b.guest_id)
        sb.emit("room_chat", {"room_id": room_id, "message": "sorry"})
        got = received(sa, "chat_message")
        self.assertEqual([m["message"] for m in got], ["sorry"])
        self.assertEqual(got[0]["guest_id"], b.guest_id)                      # the name opens the card

    def test_emotes_from_a_blocked_player_do_not_reach_me(self):
        a, b, room_id, (sa, sb) = self.table()
        block(a, b)
        sb.emit("quick_chat", {"room_id": room_id, "id": "clap"})
        self.assertEqual(received(sa, "quick_chat"), [])
        self.assertEqual(received(sb, "quick_chat"), [{"seat": 1, "id": "clap"}])
        sa.emit("quick_chat", {"room_id": room_id, "id": "mabrouk"})
        self.assertEqual(received(sb, "quick_chat"), [{"seat": 0, "id": "mabrouk"}])


class MatchmakingTests(WebTestCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(app, "matchmaking_queue", MatchmakingQueue())
        p.start()
        self.addCleanup(p.stop)

    def quick(self, p):
        return p.post("/api/rooms/quickmatch").get_json()

    def test_not_matched_with_a_player_i_blocked(self):
        a, b, c = Player(), Player(), Player()
        block(a, b)
        first = self.quick(a)
        self.assertFalse(first.get("matched"))
        res = self.quick(b)
        self.assertFalse(res.get("matched"))                       # a is skipped: b waits at its own table
        self.assertNotEqual(res["room_id"], first["room_id"])
        res = self.quick(c)
        self.assertTrue(res.get("matched"))
        self.assertEqual(res["room_id"], first["room_id"])         # the oldest one c may play: a

    def test_nor_with_a_player_who_blocked_me(self):
        a, b = Player(), Player()
        block(b, a)
        self.assertFalse(self.quick(a).get("matched"))
        self.assertFalse(self.quick(b).get("matched"))

    def test_others_still_match(self):
        a, b = Player(), Player()
        self.quick(a)
        self.assertTrue(self.quick(b).get("matched"))

    def test_queue_skips_but_keeps_the_avoided_entry(self):
        q = MatchmakingQueue()
        q.enqueue("x", "X", "rx")
        q.enqueue("y", "Y", "ry")
        got = q.pop_opponent("me", avoid=lambda gid: gid == "x")
        self.assertEqual(got["guest_id"], "y")
        self.assertTrue(q.is_queued("x"))
        self.assertIsNone(q.pop_opponent("me", avoid=lambda gid: True))
        self.assertEqual(q.pop_opponent("me")["guest_id"], "x")


class LobbyCardTests(WebTestCase):
    def test_lobby_rows_carry_a_signed_ref_not_the_guest_id(self):
        a, b = Player(), Player()
        a.post("/api/profile/name", name="Host Hedi")
        a.post("/api/rooms/public")
        tables = b.http.get("/api/lobby/tables").get_json()
        row = next(t for t in tables["tables"] if t.get("host_name") == "Host Hedi")
        self.assertNotIn(a.guest_id, b.http.get("/api/lobby/tables").get_data(as_text=True))
        ref = row["host_ref"]
        self.assertTrue(ref.startswith("r."))
        card = b.http.get(f"/api/players/{ref}/summary").get_json()
        self.assertEqual(card["display_name"], "Host Hedi")
        self.assertNotIn(a.guest_id, b.http.get(f"/api/players/{ref}/summary").get_data(as_text=True))
        self.assertEqual(b.post("/api/blocks", guest_id=ref).status_code, 200)
        self.assertTrue(blocks.is_blocked(b.guest_id, a.guest_id))
        mine = next(t for t in a.http.get("/api/lobby/tables").get_json()["tables"] if t.get("mine"))
        self.assertEqual(mine["host_ref"], "")

    def test_a_forged_ref_is_refused(self):
        a = Player()
        self.assertEqual(a.http.get("/api/players/r.forged.value/summary").status_code, 400)
        self.assertEqual(a.post("/api/blocks", guest_id="r.forged.value").status_code, 400)

    def test_lobby_and_friends_pages_have_the_card(self):
        p = Player()
        for path in ("/lobby", "/friends"):
            html = p.http.get(path).get_data(as_text=True)
            self.assertIn('id="player-profile-modal"', html, path)
            self.assertIn('id="pp-block-btn"', html, path)
            self.assertIn('id="report-dialog"', html, path)


if __name__ == "__main__":
    unittest.main()
