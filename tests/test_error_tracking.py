"""Ops part 2: Sentry, on only with SENTRY_DSN, never sends personal data."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from services import errors

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ScrubTests(unittest.TestCase):
    def test_text(self):
        s = errors.scrub_text("mail a.b@x.tn from 192.168.1.20 guest 3f2504e0-4f89-11d3-9a0c-0305e82c3301 "
                              "room 9f8e7d6c5b4a39281706f5e4 token AbCdEf0123456789_xyz short ok")
        for bad in ("a.b@x.tn", "192.168.1.20", "3f2504e0", "9f8e7d6c5b4a", "AbCdEf0123456789"):
            self.assertNotIn(bad, s)
        self.assertIn("short ok", s)

    def test_event(self):
        ev = {"user": {"id": "g", "ip_address": "1.2.3.4"}, "server_name": "srv",
              "request": {"method": "POST", "url": "https://x/admin/SECRETTOKEN1234567890?a=b",
                          "headers": {"Cookie": "chk_id=zzz", "User-Agent": "Firefox", "X-Forwarded-For": "1.2.3.4"},
                          "data": {"message": "hello my friend"}, "cookies": {"chk_id": "zzz"},
                          "env": {"REMOTE_ADDR": "1.2.3.4"}, "query_string": "a=b"},
              "exception": {"values": [{"value": "bad name for guest@mail.com"}]},
              "breadcrumbs": {"values": [{"message": "joined from 10.0.0.1"}]}}
        out = errors.scrub(ev)
        text = json.dumps(out)
        for bad in ("ip_address", "srv", "SECRETTOKEN", "chk_id", "1.2.3.4", "hello my friend", "guest@mail.com",
                    "10.0.0.1", "a=b"):
            self.assertNotIn(bad, text, bad)
        self.assertEqual(out["request"]["headers"], {"User-Agent": "Firefox"})
        self.assertEqual(out["request"]["method"], "POST")


class OffWithoutDsnTests(WebTestCase):
    def test_off_by_default(self):
        with mock.patch.dict(os.environ, {"SENTRY_DSN": ""}):
            self.assertFalse(errors.enabled())
            self.assertFalse(errors.init_backend())
            self.assertIsNone(errors.browser_config())
        html = Player().http.get("/lobby").get_data(as_text=True)
        self.assertNotIn("sentry.min.js", html)

    def test_browser_part_when_on(self):
        env = {"SENTRY_DSN": "https://pub@o1.ingest.sentry.io/2", "APP_VERSION": "abc123"}
        with mock.patch.dict(os.environ, env):
            html = Player().http.get("/lobby").get_data(as_text=True)
        self.assertIn("js/vendor/sentry.min.js", html)
        self.assertIn('"dsn": "https://pub@o1.ingest.sentry.io/2"', html)
        self.assertIn("sendDefaultPii:false", html)
        self.assertIn("delete e.user", html)


BACKEND = r"""
import json, logging, os, sys
sys.path.insert(0, os.getcwd())
import eventlet; eventlet.monkey_patch()
from services import errors
events = []
import sentry_sdk
from sentry_sdk.transport import Transport
class Catch(Transport):
    def capture_envelope(self, envelope):
        for item in envelope.items:
            if item.type == "event":
                events.append(item.payload.json)
    def flush(self, *a, **k): pass
on = errors.init_backend(transport=Catch)
try:
    raise ValueError("chat text from player@mail.com at 8.8.8.8")
except ValueError:
    logging.getLogger("x").exception("failed for room 0123456789abcdef0123")
sentry_sdk.flush()
print(json.dumps({"on": on, "events": events}))
"""


class BackendTests(unittest.TestCase):
    def test_an_error_is_sent_with_the_release_and_without_personal_data(self):
        env = dict(os.environ, SENTRY_DSN="https://pub@o1.ingest.sentry.io/2", APP_VERSION="abc123def456")
        out = subprocess.run([sys.executable, "-W", "ignore", "-c", BACKEND], cwd=ROOT, env=env,
                             capture_output=True, text=True, timeout=60)
        res = json.loads(out.stdout.strip().splitlines()[-1])
        self.assertTrue(res["on"])
        self.assertEqual(len(res["events"]), 1)
        ev = res["events"][0]
        self.assertEqual(ev["release"], "chkobba@abc123def456")
        text = json.dumps(ev)
        for bad in ("player@mail.com", "8.8.8.8", "0123456789abcdef0123"):
            self.assertNotIn(bad, text)
        self.assertNotIn("user", ev)
        self.assertIn("ValueError", text)

    def test_requirement_pinned(self):
        req = open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8").read()
        self.assertIn("sentry-sdk[flask]==", req)
