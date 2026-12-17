"""Saved accounts, part 2: Google (OpenID Connect).

Authorization code flow with PKCE (S256), state and nonce; the ID token is
checked on the server: signature (Google's keys), audience, issuer, expiry.
"""
from __future__ import annotations

import base64
import hashlib
import os
import time
from unittest import mock

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from tests.oauth_helpers import CLIENT_ID, GOOGLE_ENV, KEY, RsaKey, claims, fake_google, sign_in, start
from services import accounts, oauth


class StartTests(WebTestCase):
    def test_pkce_state_nonce_and_scopes(self):
        p = Player()
        with fake_google():
            r, q = start(p)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].startswith(oauth.GOOGLE_AUTH + "?"))
        self.assertEqual(q["scope"], "openid email profile")
        self.assertEqual(q["response_type"], "code")
        self.assertEqual(q["code_challenge_method"], "S256")
        self.assertEqual(q["client_id"], CLIENT_ID)
        self.assertEqual(q["redirect_uri"], "http://localhost/auth/google/callback")
        with p.http.session_transaction() as s:
            flow = s["oauth"]
        self.assertEqual(q["state"], flow["state"])
        self.assertEqual(q["nonce"], flow["nonce"])
        challenge = base64.urlsafe_b64encode(hashlib.sha256(flow["verifier"].encode()).digest()).rstrip(b"=").decode()
        self.assertEqual(q["code_challenge"], challenge)
        self.assertNotIn(flow["verifier"], r.headers["Location"])       # the verifier never leaves the server

    def test_needs_the_csrf_token(self):
        p = Player()
        with fake_google():
            r = p.http.post("/auth/google/start", data={"intent": "link", "next": "/profile"})
        self.assertEqual(r.headers["Location"], "/settings?account=failed#account")
        with p.http.session_transaction() as s:
            self.assertNotIn("oauth", s)

    def test_off_without_keys_and_the_button_hidden(self):
        p = Player()
        with mock.patch.dict(os.environ, {"GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": ""}):
            r, _ = start(p)
            self.assertIn("account=unavailable", r.headers["Location"])
            self.assertNotIn("Continue with Google", p.http.get("/profile").get_data(as_text=True))
        with fake_google():
            self.assertIn("Continue with Google", p.http.get("/profile").get_data(as_text=True))

    def test_no_open_redirect(self):
        p = Player()
        with fake_google() as fg:
            r = sign_in(p, fg, next_path="https://evil.example/steal")
        self.assertEqual(r.headers["Location"], "/?account=linked")


class CallbackTests(WebTestCase):
    def test_links_google_to_this_guest(self):
        p = Player()
        with fake_google() as fg:
            r = sign_in(p, fg)
        self.assertEqual(r.headers["Location"], "/settings?account=linked#account")
        self.assertEqual(accounts.find("google", fg.sub), p.guest_id)
        self.assertEqual(accounts.methods(p.guest_id)[0]["email"], "khalil@gmail.com")
        req = fg.token_requests[0]
        with p.http.session_transaction() as s:
            self.assertNotIn("oauth", s)                        # used once
            self.assertEqual(s["provider_first_name"], "Khalil")
            self.assertEqual(s["pending_photo"]["url"], "https://lh3.googleusercontent.com/a/photo=s96-c")
            self.assertNotIn("ya29", repr(dict(s)))             # no access token kept
        self.assertEqual(req["grant_type"], "authorization_code")
        self.assertEqual(req["code"], "auth-code-1")
        self.assertTrue(req["code_verifier"])
        self.assertEqual(req["redirect_uri"], "http://localhost/auth/google/callback")
        html = p.http.get("/profile").get_data(as_text=True)
        self.assertIn('id="photo-choice"', html)
        self.assertNotIn("Barbouche", html)                     # never the full name

    def test_signing_in_again_offers_the_photo_again(self):
        # Turning the photo off deletes it; Profile → Account offers to sign in again for it.
        p = Player()
        with fake_google() as fg:
            sign_in(p, fg)
            p.post("/api/account/photo", choice="keep")
            html = p.http.get("/settings").get_data(as_text=True)
            self.assertIn('id="acct-photo-again"', html)
            self.assertIn('name="intent" value="photo"', html)
            r = sign_in(p, fg, intent="photo")
            self.assertEqual(r.headers["Location"], "/settings?account=photo#account")     # no "already linked"
            self.assertIn('id="photo-choice"', p.http.get("/settings").get_data(as_text=True))
        with fake_google(picture=None, sub=fg.sub) as fg:                   # same Google account, no photo
            r = sign_in(p, fg, intent="photo")
            self.assertEqual(r.headers["Location"], "/settings?account=no_photo#account")

    def test_unverified_email_is_not_kept(self):
        p = Player()
        with fake_google(email_verified=False) as fg:
            sign_in(p, fg)
        self.assertIsNone(accounts.methods(p.guest_id)[0]["email"])

    def test_wrong_state_and_replay(self):
        p = Player()
        with fake_google() as fg:
            r, q = start(p)
            fg.nonce = q["nonce"]
            bad = p.http.get("/auth/google/callback?code=c&state=forged")
            self.assertIn("account=failed", bad.headers["Location"])
            self.assertEqual(fg.token_requests, [])
            # The flow was used up by the forged try: the real one fails too.
            again = p.http.get(f"/auth/google/callback?code=c&state={q['state']}")
            self.assertIn("account=failed", again.headers["Location"])
        self.assertFalse(accounts.is_saved(p.guest_id))

    def test_expired_flow(self):
        p = Player()
        with fake_google() as fg:
            r, q = start(p)
            fg.nonce = q["nonce"]
            with p.http.session_transaction() as s:
                f = s["oauth"]; f["exp"] = time.time() - 1; s["oauth"] = f
            r = p.http.get(f"/auth/google/callback?code=c&state={q['state']}")
        self.assertIn("account=failed", r.headers["Location"])

    def test_cancelled_at_google(self):
        p = Player()
        with fake_google():
            r, q = start(p)
            r = p.http.get(f"/auth/google/callback?error=access_denied&state={q['state']}")
        self.assertIn("account=cancelled", r.headers["Location"])

    def test_wrong_nonce_is_refused(self):
        p = Player()
        with fake_google() as fg:
            r, q = start(p)
            fg.nonce = "another-nonce"
            r = p.http.get(f"/auth/google/callback?code=c&state={q['state']}")
        self.assertIn("account=failed", r.headers["Location"])
        self.assertFalse(accounts.is_saved(p.guest_id))


