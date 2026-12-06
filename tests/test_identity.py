"""Guest identity: the chk_id cookie (models/identity.py, ui/app.py)."""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from models import identity
from models.db import get_connection


def guest_count() -> int:
    conn = get_connection()
    try:
        return conn.execute("SELECT COUNT(*) FROM guests").fetchone()[0]
    finally:
        conn.close()


def make_old_guest(name="Hamza") -> str:
    """A player from before chk_id: a guests row and some history, no token."""
    from models.guests import ensure_guest
    from services.stats import record_game
    import secrets
    gid = "old" + secrets.token_hex(14)
    ensure_guest(gid, display_name=name, profile_setup_done=1)
    record_game(gid, match_key="old:1", mode="solo", category="bot", opponents=["Bot"],
                my_score=11, opp_score=4, result="W")
    return gid


class TokenTests(unittest.TestCase):
    def test_tokens_are_long_random_and_stored_hashed(self):
        a, b = identity.new_token(), identity.new_token()
        self.assertNotEqual(a, b)
        self.assertGreaterEqual(len(a) * 6, 256)          # base64url: 6 bits a character
        raw = identity.issue("g-hash")
        conn = get_connection()
        rows = [dict(r) for r in conn.execute("SELECT * FROM guest_tokens WHERE guest_id = 'g-hash'")]
        conn.close()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["token_hash"], identity.hash_token(raw))
        self.assertNotIn(raw, str(rows))                   # the raw token is never stored
        self.assertEqual(identity.lookup(raw)["guest_id"], "g-hash")

    def test_wrong_malformed_and_expired_tokens(self):
        for bad in (None, "", "x", identity.new_token(), "é" * 43, "a" * 500):
            self.assertIsNone(identity.lookup(bad), bad)
        old = identity.issue("g-old", now=datetime.now(timezone.utc) - timedelta(days=366))
        self.assertIsNone(identity.lookup(old))

    def test_sliding_renewal_once_a_day(self):
        now = datetime.now(timezone.utc)
        raw = identity.issue("g-slide", now=now - timedelta(days=2))
        row = identity.lookup(raw)
        self.assertTrue(identity.renew_if_due(row, now=now))
        row2 = identity.lookup(raw)
        self.assertGreater(row2["expires_at"], row["expires_at"])
        self.assertFalse(identity.renew_if_due(row2, now=now + timedelta(hours=20)))
        self.assertTrue(identity.renew_if_due(row2, now=now + timedelta(days=1, minutes=1)))


class CookieTests(WebTestCase):
    def test_cookie_flags(self):
        client = app.test_client()
        r = client.get("/lobby")
        sc = [h for h in r.headers.getlist("Set-Cookie") if h.startswith("chk_id=")]
        self.assertEqual(len(sc), 1)
        low = sc[0].lower()
        for flag in ("httponly", "samesite=lax", "path=/", "max-age=31536000"):
            self.assertIn(flag, low)
        self.assertEqual(identity.lookup(client.get_cookie("chk_id").value)["guest_id"],
                         _session_guest(client))

    def test_same_guest_on_every_visit_without_the_session(self):
        p = Player()
        token = p.http.get_cookie("chk_id").value
        fresh = app.test_client()                    # a new session, same cookie
        fresh.set_cookie("chk_id", token)
        fresh.get("/profile")
        self.assertEqual(_session_guest(fresh), p.guest_id)

    def test_invalid_or_expired_cookie_gives_a_new_guest(self):
        p = Player()
        expired = identity.issue(p.guest_id, now=datetime.now(timezone.utc) - timedelta(days=400))
        for bad in ("not-a-real-token-but-long-enough-0000000000", expired):
            c = app.test_client()
            c.set_cookie("chk_id", bad)
            self.assertEqual(c.get("/lobby").status_code, 200)
            gid = _session_guest(c)
            self.assertTrue(gid)
            self.assertNotEqual(gid, p.guest_id)
            self.assertEqual(identity.lookup(c.get_cookie("chk_id").value)["guest_id"], gid)

    def test_renewal_sets_the_cookie_again(self):
        p = Player()
        raw = identity.issue(p.guest_id, now=datetime.now(timezone.utc) - timedelta(days=3))
        c = app.test_client()
        c.set_cookie("chk_id", raw)
        r = c.get("/lobby")
        self.assertTrue(any(h.startswith("chk_id=" + raw) for h in r.headers.getlist("Set-Cookie")))
        r = c.get("/lobby")                         # renewed today: not sent again
        self.assertFalse(any(h.startswith("chk_id=") for h in r.headers.getlist("Set-Cookie")))

    def test_lazy_creation(self):
        before = guest_count()
        c = app.test_client()
        self.assertEqual(c.get("/").status_code, 200)            # home page: no account yet
        self.assertIsNone(c.get_cookie("chk_id"))
        bot = app.test_client()
        bot.get("/lobby", headers={"User-Agent": "Googlebot/2.1 (+http://www.google.com/bot.html)"})
        bot.post("/start", data={"target_score": 11})             # no CSRF token: nothing made
        self.assertEqual(guest_count(), before)
        with c.session_transaction() as s:
            tok = s["_csrf_token"]
        c.post("/start", data={"target_score": 11, "_csrf_token": tok})   # a real action
        self.assertEqual(guest_count(), before + 1)
        self.assertIsNotNone(c.get_cookie("chk_id"))


