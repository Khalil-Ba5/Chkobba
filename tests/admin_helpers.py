"""Shared pieces for the admin tests: the owner account in the environment,
and a signed-in admin client."""
from __future__ import annotations

import itertools
import os
import random
import re
import unittest
from unittest import mock

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from models import admin as A
from models.db import get_connection
from services import admin_auth, totp

USERNAME = "owner"
PASSWORD = "correct horse battery staple"
SECRET = totp.new_secret()
_HASH = admin_auth.hash_password(PASSWORD)
ENV = {"ADMIN_USERNAME": USERNAME, "ADMIN_PASSWORD_HASH": _HASH, "ADMIN_TOTP_SECRET": SECRET}


def clear_admin_state():
    """No sessions, and every TOTP code usable again (audit entries stay: append-only)."""
    conn = get_connection()
    try:
        conn.execute("DELETE FROM admin_sessions")
        conn.execute("DELETE FROM admin_settings WHERE key = 'admin.totp_last_step'")
        conn.commit()
    finally:
        conn.close()


def audit_rows(action=None, **where):
    rows, _ = A.audit_list(action=action, per_page=10000, **where)
    return rows


def current_code():
    return totp.code(SECRET, totp.step_at())


_names = itertools.count(1)


def random_ip() -> str:
    return "10.%d.%d.%d" % (random.randrange(256), random.randrange(256), random.randrange(1, 255))


class AdminClient:
    """A browser signed in to /admin (or trying to). Each gets its own IP
    unless one is given (the lockout counts per IP)."""

    def __init__(self, ip=None):
        self.http = app.test_client()
        self.ip = ip or random_ip()

    def get(self, url, **kw):
        return self.http.get(url, environ_base={"REMOTE_ADDR": self.ip}, **kw)

    def _pre(self):
        r = self.get("/admin/login")
        m = re.search(r'name="_pre" value="([^"]+)"', r.get_data(as_text=True))
        return m.group(1) if m else ""

    def password_step(self, username=None, password=PASSWORD):
        username = os.environ["ADMIN_USERNAME"] if username is None else username
        pre = self._pre()
        return self.http.post("/admin/login", data={"username": username, "password": password, "_pre": pre},
                              environ_base={"REMOTE_ADDR": self.ip})

    def code_step(self, code=None):
        r = self.get("/admin/login/code")
        m = re.search(r'name="_pre" value="([^"]+)"', r.get_data(as_text=True))
        return self.http.post("/admin/login/code", data={"code": code or current_code(),
                                                        "_pre": m.group(1) if m else ""},
                              environ_base={"REMOTE_ADDR": self.ip})

    def login(self, **kw):
        A.set_setting("admin.totp_last_step", 0)
        self.password_step(**kw)
        return self.code_step()

    @property
    def csrf(self):
        r = self.get("/admin/")
        m = re.search(r'name="_csrf" value="([^"]+)"', r.get_data(as_text=True))
        return m.group(1) if m else ""

    def post(self, url, data=None, csrf=True, **kw):
        data = dict(data or {})
        if csrf:
            data["_csrf"] = self.csrf
        return self.http.post(url, data=data, environ_base={"REMOTE_ADDR": self.ip}, **kw)

    def api(self, method, url, body=None, csrf=True):
        headers = {"X-CSRF-Token": self.csrf} if csrf else {}
        return self.http.open(url, method=method, json=body, headers=headers,
                              environ_base={"REMOTE_ADDR": self.ip})


class AdminTestCase(WebTestCase):
    """The owner account is configured; each test starts signed out, with a
    username of its own (the audit log, which the lockout counts, is
    append-only and shared by every test)."""

    def setUp(self):
        super().setUp()
        self.username = "owner%d" % next(_names)
        p = mock.patch.dict(os.environ, {**ENV, "ADMIN_USERNAME": self.username})
        p.start()
        self.addCleanup(p.stop)
        clear_admin_state()

    def signed_in(self, ip=None) -> AdminClient:
        c = AdminClient(ip)
        r = c.login()
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True)[:300])
        return c


def admin_urls():
    """Every /admin URL the app knows, with made-up values for its parts."""
    out = []
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/admin"):
            continue
        url = rule.rule
        for arg in rule.arguments:
            url = re.sub(r"<(?:[^:<>]+:)?%s>" % arg, "x1", url)
        out.append((url, sorted(rule.methods - {"HEAD", "OPTIONS"})))
    return out


__all__ = ["random_ip", "AdminClient", "AdminTestCase", "Player", "ENV", "USERNAME", "PASSWORD", "SECRET",
           "audit_rows", "admin_urls", "clear_admin_state", "current_code", "app", "web", "unittest"]
