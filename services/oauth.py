"""Sign-in providers (docs/ACCOUNTS.md): Google (OpenID Connect), Facebook,
and Apple (prepared, not enabled).

Each provider is on only when its keys are set:
    Google    GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET
    Facebook  FACEBOOK_APP_ID, FACEBOOK_APP_SECRET
    Apple     never yet (APPLE_* reserved; see docs/ACCOUNTS.md)

The redirect URIs are fixed from PUBLIC_BASE_URL (or Render's
RENDER_EXTERNAL_URL): https://<site>/auth/<provider>/callback, the same
ones registered with the provider. Locally (not production) the address of
the request is used, for localhost only.

What a sign-in gives back (Identity): the provider's user id, the e-mail
(Google: only when verified), the first name (one nickname idea, kept in the
session only) and the photo URL (offered once, kept 10 minutes in the session
only). Access tokens are used once to read that and then dropped.

Google: authorization code flow with PKCE (S256), state and nonce; the ID
token's signature (RS256, Google's published keys), audience, issuer and
expiry are checked here, on the server.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

logger = logging.getLogger(__name__)

HTTP_TIMEOUT = 10
FLOW_TTL_S = 600            # a sign-in must come back within 10 minutes
LEEWAY_S = 120              # clock difference allowed on exp / iat


class OAuthError(Exception):
    """A sign-in that must not go on (bad state, token, signature, ...)."""


@dataclass
class Identity:
    provider: str
    subject: str
    email: str | None = None
    first_name: str | None = None
    picture: str | None = None


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


# ── HTTP (urllib; green under eventlet). Tests replace these. ────────────────

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open(req, *, follow=None):
    """Open *req*; redirects are followed only when *follow(url)* allows them."""
    if follow is None:
        return urllib.request.build_opener(_NoRedirect).open(req, timeout=HTTP_TIMEOUT)

    class _Checked(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, r, fp, code, msg, headers, newurl):
            if not follow(newurl):
                raise OAuthError("redirect to a host that is not allowed")
            return super().redirect_request(r, fp, code, msg, headers, newurl)
    return urllib.request.build_opener(_Checked).open(req, timeout=HTTP_TIMEOUT)


def http_post_form(url: str, data: dict) -> tuple[int, dict]:
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded",
                                          "Accept": "application/json"})
    try:
        with _open(req) as r:
            return r.status, json.loads(r.read(1_000_000) or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read(100_000) or b"{}")
        except ValueError:
            return e.code, {}


def http_get_json(url: str) -> tuple[int, dict]:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with _open(req) as r:
            return r.status, json.loads(r.read(1_000_000) or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}


def http_get_bytes(url: str, max_bytes: int) -> tuple[int, bytes]:
    """A picture, following redirects only to the allowed photo hosts."""
    from services.accounts import photo_host_ok
    req = urllib.request.Request(url, headers={"Accept": "image/*"})
    try:
        with _open(req, follow=photo_host_ok) as r:
            data = r.read(max_bytes + 1)
            if len(data) > max_bytes:
                return 413, b""
            return r.status, data
    except urllib.error.HTTPError as e:
        return e.code, b""


# Indirection so tests can swap the network for fakes.
HTTP = {"post_form": http_post_form, "get_json": http_get_json}


# ── Where the provider sends the player back ─────────────────────────────────

def base_url(request_host_url: str | None = None) -> str | None:
    """https://<site> (no trailing slash) for the redirect URIs, or None."""
    for name in ("PUBLIC_BASE_URL", "RENDER_EXTERNAL_URL"):
        v = _env(name).rstrip("/")
        if v.startswith("https://") or (v.startswith("http://") and not os.environ.get("RENDER")):
            return v
    if os.environ.get("RENDER"):
        return None
    if request_host_url:
        u = urllib.parse.urlsplit(request_host_url)
        if u.hostname in ("127.0.0.1", "localhost"):
            return f"{u.scheme}://{u.netloc}"
    return None


