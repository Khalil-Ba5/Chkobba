"""Saved accounts, part 3: Facebook (server-side flow with state; public_profile
and email only) and its data deletion callback."""
from __future__ import annotations

import os
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from tests.oauth_helpers import FB_ENV, fake_facebook, fb_sign_in, signed_request, start
from services import accounts, oauth, stats


class FacebookFlowTests(WebTestCase):
    def test_start_asks_only_for_public_profile_and_email(self):
        p = Player()
        with fake_facebook():
            r, q = start(p, provider="facebook")
        self.assertTrue(r.headers["Location"].startswith(oauth.FB_DIALOG + "?"))
        self.assertEqual(q["scope"], "public_profile,email")
        self.assertEqual(q["redirect_uri"], "http://localhost/auth/facebook/callback")
        with p.http.session_transaction() as s:
            self.assertEqual(q["state"], s["oauth"]["state"])

    def test_links_with_id_and_email_and_offers_the_photo(self):
        p = Player()
        with fake_facebook() as fb:
            r = fb_sign_in(p, fb)
        self.assertEqual(r.headers["Location"], "/settings?account=linked#account")
        self.assertEqual(accounts.find("facebook", fb.user_id), p.guest_id)
        self.assertEqual(accounts.methods(p.guest_id)[0]["email"], "amel@example.com")
        me = next(u for u in fb.calls if urlsplit(u).path.endswith("/me"))
        q = {k: v[0] for k, v in parse_qs(urlsplit(me).query).items()}
        self.assertEqual(q["fields"], "id,first_name,email,picture.width(256).height(256)")
        self.assertTrue(q["appsecret_proof"])
        with p.http.session_transaction() as s:
            self.assertEqual(s["provider_first_name"], "Amel")
            self.assertTrue(s["pending_photo"]["url"].startswith("https://platform-lookaside.fbsbx.com/"))
            self.assertNotIn("EAAB", repr(dict(s)))

    def test_no_photo_offered_for_the_default_silhouette(self):
        p = Player()
        with fake_facebook(silhouette=True, email=None) as fb:
            fb_sign_in(p, fb)
        with p.http.session_transaction() as s:
            self.assertNotIn("pending_photo", s)
        self.assertIsNone(accounts.methods(p.guest_id)[0]["email"])

    def test_a_token_for_another_app_is_refused(self):
        p = Player()
        with fake_facebook(app_id="999") as fb:
            r = fb_sign_in(p, fb)
        self.assertIn("account=failed", r.headers["Location"])
        self.assertFalse(accounts.is_saved(p.guest_id))

    def test_forged_state(self):
        p = Player()
        with fake_facebook() as fb:
            start(p, provider="facebook")
            r = p.http.get("/auth/facebook/callback?code=fb-code&state=nope")
        self.assertIn("account=failed", r.headers["Location"])
        self.assertEqual(fb.calls, [])

    def test_off_without_keys(self):
        p = Player()
        with mock.patch.dict(os.environ, {"FACEBOOK_APP_ID": "", "FACEBOOK_APP_SECRET": ""}):
            self.assertIn("account=unavailable", start(p, provider="facebook")[0].headers["Location"])
            self.assertNotIn("Continue with Facebook", p.http.get("/profile").get_data(as_text=True))
        with fake_facebook():
            self.assertIn("Continue with Facebook", p.http.get("/profile").get_data(as_text=True))

    def test_off_until_login_is_live(self):
        """The id and the secret are not enough: FACEBOOK_LOGIN_LIVE=1 too."""
        p = Player()
        keys = {k: v for k, v in FB_ENV.items() if k != "FACEBOOK_LOGIN_LIVE"}
        for live in ("", "0", "yes"):
            with mock.patch.dict(os.environ, {**keys, "FACEBOOK_LOGIN_LIVE": live}):
                self.assertFalse(oauth.enabled("facebook"), live)
                self.assertIn("account=unavailable", start(p, provider="facebook")[0].headers["Location"])
                for path in ("/settings", "/"):
                    self.assertNotIn("Continue with Facebook", p.http.get(path).get_data(as_text=True), (live, path))
        with mock.patch.dict(os.environ, {**keys, "FACEBOOK_LOGIN_LIVE": "1"}):
            self.assertTrue(oauth.enabled("facebook"))
            self.assertIn("Continue with Facebook", p.http.get("/settings").get_data(as_text=True))

    def test_apple_is_prepared_but_off(self):
        self.assertFalse(oauth.enabled("apple"))
        p = Player()
        r = p.http.post("/auth/apple/start", data={"_csrf_token": p.csrf, "next": "/profile"})
        self.assertIn("account=unavailable", r.headers["Location"])