class MigrationTests(WebTestCase):
    def test_old_session_guest_moves_to_the_cookie_once(self):
        gid = make_old_guest()
        c = app.test_client()
        with c.session_transaction() as s:              # the old mechanism: the signed session
            s["guest_id"] = gid
        c.set_cookie("chk_guest_token", web._make_restore_token(gid))
        r = c.get("/profile")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(_session_guest(c), gid)
        self.assertEqual(identity.lookup(c.get_cookie("chk_id").value)["guest_id"], gid)
        self.assertIsNone(c.get_cookie("chk_guest_token"))         # old identifier removed
        from models.guests import get_guest
        from services.stats import summary
        self.assertEqual(get_guest(gid)["display_name"], "Hamza")   # name kept
        self.assertEqual(summary(gid)["games"], 1)                  # history kept
        # Afterwards the session alone no longer proves anything.
        c.delete_cookie("chk_id")
        c.get("/lobby")
        self.assertNotEqual(_session_guest(c), gid)

    def test_old_signed_cookie_alone_also_moves(self):
        gid = "old2" + "0" * 28
        from models.guests import ensure_guest
        ensure_guest(gid, display_name="Rim", profile_setup_done=1)
        c = app.test_client()
        c.set_cookie("chk_guest_token", web._make_restore_token(gid))
        c.get("/lobby")
        self.assertEqual(_session_guest(c), gid)

    def test_localstorage_backup_is_exchanged_for_an_empty_guest_only(self):
        gid = make_old_guest("Sami")
        token = web._make_restore_token(gid)
        p = Player()                                      # a new, empty guest in this browser
        self.assertEqual(p.http.post("/api/identity/migrate", json={"token": token}).status_code, 403)
        r = p.post("/api/identity/migrate", token=token)
        self.assertTrue(r.get_json()["switched"])
        self.assertEqual(p.current_guest(), gid)
        self.assertEqual(identity.lookup(p.http.get_cookie("chk_id").value)["guest_id"], gid)
        # A player with games of their own is never replaced.
        q = Player()
        from services.stats import record_game
        record_game(q.guest_id, match_key="q:1", mode="solo", category="bot", opponents=["Bot"],
                    my_score=11, opp_score=2, result="W")
        self.assertFalse(q.post("/api/identity/migrate", token=token).get_json()["switched"])
        self.assertEqual(q.current_guest(), q.guest_id)


class SocketAuthTests(WebTestCase):
    def test_socket_uses_the_cookie(self):
        p = Player()
        sock = p.socket()
        self.assertTrue(sock.is_connected())
        sock.disconnect()

    def test_socket_without_cookie_is_refused_even_with_a_session(self):
        p = Player()
        c = app.test_client()
        with c.session_transaction() as s:              # a session naming someone, no cookie
            s["guest_id"] = p.guest_id
            s["idv2"] = 1
        sock = web.socketio.test_client(app, flask_test_client=c)
        self.assertFalse(sock.is_connected())

    def test_socket_with_another_players_cookie_is_that_player(self):
        a, b = Player(), Player()
        c = app.test_client()
        with c.session_transaction() as s:
            s["guest_id"] = a.guest_id                  # stale session copy
        c.set_cookie("chk_id", b.http.get_cookie("chk_id").value)
        sock = web.socketio.test_client(app, flask_test_client=c)
        self.assertTrue(sock.is_connected())
        self.assertIn(b.guest_id, _sockets()._guest_to_sid)
        sock.disconnect()


def _sockets():
    import ui.sockets as s
    return s


def _session_guest(client):
    with client.session_transaction() as s:
        return s.get("guest_id")


if __name__ == "__main__":
    unittest.main()
