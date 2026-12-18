"""Ops part 1: sound settings saved on the server per player (the browser's
copy only as a first-visit fallback), and relative dates on the home page."""
from __future__ import annotations

import json
import os
import re

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from services import stats

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _sound_pref(html):
    return json.loads(re.search(r"window\.CHK_SOUND_PREF=(\{.*?\});", html).group(1))


class SoundPrefTests(WebTestCase):
    def test_nothing_saved_means_the_browser_decides(self):
        p = Player()
        self.assertEqual(_sound_pref(p.http.get("/lobby").get_data(as_text=True)), {"music": None, "effects": None, "music_volume": None, "effects_volume": None, "vibrate": True, "ticks": True})

    def test_saved_on_the_server_and_given_to_every_page(self):
        p = Player()
        r = p.post("/api/prefs", prefs={"music": "off", "effects": "on", "music_volume": "35", "effects_volume": "60"})
        self.assertEqual(r.status_code, 200)
        want = {"music": False, "effects": True, "music_volume": 0.35, "effects_volume": 0.6, "vibrate": True, "ticks": True}
        self.assertEqual(stats.sound_pref(p.guest_id), want)
        for path in ("/", "/lobby", "/profile"):
            self.assertEqual(_sound_pref(p.http.get(path).get_data(as_text=True)), want, path)

    def test_bad_values_are_refused(self):
        p = Player()
        for prefs in ({"music_volume": "101"}, {"effects_volume": "-1"}, {"music": "maybe"}, {"effects": ""}, {"volume": "101"}, {"sound": "maybe"}, {"admin": "on"}):
            self.assertEqual(p.post("/api/prefs", prefs=prefs).status_code, 400, prefs)
        self.assertEqual(stats.sound_pref(p.guest_id), {"music": None, "effects": None, "music_volume": None, "effects_volume": None, "vibrate": True, "ticks": True})

    def test_audio_js_prefers_the_server_value(self):
        src = open(os.path.join(ROOT, "ui", "static", "js", "audio.js"), encoding="utf-8").read()
        load = src[src.index("function load()"):src.index("function pushToServer")]
        self.assertLess(load.index("readSaved()"), load.index("CHK_SOUND_PREF"))   # server applied last
        self.assertIn("pushToServer();", src[src.index("function save()"):])


class HomeRecentDatesTests(WebTestCase):
    def test_today_and_yesterday(self):
        p = Player()
        for n in range(4):
            stats.record_game(p.guest_id, match_key=f"d-{n}", mode="solo", category="bot", opponents=["Bot"],
                              my_score=11, opp_score=3, result="W")
        html = p.http.get("/").get_data(as_text=True)
        dates = re.findall(r'<time class="rg-date js-day" datetime="([^"]+)">([^<]+)</time>', html)
        self.assertEqual(len(dates), 3)                 # the home lists the last 3
        self.assertTrue(all(label == "Today" for _iso, label in dates))
        self.assertIn("js/dates.js", html)
