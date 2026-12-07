"""Admin sign-in, sessions, CSRF and access (services/admin_auth.py, ui/admin.py)."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from unittest import mock

from tests.admin_helpers import (
    AdminClient, AdminTestCase, ENV, Player, admin_urls, app, audit_rows, current_code, unittest, web,
)
from models.db import get_connection
from services import admin_auth, totp


class TotpTests(unittest.TestCase):
    def test_rfc6238_vector(self):
        # RFC 6238 appendix B, SHA-1, secret "12345678901234567890", T = 59 s -> 94287082 (8 digits).
        import base64
        secret = base64.b32encode(b"12345678901234567890").decode()
        self.assertEqual(totp.code(secret, 59 // 30), "287082")        # its last 6 digits
        self.assertEqual(totp.match(secret, "287082", now=59), 1)
        self.assertEqual(totp.match(secret, "287082", now=59 + 30), 1)  # one step of drift
        self.assertIsNone(totp.match(secret, "287082", now=59 + 90))
        for bad in ("", "12345", "abcdef", "2870820"):
            self.assertIsNone(totp.match(secret, bad, now=59))


class DisabledTests(unittest.TestCase):
    """Test 1: without the three variables, every /admin URL is a 404."""

    def test_every_admin_url_is_404_without_the_variables(self):
        urls = admin_urls()
        self.assertGreater(len(urls), 3)
        for missing in (list(ENV), ["ADMIN_USERNAME"], ["ADMIN_PASSWORD_HASH"], ["ADMIN_TOTP_SECRET"]):
            env = {k: v for k, v in ENV.items() if k not in missing}
            with mock.patch.dict(os.environ, env, clear=False):
                for k in missing:
                    os.environ.pop(k, None)
                c = app.test_client()
                for url, methods in urls:
                    for m in methods:
                        r = c.open(url, method=m)
                        self.assertEqual(r.status_code, 404, (missing, m, url))

    def test_a_bad_hash_or_secret_also_turns_it_off(self):
        for k, v in (("ADMIN_PASSWORD_HASH", "plain-text"), ("ADMIN_TOTP_SECRET", "not base32 !!")):
            with mock.patch.dict(os.environ, {**ENV, k: v}):
                self.assertFalse(admin_auth.enabled())
                self.assertEqual(app.test_client().get("/admin/login").status_code, 404)


class LoginTests(AdminTestCase):
    def test_right_password_and_code_signs_in(self):
        c = AdminClient()
        r = c.login()
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/admin/"))
        page = c.get("/admin/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Dashboard", page.get_data(as_text=True))
        self.assertEqual(len([r for r in audit_rows("login_success") if r["admin"] == self.username]), 1)

    def test_cookie_flags(self):
        c = AdminClient()
        r = c.login()
        sc = [h for h in r.headers.getlist("Set-Cookie") if h.startswith("chk_admin=")][0].lower()
        for flag in ("httponly", "samesite=strict", "path=/admin"):
            self.assertIn(flag, sc)
        with mock.patch.object(web, "IS_PRODUCTION", True):
            r2 = AdminClient().login()
            sc2 = [h for h in r2.headers.getlist("Set-Cookie") if h.startswith("chk_admin=")][0].lower()
            self.assertIn("secure", sc2)
        # Never the players' cookie.
        self.assertNotIn("chk_id", " ".join(r.headers.getlist("Set-Cookie")))

    def test_wrong_password_wrong_name_and_wrong_code_all_say_the_same(self):
        bodies = []
        for kw, code in (({"password": "nope"}, None), ({"username": "root"}, None), ({}, "000000")):
            c = AdminClient()
            r1 = c.password_step(**kw)
            self.assertEqual(r1.status_code, 302)                 # always on to the code page
            r = c.code_step(code)
            self.assertEqual(r.status_code, 401)
            body = r.get_data(as_text=True)
            self.assertIn("Invalid login", body)
            bodies.append(body.count("Invalid login"))
            self.assertEqual(c.get("/admin/").status_code, 302)  # not signed in
        self.assertEqual(len(set(bodies)), 1)
        fails = audit_rows("login_failed")
        self.assertEqual(len([f for f in fails if f["admin"] in (self.username, "root")]), 3)
        self.assertTrue(all(f["ip"] for f in fails[:3]))

    def test_code_cannot_be_skipped(self):
        c = AdminClient()
        c.password_step()
        self.assertEqual(c.get("/admin/").status_code, 302)
        self.assertEqual(c.http.post("/admin/login/code", data={}).status_code, 400)
        self.assertEqual(c.get("/admin/").status_code, 302)

    def test_a_code_works_once(self):
        first = AdminClient()
        first.login()
        code = current_code()
        again = AdminClient()
        again.password_step()
        r = again.code_step(code)
        self.assertEqual(r.status_code, 401)

    def test_lockout_per_ip_and_per_username(self):
        bad = AdminClient()
        for _ in range(5):
            bad.password_step(password="wrong")
            bad.code_step()
        # Right password, same IP: refused before the code page.
        self.assertEqual(bad.password_step().status_code, 429)
        self.assertEqual(bad.get("/admin/").status_code, 302)
        self.assertTrue(audit_rows("login_locked"))
        # Another IP but the same username: locked too.
        self.assertEqual(AdminClient().password_step().status_code, 429)
        # Another username from a fresh IP is not affected.
        self.assertEqual(AdminClient().password_step(username="nobody").status_code, 302)
        # Once the 15-minute window has passed (it starts after the failures).
        soon = (datetime.now(timezone.utc) + timedelta(seconds=5)).isoformat(timespec="seconds")
        with mock.patch("models.admin.ago_iso", lambda **d: soon):
            self.assertEqual(AdminClient().login().headers["Location"][-7:], "/admin/")

    def test_login_form_needs_its_csrf_token(self):
        c = AdminClient()
        r = c.http.post("/admin/login", data={"username": "owner", "password": "x"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Invalid login", r.get_data(as_text=True))


class SessionTests(AdminTestCase):
    def _age(self, **delta):
        """Move every session's times back."""
        conn = get_connection()
        t = (datetime.now(timezone.utc) - timedelta(**delta)).isoformat(timespec="seconds")
        conn.execute("UPDATE admin_sessions SET last_seen_at = ?", (t,))
        conn.commit()
        conn.close()

    def test_idle_for_30_minutes_ends_the_session(self):
        c = self.signed_in()
        self._age(minutes=29)
        self.assertEqual(c.get("/admin/").status_code, 200)
        self._age(minutes=31)
        self.assertEqual(c.get("/admin/").status_code, 302)

    def test_eight_hours_at_most(self):
        c = self.signed_in()
        conn = get_connection()
        conn.execute("UPDATE admin_sessions SET created_at = ?",
                     ((datetime.now(timezone.utc) - timedelta(hours=8, minutes=1)).isoformat(timespec="seconds"),))
        conn.commit()
        conn.close()
        self.assertEqual(c.get("/admin/").status_code, 302)

    def test_logout(self):
        c = self.signed_in()
        self.assertEqual(c.post("/admin/logout").status_code, 302)
        self.assertEqual(c.get("/admin/").status_code, 302)
        self.assertTrue(audit_rows("logout"))

    def test_post_without_csrf_is_refused(self):
        c = self.signed_in()
        self.assertEqual(c.post("/admin/logout", csrf=False).status_code, 403)
        self.assertEqual(c.http.post("/admin/logout", data={"_csrf": "forged"}).status_code, 403)
        self.assertEqual(c.get("/admin/").status_code, 200)          # still signed in

    def test_admin_pages_are_not_indexed_or_cached(self):
        c = self.signed_in()
        for r in (c.get("/admin/"), AdminClient().get("/admin/login")):
            self.assertIn("noindex", r.headers["X-Robots-Tag"])
            self.assertEqual(r.headers["Cache-Control"], "no-store")
            self.assertIn("frame-ancestors 'none'", r.headers["Content-Security-Policy"])

    def test_changing_the_owner_ends_old_sessions(self):
        c = self.signed_in()
        with mock.patch.dict(os.environ, {"ADMIN_USERNAME": "someone-else"}):
            self.assertEqual(c.get("/admin/").status_code, 302)