class DataDeletionTests(WebTestCase):
    def test_signed_request_deletes_like_delete_my_account(self):
        p = Player()
        stats.record_game(p.guest_id, match_key=f"{p.guest_id}-dd", mode="solo", category="bot",
                          opponents=["Brahim"], my_score=11, opp_score=3, result="W")
        with fake_facebook() as fb:
            fb_sign_in(p, fb)
            r = p.http.post("/auth/facebook/data-deletion",
                            data={"signed_request": signed_request({"algorithm": "HMAC-SHA256", "user_id": fb.user_id,
                                                                    "issued_at": 1})})
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertRegex(d["confirmation_code"], r"^[0-9a-f]{16}$")
        self.assertEqual(d["url"], f"http://localhost/auth/facebook/deletion/{d['confirmation_code']}")
        self.assertEqual(accounts.methods(p.guest_id), [])
        from models.guests import get_guest
        self.assertTrue(get_guest(p.guest_id)["deleted_at"])
        page = Player().http.get(urlsplit(d["url"]).path)
        self.assertEqual(page.status_code, 200)
        self.assertIn(d["confirmation_code"], page.get_data(as_text=True))
        self.assertIn("was deleted", page.get_data(as_text=True))

    def _delete(self, p, fb):
        r = p.http.post("/auth/facebook/data-deletion",
                        data={"signed_request": signed_request({"algorithm": "HMAC-SHA256", "user_id": fb.user_id,
                                                                "issued_at": 1})})
        self.assertEqual(r.status_code, 200)
        return r.get_json()

    def test_another_method_too_only_facebook_goes(self):
        from tests.admin_helpers import audit_rows
        from tests.test_accounts import png
        from models.guests import get_guest
        p = Player()
        p.post("/api/profile/name", name="Amel Keeps")
        stats.record_game(p.guest_id, match_key=f"{p.guest_id}-dd2", mode="solo", category="bot",
                          opponents=["Brahim"], my_score=11, opp_score=3, result="W")
        accounts.link(p.guest_id, "google", "g-keeps", "amel@gmail.com")
        with fake_facebook(email="amel@facebook-only.example") as fb:
            fb_sign_in(p, fb)
            accounts.save_photo(p.guest_id, "facebook", accounts.make_webp(png()))
            d = self._delete(p, fb)
        self.assertEqual([(m["method"], m["email"]) for m in accounts.methods(p.guest_id)],
                         [("google", "amel@gmail.com")])                    # Google and its email stay
        self.assertIsNone(accounts.find("facebook", fb.user_id))
        self.assertIsNone(accounts.photo(p.guest_id))                       # the Facebook photo went
        g = get_guest(p.guest_id)
        self.assertFalse(g["deleted_at"])
        self.assertEqual(g["display_name"], "Amel Keeps")
        self.assertEqual(stats.summary(p.guest_id)["games"], 1)
        self.assertEqual(p.current_guest(), p.guest_id)                     # still signed in here
        self.assertEqual(audit_rows("account_unlink", target_id=p.guest_id)[0]["admin"], "facebook")
        page = Player().http.get(urlsplit(d["url"]).path).get_data(as_text=True)
        self.assertIn(d["confirmation_code"], page)
        self.assertIn("no longer linked", page)

    def test_recovery_code_too_only_facebook_goes(self):
        p = Player()
        with fake_facebook() as fb:
            fb_sign_in(p, fb)
            p.post("/api/account/recovery", action="create")
            self._delete(p, fb)
        self.assertEqual(accounts.method_names(p.guest_id), ["recovery"])
        self.assertTrue(accounts.is_saved(p.guest_id))

    def test_bad_signature_changes_nothing(self):
        p = Player()
        with fake_facebook() as fb:
            fb_sign_in(p, fb)
            bad = signed_request({"algorithm": "HMAC-SHA256", "user_id": fb.user_id}, secret="wrong")
            r = p.http.post("/auth/facebook/data-deletion", data={"signed_request": bad})
            self.assertEqual(r.status_code, 400)
            self.assertEqual(p.http.post("/auth/facebook/data-deletion", data={"signed_request": "x"}).status_code, 400)
            self.assertEqual(p.http.post("/auth/facebook/data-deletion",
                                         data={"signed_request": signed_request({"algorithm": "none", "user_id": fb.user_id})}
                                         ).status_code, 400)
        self.assertTrue(accounts.is_saved(p.guest_id))

    def test_unknown_user_gets_a_code_too(self):
        with fake_facebook():
            r = Player().http.post("/auth/facebook/data-deletion",
                                   data={"signed_request": signed_request({"algorithm": "HMAC-SHA256", "user_id": "42"})})
        code = r.get_json()["confirmation_code"]
        page = Player().http.get(f"/auth/facebook/deletion/{code}").get_data(as_text=True)
        self.assertIn("no data linked", page)
        self.assertEqual(Player().http.get("/auth/facebook/deletion/0123456789abcdef").status_code, 404)
