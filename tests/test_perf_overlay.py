"""The hidden performance overlay (REPORT.md "Table and motion", Part 2)."""
from __future__ import annotations

import json
import os
import sys
import time
import unittest

from models.db import get_connection
from services import perf_reports
from tests.admin_helpers import AdminTestCase
from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "perf"))
JS = os.path.join(ROOT, "ui", "static", "js")

REPORT = {"page": "/", "session_s": 40, "fps_avg": 58.2, "dropped": 12, "worst_frame_ms": 80, "long_tasks": 2,
          "animations": 9, "by_kind": {"card-in-flight": {"n": 4, "real_over_intended": 1.0}},
          "env": {"os": "iOS 18", "browser": "Safari", "standalone": True, "screen": "390x844"}}


def wipe():
    c = get_connection()
    try:
        c.execute("DELETE FROM perf_reports")
        c.commit()
    finally:
        c.close()


class ReportApiTests(WebTestCase):
    def setUp(self):
        super().setUp()
        wipe()

    def test_a_report_is_stored_without_the_player(self):
        p = Player()
        self.assertEqual(p.post("/api/perf/report", report=REPORT).status_code, 200)
        rows = perf_reports.recent()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["fps_avg"], 58.2)
        raw = get_connection().execute("SELECT data FROM perf_reports").fetchone()[0]
        self.assertNotIn(p.guest_id, raw)

    def test_bad_reports_are_refused(self):
        p = Player()
        self.assertEqual(p.http.post("/api/perf/report", json={"report": REPORT}).status_code, 403)   # no CSRF
        self.assertEqual(p.post("/api/perf/report", report={"fps_avg": 1}).status_code, 400)          # no env
        self.assertEqual(p.post("/api/perf/report", report="x").status_code, 400)
        self.assertEqual(p.post("/api/perf/report", report={**REPORT, "note": "x" * 20000}).status_code, 200)  # long text is cut
        self.assertEqual(len(perf_reports.recent()), 1)

    def test_only_the_latest_are_kept(self):
        for _ in range(perf_reports.KEEP + 5):
            perf_reports.add(REPORT)
        self.assertEqual(len(perf_reports.recent(1000)), perf_reports.KEEP)


class AdminPageTests(AdminTestCase):
    def test_owner_sees_the_reports(self):
        wipe()
        perf_reports.add(REPORT)
        html = self.signed_in().get("/admin/performance").get_data(as_text=True)
        self.assertIn("Performance", html)
        self.assertIn("iOS 18", html)
        self.assertIn("card-in-flight", html)


class PagesTests(WebTestCase):
    def test_every_page_loads_the_overlay_script_first_and_the_game_reports_taps(self):
        page = Player().http.get("/settings").get_data(as_text=True)
        self.assertIn("js/perf.js", page)
        self.assertLess(page.index("js/perf.js"), page.index("js/i18n.js"))
        sc = open(os.path.join(JS, "socket-client.js"), encoding="utf-8").read()
        self.assertIn("ChkPerf.sent()", sc)
        self.assertIn("ChkPerf.answered()", sc)


@unittest.skipUnless(os.path.exists(__import__("harness").CHROME), "Chrome is not installed")
class OverlayBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import harness as H
        cls.H = H
        cls.c = H.browser(w=390, h=844)

    @classmethod
    def tearDownClass(cls):
        cls.H.cleanup()

    def run_script(self, search):
        src = open(os.path.join(JS, "perf.js"), encoding="utf-8").read()
        self.c.js("try{localStorage.clear()}catch(e){}; delete window.ChkPerf; window.CHK_PERF_SEARCH=%s;"
                  "document.body.innerHTML='<p id=\"app-version\">v</p>'; 1" % json.dumps(search))
        self.c.js(src + "\n;1")

    def test_off_by_default_and_costs_nothing(self):
        self.run_script("")
        self.assertFalse(self.c.js("!!document.getElementById('chk-perf')"))
        self.assertFalse(self.c.js("window.ChkPerf.on"))

    def test_on_shows_the_overlay_and_measures_an_animation(self):
        self.run_script("?perf=1")
        time.sleep(0.8)
        self.assertTrue(self.c.js("!!document.getElementById('chk-perf')"))
        self.c.js("(function(){var d=document.createElement('div');d.className='card-in-flight';document.body.appendChild(d);"
                  "d.animate([{opacity:0},{opacity:1}],{duration:200});})(); 1")
        time.sleep(0.9)
        text = self.c.js("document.getElementById('chk-perf').textContent")
        self.assertIn("FPS", text)
        self.assertIn("card-in-flight", text)
        self.assertIn("/200ms finished", text)
