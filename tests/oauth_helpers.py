"""A fake Google for the sign-in tests: an RSA key made here (pure Python),
ID tokens signed with it, and the provider's HTTP endpoints replaced."""
from __future__ import annotations

import base64
import hashlib
import json
import random
import time
from contextlib import contextmanager
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from services import oauth

_rng = random.Random(20261208)


def _is_prime(n: int) -> bool:
    if n < 4:
        return n in (2, 3)
    for p in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
        if n % p == 0:
            return n == p
    d, r = n - 1, 0
    while d % 2 == 0:
        d //= 2; r += 1
    for _ in range(24):
        a = _rng.randrange(2, n - 2)
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def _prime(bits: int) -> int:
    while True:
        c = _rng.getrandbits(bits) | (1 << (bits - 1)) | 1
        if _is_prime(c):
            return c


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


class RsaKey:
    def __init__(self, kid: str):
        e = 65537
        while True:
            p, q = _prime(1024), _prime(1024)
            phi = (p - 1) * (q - 1)
            if p != q and phi % e:
                break
        self.n, self.e, self.d, self.kid = p * q, e, pow(e, -1, phi), kid

    def jwk(self) -> dict:
        k = (self.n.bit_length() + 7) // 8
        return {"kty": "RSA", "alg": "RS256", "use": "sig", "kid": self.kid,
                "n": _b64(self.n.to_bytes(k, "big")), "e": _b64(self.e.to_bytes(3, "big"))}

    def sign(self, claims: dict, header: dict | None = None) -> str:
        h = _b64(json.dumps(header or {"alg": "RS256", "kid": self.kid, "typ": "JWT"}).encode())
        p = _b64(json.dumps(claims).encode())
        k = (self.n.bit_length() + 7) // 8
        t = oauth._SHA256_PREFIX + hashlib.sha256(f"{h}.{p}".encode()).digest()
        em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
        sig = pow(int.from_bytes(em, "big"), self.d, self.n).to_bytes(k, "big")
        return f"{h}.{p}.{_b64(sig)}"


KEY = RsaKey("test-key-1")
CLIENT_ID = "test-client.apps.googleusercontent.com"
GOOGLE_ENV = {"GOOGLE_CLIENT_ID": CLIENT_ID, "GOOGLE_CLIENT_SECRET": "test-secret"}


def claims(nonce: str, **over) -> dict:
    now = int(time.time())
    c = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "sub": "google-user-1", "email": "khalil@gmail.com",
         "email_verified": True, "given_name": "Khalil", "family_name": "Barbouche", "name": "Khalil Barbouche",
         "picture": "https://lh3.googleusercontent.com/a/photo=s96-c", "iat": now, "exp": now + 3600, "nonce": nonce}
    c.update(over)
    return {k: v for k, v in c.items() if v is not None}


class FakeGoogle:
    """Answers the token and JWKS calls; remembers what it was sent."""

    def __init__(self, keys=None, **claim_over):
        self.keys = keys or [KEY]
        self.claim_over = dict(claim_over)
        self.sub = self.claim_over.setdefault("sub", "google-" + _b64(random.getrandbits(64).to_bytes(8, "big")))
        self.token_requests: list[dict] = []
        self.jwks_calls = 0
        self.signer = KEY

    def post_form(self, url, data):
        assert url == oauth.GOOGLE_TOKEN, url
        self.token_requests.append(dict(data))
        nonce = self.nonce
        return 200, {"access_token": "ya29.secret-access-token", "id_token": self.signer.sign(claims(nonce, **self.claim_over)),
                     "token_type": "Bearer", "expires_in": 3599}

    def get_json(self, url):
        assert url == oauth.GOOGLE_JWKS, url
        self.jwks_calls += 1
        return 200, {"keys": [k.jwk() for k in self.keys]}

    nonce = ""


@contextmanager
def fake_google(**claim_over):
    fg = FakeGoogle(**claim_over)
    oauth._jwks_cache.update(keys=[], at=0.0)
    with mock.patch.dict("os.environ", GOOGLE_ENV), \
            mock.patch.dict(oauth.HTTP, {"post_form": fg.post_form, "get_json": fg.get_json}):
        yield fg
    oauth._jwks_cache.update(keys=[], at=0.0)


def start(player, provider="google", intent="link", next_path="/profile", moment=""):
    """POST the start form; returns (response, query of the provider URL)."""
    r = player.http.post(f"/auth/{provider}/start", data={"_csrf_token": player.csrf, "intent": intent,
                                                          "next": next_path, "moment": moment})
    loc = r.headers.get("Location", "")
    return r, {k: v[0] for k, v in parse_qs(urlsplit(loc).query).items()}


def sign_in(player, fg, **kw):
    """The whole round trip: start, then the provider's redirect back."""
    r, q = start(player, **kw)
    fg.nonce = q.get("nonce", "")
    return player.http.get(f"/auth/google/callback?code=auth-code-1&state={q.get('state', '')}")


# ── A fake Facebook ──────────────────────────────────────────────────────────

FB_ENV = {"FACEBOOK_APP_ID": "1234567890", "FACEBOOK_APP_SECRET": "fb-test-secret", "FACEBOOK_LOGIN_LIVE": "1"}


class FakeFacebook:
    def __init__(self, app_id=None, silhouette=False, email="amel@example.com"):
        self.user_id = str(random.getrandbits(48))
        self.app_id = app_id or FB_ENV["FACEBOOK_APP_ID"]
        self.silhouette, self.email = silhouette, email
        self.calls: list[str] = []

    def get_json(self, url):
        self.calls.append(url)
        q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        path = urlsplit(url).path
        if path.endswith("/oauth/access_token"):
            assert q["client_secret"] == FB_ENV["FACEBOOK_APP_SECRET"]
            return (200, {"access_token": "EAAB-fb-access-token", "token_type": "bearer"}) if q.get("code") else (400, {})
        if path.endswith("/debug_token"):
            return 200, {"data": {"app_id": self.app_id, "is_valid": True, "user_id": self.user_id}}
        if path.endswith("/me"):
            me = {"id": self.user_id, "first_name": "Amel", "picture": {"data": {
                "url": "https://platform-lookaside.fbsbx.com/platform/profilepic/?asid=1", "is_silhouette": self.silhouette}}}
            if self.email:
                me["email"] = self.email
            return 200, me
        raise AssertionError(url)

    def post_form(self, url, data):
        raise AssertionError("Facebook uses GET here")


@contextmanager
def fake_facebook(**kw):
    fb = FakeFacebook(**kw)
    with mock.patch.dict("os.environ", FB_ENV), \
            mock.patch.dict(oauth.HTTP, {"post_form": fb.post_form, "get_json": fb.get_json}):
        yield fb


def fb_sign_in(player, fb, intent="link", next_path="/profile", moment=""):
    r, q = start(player, provider="facebook", intent=intent, next_path=next_path, moment=moment)
    return player.http.get(f"/auth/facebook/callback?code=fb-code&state={q.get('state', '')}")


def signed_request(payload: dict, secret: str | None = None) -> str:
    import hmac as _hmac
    p64 = _b64(json.dumps(payload).encode())
    sig = _hmac.new((secret or FB_ENV["FACEBOOK_APP_SECRET"]).encode(), p64.encode(), hashlib.sha256).digest()
    return f"{_b64(sig)}.{p64}"