def redirect_uri(provider: str, request_host_url: str | None = None) -> str | None:
    b = base_url(request_host_url)
    return f"{b}/auth/{provider}/callback" if b else None


# ── PKCE, state, nonce ───────────────────────────────────────────────────────

def pkce_pair() -> tuple[str, str]:
    """(code_verifier, code_challenge) for S256."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def new_flow(provider: str, intent: str, moment: str = "", next_path: str = "/") -> dict:
    """What the session keeps while the player is at the provider."""
    verifier, challenge = pkce_pair()
    return {"provider": provider, "intent": intent, "moment": moment, "next": next_path,
            "state": secrets.token_urlsafe(24), "nonce": secrets.token_urlsafe(24),
            "verifier": verifier, "challenge": challenge, "exp": time.time() + FLOW_TTL_S}


def check_state(flow: dict | None, provider: str, state: str | None) -> dict:
    """The flow this callback belongs to; raises when it does not match."""
    if not flow or flow.get("provider") != provider:
        raise OAuthError("no sign-in in progress")
    if flow.get("exp", 0) < time.time():
        raise OAuthError("sign-in expired")
    if not state or not hmac.compare_digest(str(flow.get("state", "")), str(state)):
        raise OAuthError("state mismatch")
    return flow


# ── JWT (RS256), for Google's ID token ───────────────────────────────────────

def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# DER prefix of a SHA-256 DigestInfo (RFC 8017, EMSA-PKCS1-v1_5).
_SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


def rs256_verify(signing_input: bytes, signature: bytes, n: int, e: int) -> bool:
    """RSASSA-PKCS1-v1_5 with SHA-256: the whole expected block is rebuilt and
    compared, so nothing in the signature is parsed."""
    k = (n.bit_length() + 7) // 8
    if len(signature) != k or k < 256:          # 2048-bit keys at least
        return False
    s = int.from_bytes(signature, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    t = _SHA256_PREFIX + hashlib.sha256(signing_input).digest()
    expected = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return hmac.compare_digest(em, expected)


def jwt_verify_rs256(token: str, keys: list[dict]) -> dict:
    """The claims of *token* when its RS256 signature matches one of *keys* (JWKS)."""
    try:
        h64, p64, s64 = token.split(".")
        header = json.loads(_b64d(h64))
        claims = json.loads(_b64d(p64))
        sig = _b64d(s64)
    except (ValueError, AttributeError):
        raise OAuthError("malformed token")
    if header.get("alg") != "RS256":
        raise OAuthError("unexpected algorithm")
    key = next((k for k in keys if k.get("kid") == header.get("kid") and k.get("kty") == "RSA"), None)
    if not key:
        raise OAuthError("unknown key")
    n = int.from_bytes(_b64d(key["n"]), "big")
    e = int.from_bytes(_b64d(key["e"]), "big")
    if not rs256_verify(f"{h64}.{p64}".encode(), sig, n, e):
        raise OAuthError("bad signature")
    if not isinstance(claims, dict):
        raise OAuthError("bad claims")
    return claims


# ── Google ───────────────────────────────────────────────────────────────────

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_JWKS = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
_jwks_cache: dict = {"keys": [], "at": 0.0}


def google_enabled() -> bool:
    return bool(_env("GOOGLE_CLIENT_ID") and _env("GOOGLE_CLIENT_SECRET"))


def google_auth_url(flow: dict, redirect: str) -> str:
    q = {"client_id": _env("GOOGLE_CLIENT_ID"), "redirect_uri": redirect, "response_type": "code",
         "scope": "openid email profile", "state": flow["state"], "nonce": flow["nonce"],
         "code_challenge": flow["challenge"], "code_challenge_method": "S256", "prompt": "select_account"}
    return GOOGLE_AUTH + "?" + urllib.parse.urlencode(q)


def _google_keys(refresh: bool = False) -> list[dict]:
    if refresh or not _jwks_cache["keys"] or time.monotonic() - _jwks_cache["at"] > 3600:
        status, body = HTTP["get_json"](GOOGLE_JWKS)
        if status == 200 and isinstance(body.get("keys"), list):
            _jwks_cache.update(keys=body["keys"], at=time.monotonic())
    return _jwks_cache["keys"]


def verify_google_id_token(id_token: str, nonce: str, now: float | None = None) -> dict:
    """Signature (Google's keys), issuer, audience, expiry and nonce."""
    try:
        claims = jwt_verify_rs256(id_token, _google_keys())
    except OAuthError as e:
        if str(e) != "unknown key":
            raise
        claims = jwt_verify_rs256(id_token, _google_keys(refresh=True))   # Google rotated its keys
    now = time.time() if now is None else now
    client_id = _env("GOOGLE_CLIENT_ID")
    aud = claims.get("aud")
    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise OAuthError("bad issuer")
    if not (aud == client_id or (isinstance(aud, list) and client_id in aud)):
        raise OAuthError("bad audience")
    if isinstance(aud, list) and claims.get("azp") != client_id:
        raise OAuthError("bad authorized party")
    try:
        exp, iat = float(claims["exp"]), float(claims.get("iat", now))
    except (KeyError, TypeError, ValueError):
        raise OAuthError("no expiry")
    if exp < now - LEEWAY_S:
        raise OAuthError("expired")
    if iat > now + LEEWAY_S:
        raise OAuthError("issued in the future")
    if not nonce or not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
        raise OAuthError("nonce mismatch")
    if not claims.get("sub"):
        raise OAuthError("no subject")
    return claims


def google_finish(code: str, flow: dict, redirect: str) -> Identity:
    """Code → tokens (with the PKCE verifier) → the verified ID token."""
    status, tok = HTTP["post_form"](GOOGLE_TOKEN, {
        "code": code, "client_id": _env("GOOGLE_CLIENT_ID"), "client_secret": _env("GOOGLE_CLIENT_SECRET"),
        "redirect_uri": redirect, "grant_type": "authorization_code", "code_verifier": flow["verifier"]})
    if status != 200 or not tok.get("id_token"):
        raise OAuthError(f"token exchange failed ({status})")
    claims = verify_google_id_token(tok["id_token"], flow["nonce"])
    tok.clear()                                    # the access token is not kept anywhere
    email = claims.get("email") if claims.get("email_verified") in (True, "true") else None
    return Identity("google", str(claims["sub"]), email, claims.get("given_name"), claims.get("picture"))


# ── Facebook ─────────────────────────────────────────────────────────────────
# Server-side flow with state; permissions public_profile and email only. The
# access token is checked against our app (debug_token), used once to read
# id, first name, e-mail and picture (with appsecret_proof), then dropped.

FB_VERSION = "v21.0"
FB_DIALOG = f"https://www.facebook.com/{FB_VERSION}/dialog/oauth"
FB_GRAPH = f"https://graph.facebook.com/{FB_VERSION}"


def facebook_enabled() -> bool:
    """The Facebook buttons and sign-in: the app id and secret, and also
    FACEBOOK_LOGIN_LIVE=1 (set once the Meta app is switched to Live; until then
    only people with a role in the app can sign in, so the site hides it)."""
    return bool(_env("FACEBOOK_APP_ID") and _env("FACEBOOK_APP_SECRET")
                and _env("FACEBOOK_LOGIN_LIVE") == "1")


def facebook_auth_url(flow: dict, redirect: str) -> str:
    q = {"client_id": _env("FACEBOOK_APP_ID"), "redirect_uri": redirect, "state": flow["state"],
         "response_type": "code", "scope": "public_profile,email"}
    return FB_DIALOG + "?" + urllib.parse.urlencode(q)


def _appsecret_proof(token: str) -> str:
    return hmac.new(_env("FACEBOOK_APP_SECRET").encode(), token.encode(), hashlib.sha256).hexdigest()


def facebook_finish(code: str, flow: dict, redirect: str) -> Identity:
    app_id, secret = _env("FACEBOOK_APP_ID"), _env("FACEBOOK_APP_SECRET")
    status, tok = HTTP["get_json"](FB_GRAPH + "/oauth/access_token?" + urllib.parse.urlencode(
        {"client_id": app_id, "redirect_uri": redirect, "client_secret": secret, "code": code}))
    token = tok.get("access_token") if status == 200 else None
    if not token:
        raise OAuthError(f"token exchange failed ({status})")
    try:
        status, dbg = HTTP["get_json"](FB_GRAPH + "/debug_token?" + urllib.parse.urlencode(
            {"input_token": token, "access_token": f"{app_id}|{secret}"}))
        d = dbg.get("data") or {}
        if status != 200 or not d.get("is_valid") or str(d.get("app_id")) != app_id or not d.get("user_id"):
            raise OAuthError("token not issued for this app")
        status, me = HTTP["get_json"](FB_GRAPH + "/me?" + urllib.parse.urlencode(
            {"fields": "id,first_name,email,picture.width(256).height(256)", "access_token": token,
             "appsecret_proof": _appsecret_proof(token)}))
        if status != 200 or str(me.get("id")) != str(d["user_id"]):
            raise OAuthError("profile read failed")
    finally:
        token = None                                   # the access token is not kept anywhere
        tok.clear()
    pic = ((me.get("picture") or {}).get("data") or {})
    picture = None if pic.get("is_silhouette") else pic.get("url")
    return Identity("facebook", str(me["id"]), me.get("email"), me.get("first_name"), picture)


def parse_signed_request(signed_request: str) -> dict:
    """Facebook's signed_request (data deletion callback): HMAC-SHA256 with the
    app secret over the payload; raises unless it matches."""
    secret = _env("FACEBOOK_APP_SECRET")
    if not secret:
        raise OAuthError("facebook is off")
    try:
        sig64, payload64 = str(signed_request).split(".", 1)
        sig = _b64d(sig64)
        data = json.loads(_b64d(payload64))
    except (ValueError, AttributeError):
        raise OAuthError("malformed signed_request")
    expected = hmac.new(secret.encode(), payload64.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(sig, expected):
        raise OAuthError("bad signature")
    if not isinstance(data, dict) or str(data.get("algorithm", "")).upper() != "HMAC-SHA256" or not data.get("user_id"):
        raise OAuthError("bad payload")
    return data


# ── Apple (prepared, not enabled) ────────────────────────────────────────────
# Sign in with Apple will need APPLE_CLIENT_ID (the Services ID), APPLE_TEAM_ID,
# APPLE_KEY_ID and APPLE_PRIVATE_KEY (ES256, to sign the client secret), and a
# form_post callback. The account model already has room for it
# (account_links.provider = 'apple'); see docs/ACCOUNTS.md.

def apple_enabled() -> bool:
    return False


# ── Registry ─────────────────────────────────────────────────────────────────

_ENABLED = {"google": google_enabled, "facebook": facebook_enabled, "apple": apple_enabled}


def enabled(provider: str) -> bool:
    return _ENABLED.get(provider, lambda: False)()


def auth_url(provider: str, flow: dict, redirect: str) -> str:
    if provider == "google":
        return google_auth_url(flow, redirect)
    if provider == "facebook":
        return facebook_auth_url(flow, redirect)
    raise OAuthError("provider not available")


def finish(provider: str, code: str, flow: dict, redirect: str) -> Identity:
    if provider == "google":
        return google_finish(code, flow, redirect)
    if provider == "facebook":
        return facebook_finish(code, flow, redirect)
    raise OAuthError("provider not available")