class GuestAccessTests(AdminTestCase):
    """Test 3 (sign-in part): a player's cookies give nothing in /admin."""

    def test_a_guest_cannot_open_any_admin_url(self):
        p = Player()
        for url, methods in admin_urls():
            if url in ("/admin/login", "/admin/login/code") or url == "/admin/cleanup":
                continue
            for m in methods:
                r = p.http.open(url, method=m, json={"_csrf": p.csrf, "_csrf_token": p.csrf})
                self.assertIn(r.status_code, (302, 401, 403, 404), (m, url))
                if r.status_code == 302:
                    self.assertIn("/admin/login", r.headers["Location"])
                self.assertNotIn(b"Dashboard", r.data)

    def test_admin_pages_never_make_a_guest(self):
        c = AdminClient()
        c.get("/admin/login")
        self.assertNotIn("chk_id", " ".join(c.get("/admin/login").headers.getlist("Set-Cookie")))

    def test_no_admin_websocket_events_exist(self):
        handlers = web.socketio.server.handlers.get("/", {})
        self.assertFalse([e for e in handlers if "admin" in e.lower()], handlers.keys())

    def test_the_public_site_never_links_to_admin(self):
        p = Player()
        for url in ("/", "/lobby", "/profile"):
            self.assertNotIn("/admin", p.http.get(url).get_data(as_text=True), url)


if __name__ == "__main__":
    unittest.main()
