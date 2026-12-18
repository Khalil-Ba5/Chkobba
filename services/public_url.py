"""The site's public address, for links people share (invites).

Always https. Built from PUBLIC_BASE_URL, else RENDER_EXTERNAL_URL, never from
the request's scheme: behind the host's proxy the app sees plain http, and an
http:// invite link would be a dead end for the person who opens it.  Only a
local run (no such variable; 127.0.0.1 or localhost) keeps its own http://.
"""
from __future__ import annotations

import os
import urllib.parse


def _https(url: str) -> str:
    u = urllib.parse.urlsplit(url if "//" in url else "//" + url)
    return f"https://{u.netloc}" if u.netloc else ""


def public_base(request_host_url: str | None = None) -> str:
    """https://<site>, no trailing slash ("" when nothing is known)."""
    for name in ("PUBLIC_BASE_URL", "RENDER_EXTERNAL_URL"):
        v = (os.environ.get(name) or "").strip()
        if v:
            base = _https(v)
            if base:
                return base
    if request_host_url:
        u = urllib.parse.urlsplit(request_host_url)
        if u.hostname in ("127.0.0.1", "localhost"):
            return f"{u.scheme}://{u.netloc}"
        if u.netloc:
            return f"https://{u.netloc}"
    return ""


def invite_url(path: str, request_host_url: str | None = None) -> str:
    return public_base(request_host_url) + path
