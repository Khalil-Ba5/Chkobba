"""Admin players: search, page, ban / mute (enforced on the server), name
reset, test accounts, account deletion, and their audit entries."""
from __future__ import annotations

import json

from tests.admin_helpers import AdminTestCase, Player, app, audit_rows, unittest, web
from models import identity
from models.db import get_connection
from services.avatars import DEFAULT_PLAYER_AVATAR_KEY
from services import moderation
from services.stats import history, record_game


def names(sock):
    return [e["name"] for e in sock.get_received()]


class PlayersTestCase(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.admin = self.signed_in()

    def act(self, guest_id, action, **form):
        return self.admin.post(f"/admin/players/{guest_id}/{action}", data=form)

    def ban(self, p, **kw):
        form = {"kind": "ban", "category": "abusive_chat", "duration": "7d", "reason": "insults in chat", **kw}
        r = self.act(p.guest_id, "sanction", **form)
        self.assertEqual(r.status_code, 302)
        return r


class SearchTests(PlayersTestCase):
    def test_by_name_number_and_id(self):
        a, b = Player(), Player()
        a.post("/api/profile/name", name="Hamadi Zarrouk")
        b.post("/api/profile/name", name="#4242")
        c = Player()
        c.post("/api/profile/name", name="#4242")                      # two players share "#4242"
        html = self.admin.get("/admin/players?q=zarrou").get_data(as_text=True)
        self.assertIn("Hamadi Zarrouk", html)
        html = self.admin.get("/admin/players?q=%234242").get_data(as_text=True)
        self.assertIn(b.guest_id[:8], html)
        self.assertIn(c.guest_id[:8], html)
        html = self.admin.get("/admin/players?q=" + a.guest_id[:10]).get_data(as_text=True)
        self.assertIn("Hamadi Zarrouk", html)
        # Wildcards in a search are plain text: "%" matches no name here.
        self.assertNotIn(a.guest_id[:8], self.admin.get("/admin/players?q=%25").get_data(as_text=True))

    def test_filters(self):
        p = Player()
        self.ban(p)
        html = self.admin.get("/admin/players?filter=banned").get_data(as_text=True)
        self.assertIn(p.guest_id[:8], html)
        self.assertNotIn(p.guest_id[:8], self.admin.get("/admin/players?filter=muted").get_data(as_text=True))

    def test_player_page(self):
        p = Player()
        record_game(p.guest_id, match_key="pp:1", mode="1v1", category="online", opponents=["Zed"],
                    my_score=11, opp_score=7, result="W")
        html = self.admin.get(f"/admin/players/{p.guest_id}").get_data(as_text=True)
        for text in ("Internal id", p.guest_id, "Last 20 games", "Zed", "Bans and mutes", "Name changes",
                     "Friends", "Current streak"):
            self.assertIn(text, html)


class BanTests(PlayersTestCase):
    """Test 4: a banned player can't find a game, create or join a room, or chat."""

    def test_ban_blocks_http_and_sockets_and_unban_restores(self):
        host, banned = Player(), Player()
        room_id = host.post("/api/rooms/invite").get_json()["room_id"]
        t_room = host.post("/api/t/create").get_json()["room_id"]
        self.ban(banned)

        for url in ("/api/rooms/quickmatch", "/api/rooms/invite", "/api/rooms/public",
                    f"/api/rooms/{room_id}/join", "/api/t/create", "/api/t/quickmatch", f"/api/t/{t_room}/join"):
            r = banned.post(url)
            self.assertEqual(r.status_code, 403, url)
            body = r.get_json()
            self.assertEqual(body["error"], "banned")
            self.assertEqual(body["sanction"]["category"], "abusive_chat")
            self.assertTrue(body["sanction"]["ends_at"])
            self.assertNotIn("insults", json.dumps(body))                 # the admin's note stays private
        # Games against the bots stay open.
        self.assertEqual(banned.post("/api/rooms/create-bot").status_code, 200)

        sock = banned.socket()
        sock.get_received()
        sock.emit("t_join", {"room_id": t_room})
        got = sock.get_received()
        self.assertIn("sanction", [e["name"] for e in got])
        self.assertEqual(next(e for e in got if e["name"] == "sanction")["args"][0]["kind"], "ban")

        # The page tells them (js/notices.js shows it), in their language.
        html = banned.http.get("/lobby").get_data(as_text=True)
        self.assertRegex(html, r'"sanction": \{"category": "abusive_chat"')
        for lang, word in (("en", "Your account is suspended"), ("ar-TN", "الحساب متاعك موقوف")):
            bundle = banned.http.get(f"/i18n/{lang}.js").get_data(as_text=True)
            self.assertIn(word, bundle)

        # Unban: everything works again.
        r = self.act(banned.guest_id, "lift", kind="ban", reason="appeal accepted")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(banned.post(f"/api/rooms/{room_id}/join").status_code, 200)
        self.assertNotIn('"sanction": {', banned.http.get("/lobby").get_data(as_text=True))
        self.assertEqual([a["action"] for a in audit_rows(target_type="player", target_id=banned.guest_id)][:2],
                         ["unban", "ban"])

    def test_ban_stops_moves_chat_and_reactions_in_a_running_game(self):
        a, b, room_id, manager = self.room_1v1(starting_seat=1)
        sock = b.socket()
        sock.emit("game_join", {"room_id": room_id})
        sock.get_received()
        m = self.load(room_id)
        self.assertEqual(m.state.current_player, 1)                       # the banned player's turn
        move = m.state.legal_moves()[0]                                   # a move that would be played
        turn_key = app.game_store.get(room_id)["turn"]["key"]
        self.ban(b)
        # The ban ends the 1v1 at once (tests/test_ban_midgame.py); a move sent
        # afterwards is refused with the reason, and so are chat and reactions.
        self.assertIsNone(app.game_store.get(room_id))
        sock.get_received()
        sock.emit("play_card", {"room_id": room_id, "card": web.card_to_data(move.played_card),
                                "captures": [web.card_to_data(c) for c in move.captured_cards],
                                "turn_key": turn_key})
        sock.emit("room_chat", {"room_id": room_id, "message": "hello"})
        sock.emit("quick_chat", {"room_id": room_id, "id": "gg"})
        got = names(sock)
        self.assertNotIn("state_snapshot", got)
        self.assertNotIn("chat_message", got)
        self.assertNotIn("quick_chat", got)
        self.assertIn("sanction", got)
        self.assertIsNone(app.game_store.get(room_id), "no room was brought back")

    def test_a_ban_needs_a_reason_and_a_valid_end(self):
        p = Player()
        self.assertIn("need_reason", self.act(p.guest_id, "sanction", kind="ban", category="other",
                                              duration="7d", reason="").headers["Location"])
        self.assertIn("bad_input", self.act(p.guest_id, "sanction", kind="ban", category="other",
                                            duration="until", until="2001-01-01T00:00", reason="old").headers["Location"])
        self.assertIsNone(moderation.active(p.guest_id)["ban"])
        self.ban(p, duration="permanent")
        self.assertIsNone(moderation.active(p.guest_id)["ban"]["ends_at"])


class MuteTests(PlayersTestCase):
    """Test 5: muted, free chat is refused and quick reactions still work."""

    def test_mute(self):
        a, b, room_id, _m = self.room_1v1()
        sa = a.socket(); sa.emit("game_join", {"room_id": room_id})
        sb = b.socket(); sb.emit("game_join", {"room_id": room_id})
        sa.get_received(); sb.get_received()
        r = self.act(a.guest_id, "sanction", kind="mute", category="abusive_chat", duration="1d", reason="spam")
        self.assertEqual(r.status_code, 302)
        sa.get_received()
        sa.emit("room_chat", {"room_id": room_id, "message": "you are bad"})
        got = sa.get_received()
        self.assertIn("sanction", [e["name"] for e in got])
        self.assertIn({"code": "muted"}, [e["args"][0] for e in got if e["name"] == "error"])
        self.assertNotIn("chat_message", names(sb))
        sa.emit("quick_chat", {"room_id": room_id, "id": "gg"})
        self.assertIn("quick_chat", names(sb))
        # Muted is not banned: online play is still open.
        self.assertEqual(a.post("/api/rooms/invite").status_code, 200)
        self.act(a.guest_id, "lift", kind="mute", reason="ok now")
        sa.emit("room_chat", {"room_id": room_id, "message": "sorry"})
        self.assertIn("chat_message", names(sb))
        self.assertEqual([x["action"] for x in audit_rows(target_id=a.guest_id)][:2], ["unmute", "mute"])


class NameAndAccountTests(PlayersTestCase):
    """Test 6: reset name, delete account, test accounts."""

    def test_reset_name(self):
        p = Player()
        p.post("/api/profile/name", name="Rude Name", avatar_key="karim")
        self.assertEqual(self.act(p.guest_id, "reset-name", reason="offensive").status_code, 302)
        conn = get_connection()
        row = conn.execute("SELECT display_name, avatar_key FROM guests WHERE guest_id = ?", (p.guest_id,)).fetchone()
        conn.close()
        self.assertRegex(row["display_name"], r"^#\d{4}$")
        self.assertEqual(row["avatar_key"], DEFAULT_PLAYER_AVATAR_KEY)
        hist = moderation.name_history(p.guest_id)
        self.assertEqual((hist[0]["old_name"], hist[0]["changed_by"]), ("Rude Name", self.username))
        self.assertIsNone(hist[1]["changed_by"])                          # the player's own change
        entry = audit_rows("reset_name", target_id=p.guest_id)[0]
        self.assertIn("Rude Name", entry["old_value"])
        # Next page: the new name.
        self.assertIn(row["display_name"], p.http.get("/profile").get_data(as_text=True))

    def test_delete_account_keeps_other_players_history(self):
        a, b = Player(), Player()
        a.post("/api/profile/name", name="Leaving Soon")
        b.post("/api/profile/name", name="Stays")
        for p in (a, b):                                                  # friends need saved accounts
            p.post("/api/account/recovery", action="create")
        self.assertTrue(a.post("/api/friends/add", guest_id=b.guest_id).get_json()["ok"])
        self.assertTrue(b.post("/api/friends/respond", request_id=b.http.get("/api/friends/requests").get_json()["requests"][0]["request_id"], accept=True).get_json()["ok"])
        record_game(a.guest_id, match_key="del:1", mode="1v1", category="online", opponents=["Stays"],
                    my_score=11, opp_score=4, result="W")
        record_game(b.guest_id, match_key="del:1", mode="1v1", category="online", opponents=["Leaving Soon"],
                    my_score=4, opp_score=11, result="L")
        token = a.http.get_cookie("chk_id").value
        r = self.act(a.guest_id, "delete", reason="GDPR request", confirm_word="nope")
        self.assertIn("bad_input", r.headers["Location"])                 # the word must be typed
        r = self.act(a.guest_id, "delete", reason="GDPR request", confirm_word="DELETE")
        self.assertIn("deleted", r.headers["Location"])
        conn = get_connection()
        g = dict(conn.execute("SELECT * FROM guests WHERE guest_id = ?", (a.guest_id,)).fetchone())
        tokens = conn.execute("SELECT COUNT(*) FROM guest_tokens WHERE guest_id = ?", (a.guest_id,)).fetchone()[0]
        friends = conn.execute("SELECT COUNT(*) FROM guest_friends WHERE guest_id = ? OR friend_guest_id = ?",
                               (a.guest_id, a.guest_id)).fetchone()[0]
        conn.close()
        self.assertEqual(g["display_name"], moderation.DELETED_NAME)
        self.assertIsNone(g["avatar_key"])
        self.assertTrue(g["deleted_at"])
        self.assertEqual((tokens, friends), (0, 0))
        self.assertIsNone(identity.lookup(token))                         # signed out for good
        theirs = history(b.guest_id)
        self.assertEqual((theirs[0]["result"], theirs[0]["opponents"]), ("L", moderation.DELETED_NAME))
        self.assertEqual(history(a.guest_id)[0]["result"], "W")          # results stay, anonymous
        self.assertTrue(audit_rows("delete_account", target_id=a.guest_id))
        # The cookie of the deleted account now gives a brand-new guest.
        fresh = app.test_client()
        fresh.set_cookie("chk_id", token)
        fresh.get("/lobby")
        with fresh.session_transaction() as s:
            self.assertNotEqual(s.get("guest_id"), a.guest_id)

    def test_test_account_flag(self):
        p = Player()
        self.act(p.guest_id, "test", on="1", reason="my phone")
        html = self.admin.get("/admin/players?filter=test").get_data(as_text=True)
        self.assertIn(p.guest_id[:8], html)
        self.act(p.guest_id, "test", on="0", reason="done")
        self.assertEqual([x["new_value"] for x in audit_rows("test_account", target_id=p.guest_id)][:2],
                         ["false", "true"])


class PermissionTests(PlayersTestCase):
    def test_a_moderator_cannot_delete_or_mark_test(self):
        p = Player()
        conn = get_connection()
        conn.execute("UPDATE admin_sessions SET role = 'moderator'")
        conn.commit()
        conn.close()
        self.assertEqual(self.act(p.guest_id, "delete", reason="x" * 5, confirm_word="DELETE").status_code, 403)
        self.assertEqual(self.act(p.guest_id, "test", on="1", reason="nope").status_code, 403)
        self.assertEqual(self.ban(p).status_code, 302)                   # moderators may ban
        self.assertTrue(audit_rows("denied"))
        self.assertIsNone(moderation.history(p.guest_id)[0]["lifted_at"])


if __name__ == "__main__":
    unittest.main()
