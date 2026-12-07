"""Ops part 5: /health for an external uptime monitor."""
from __future__ import annotations

from unittest import mock

from tests.test_web import WebTestCase, app  # noqa: F401  (sets up the test DB)
from models.db import get_connection


class HealthTests(WebTestCase):
    def test_ok(self):
        c = app.test_client()
        r = c.get("/health")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertEqual((d["status"], d["database"]), ("ok", "ok"))
        self.assertTrue(d["version"])
        self.assertEqual(r.headers["Cache-Control"], "no-store")
        self.assertNotIn("Set-Cookie", r.headers)                       # never a guest

    def test_no_guest_and_no_activity(self):
        conn = get_connection()
        try:
            before = conn.execute("SELECT COUNT(*) FROM guests").fetchone()[0]
        finally:
            conn.close()
        for _ in range(3):
            app.test_client().get("/health", headers={"User-Agent": "Mozilla/5.0 UptimeRobot/2.0"})
        conn = get_connection()
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM guests").fetchone()[0], before)
        finally:
            conn.close()

    def test_database_down_is_503(self):
        with mock.patch("models.db.get_connection", side_effect=RuntimeError("down")):
            r = app.test_client().get("/health")
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.get_json()["database"], "error")