class IdTokenTests(WebTestCase):
    def verify(self, token, nonce="n1"):
        with fake_google():
            return oauth.verify_google_id_token(token, nonce)

    def test_good_token(self):
        self.assertEqual(self.verify(KEY.sign(claims("n1")))["sub"], "google-user-1")

    def test_refused(self):
        other = RsaKey("test-key-1")                                     # same kid, other key: bad signature
        cases = {
            "signature": other.sign(claims("n1")),
            "audience": KEY.sign(claims("n1", aud="someone-else")),
            "issuer": KEY.sign(claims("n1", iss="https://evil.example")),
            "expired": KEY.sign(claims("n1", exp=int(time.time()) - 3600)),
            "future": KEY.sign(claims("n1", iat=int(time.time()) + 3600)),
            "nonce": KEY.sign(claims("other")),
            "alg none": KEY.sign(claims("n1"), header={"alg": "none", "kid": "test-key-1"}),
            "HS256": KEY.sign(claims("n1"), header={"alg": "HS256", "kid": "test-key-1"}),
            "no exp": KEY.sign(claims("n1", exp=None)),
        }
        for why, tok in cases.items():
            with self.subTest(why):
                with self.assertRaises(oauth.OAuthError):
                    self.verify(tok)
        tampered = KEY.sign(claims("n1")).split(".")
        tampered[1] = base64.urlsafe_b64encode(b'{"sub":"admin","aud":"x"}').rstrip(b"=").decode()
        with self.assertRaises(oauth.OAuthError):
            self.verify(".".join(tampered))

    def test_list_audience_needs_azp(self):
        self.assertTrue(self.verify(KEY.sign(claims("n1", aud=[CLIENT_ID, "x"], azp=CLIENT_ID))))
        with self.assertRaises(oauth.OAuthError):
            self.verify(KEY.sign(claims("n1", aud=[CLIENT_ID, "x"], azp="x")))

    def test_rotated_keys_are_fetched_again(self):
        new = RsaKey("test-key-2")
        with fake_google() as fg:
            oauth._google_keys()                                        # cached: only key 1
            fg.keys = [KEY, new]
            self.assertEqual(oauth.verify_google_id_token(new.sign(claims("n1")), "n1")["sub"], "google-user-1")
            self.assertEqual(fg.jwks_calls, 2)


class RedirectUriTests(WebTestCase):
    def test_fixed_address_in_production(self):
        with mock.patch.dict(os.environ, {"RENDER": "true", "PUBLIC_BASE_URL": "", "RENDER_EXTERNAL_URL": ""}):
            self.assertIsNone(oauth.redirect_uri("google", "https://attacker.example/"))
        with mock.patch.dict(os.environ, {"RENDER": "true", "PUBLIC_BASE_URL": "https://chkobba.example",
                                          "RENDER_EXTERNAL_URL": ""}):
            self.assertEqual(oauth.redirect_uri("google", "https://attacker.example/"),
                             "https://chkobba.example/auth/google/callback")
        with mock.patch.dict(os.environ, {"PUBLIC_BASE_URL": "", "RENDER_EXTERNAL_URL": ""}):
            self.assertIsNone(oauth.redirect_uri("google", "http://192.168.1.4:5000/"))     # locally: localhost only
        self.assertEqual(GOOGLE_ENV["GOOGLE_CLIENT_ID"], CLIENT_ID)
