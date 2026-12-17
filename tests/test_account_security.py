"""Saved accounts, part 7: security. A new identity token when a guest becomes
a saved account, CSRF on every account endpoint, the sign-in rate limit, and
the audit trail (link, unlink, sign-in, merge, recovery code)."""
from __future__ import annotations

import os
from unittest import mock

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from tests.admin_helpers import audit_rows
from tests.oauth_helpers import fake_facebook, fake_google, fb_sign_in, sign_in, start
from models import identity
from services import accounts, rate_limit


def token(p):
    c = p.http.get_cookie("chk_id")
    return c.value if c else None


class TokenTests(WebTestCase):
    def test_new_token_when_saved_with_google(self):
        p = Player()
        old = token(p)
        with fake_google() as fg:
            sign_in(p, fg)
        self.assertTrue(accounts.is_saved(p.guest_id))
        new = token(p)
        self.assertNotEqual(new, old)
        self.assertIsNone(identity.lookup(old))                      # a copied guest token opens nothing
        self.assertEqual(identity.lookup(new)["guest_id"], p.guest_id)
        self.assertEqual(p.current_guest(), p.guest_id)               # same player, nothing moved

    def test_new_token_when_saved_with_a_code_then_not_again(self):
        p = Player()
        old = token(p)
        self.assertEqual(p.post("/api/account/recovery", action="create").status_code, 200)
        saved = token(p)
        self.assertNotEqual(saved, old)
        self.assertIsNone(identity.lookup(old))
        self.assertEqual(p.current_guest(), p.guest_id)
        self.assertEqual(p.post("/api/profile/name", name="Still Me").status_code, 200)  # CSRF still fine
        with fake_facebook() as fb:
            fb_sign_in(p, fb)                                         # a second method: already saved
        self.assertEqual(token(p), saved)


class CsrfTests(WebTestCase):
    JSON_POSTS = [("/api/account/prompt", {"action": "dismiss"}),
                  ("/api/account/results-prompt", {}),
                  ("/api/account/unlink", {"method": "google"}),
                  ("/api/account/photo", {"choice": "keep"}),
                  ("/api/account/choose", {"choice": "cancel"}),
                  ("/api/account/recovery", {"action": "create"}),
                  ("/api/account/recovery/use", {"code": "K7Q2-M4P9-XR3T"})]

    def test_every_account_endpoint_needs_the_token(self):
        p = Player()
        for url, body in self.JSON_POSTS:
            for bad in ({}, {"_csrf_token": "wrong"}):
                r = p.http.post(url, json={**body, **bad})
                self.assertEqual((r.status_code, r.get_json()["error"]), (403, "invalid_csrf"), url)
        with fake_google():
            r = p.http.post("/auth/google/start", data={"intent": "link", "next": "/profile"})
        self.assertEqual(r.headers["Location"], "/settings?account=failed#account")  # never to Google
        with p.http.session_transaction() as s:
            self.assertNotIn("oauth", s)
        self.assertFalse(audit_rows("recovery_code_new", target_id=p.guest_id))

    def test_the_account_blueprint_has_no_unchecked_post(self):
        """A new POST route must be added to the list above (or be the
        Facebook callback, which is checked by its signature)."""
        posts = sorted(str(r) for r in app.url_map.iter_rules()
                       if r.endpoint.startswith("accounts.") and "POST" in r.methods)
        known = sorted([u for u, _b in self.JSON_POSTS] + ["/auth/<provider>/start", "/auth/facebook/data-deletion"])
        self.assertEqual(posts, known)


class LimitTests(WebTestCase):
    def setUp(self):
        super().setUp()
        rate_limit._hits.clear()
        patcher = mock.patch.dict(os.environ, {"CHKOBBA_RATE_LIMITS": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(rate_limit._hits.clear)

    def test_starting_sign_ins(self):
        p = Player()
        count = rate_limit.LIMITS["auth"][0]
        with fake_google():
            for _ in range(count):
                r, q = start(p)
                self.assertIn("state", q)
            r, q = start(p)
        self.assertEqual(r.headers["Location"], "/settings?account=rate_limited#account")


class AuditTests(WebTestCase):
    def test_link_unlink_and_sign_in_are_audited(self):
        owner, phone = Player(), Player()
        with fake_google() as fg:
            sign_in(owner, fg)
            owner.post("/api/account/recovery", action="create")
            sign_in(phone, fg, intent="signin", next_path="/")
        self.assertEqual(owner.post("/api/account/unlink", method="google").get_json()["ok"], True)
        link = audit_rows("account_link", target_id=owner.guest_id)
        self.assertEqual(link[0]["admin"], "player")
        self.assertIn("google", link[0]["detail"])
        self.assertTrue(audit_rows("account_unlink", target_id=owner.guest_id))
        self.assertTrue(audit_rows("recovery_code_new", target_id=owner.guest_id))
        signin = audit_rows("account_signin", target_id=owner.guest_id)[0]
        self.assertIn(phone.guest_id, signin["detail"])
        self.assertFalse(signin.get("ip"))                            # players' IPs are never stored
