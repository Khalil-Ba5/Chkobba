"""Turn clarity: the four turn signals (js/turn-ui.js, css/turn.css) on every
table, the two turn settings, the 12 s turn, and the duplicates removed."""
from __future__ import annotations

import os
import re
import unittest

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from services import stats

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def src(*parts):
    return open(os.path.join(ROOT, *parts), encoding="utf-8").read()


TABLES = ("index.html", "play.html", "team.html", "team_online.html")


class TurnSignalTests(WebTestCase):
    def test_every_table_loads_the_turn_module(self):
        for name in TABLES:
            html = src("ui", "templates", name)
            self.assertIn("css/turn.css", html, name)
            self.assertIn("js/turn-ui.js", html, name)

    def test_hand_states_use_transform_and_opacity(self):
        css = src("ui", "static", "css", "turn.css")
        me = re.search(r"body\.turn-me #hand-cards \.hand-card \{([^}]*)\}", css).group(1)
        wait = re.search(r"body\.turn-wait #hand-cards \.hand-card \{([^}]*)\}", css).group(1)
        self.assertIn("translate: 0 -10px", me)
        self.assertIn("translate: 0 6px", wait)
        self.assertIn("opacity: .74", wait)
        self.assertIn("pointer-events: none", wait)              # not tappable: no error toast
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn(".turn-spot.turn-ally", css)               # partner: blue

    def test_ring_colours_and_cues(self):
        js = src("ui", "static", "js", "turn-ui.js")
        for needle in ("left <= 5 && left > 3", "tr-final', left <= 3", "Math.min(left, total)",
                       "navigator.vibrate", "pref('vibrate')", "pref('ticks')", "t('turn.cue')", "settled("):
            self.assertIn(needle, js)

    def test_turn_is_twelve_seconds(self):
        self.assertEqual(web.TURN_SECONDS, 12)
        from ui import team_online
        self.assertEqual(team_online.TURN_SECONDS, 12)


class TurnSettingsTests(WebTestCase):
    def test_default_on_and_saved_per_player(self):
        p = Player()
        self.assertEqual(stats.sound_pref(p.guest_id)["vibrate"], True)
        self.assertEqual(stats.sound_pref(p.guest_id)["ticks"], True)
        self.assertEqual(p.post("/api/prefs", prefs={"turn_vibrate": "off", "turn_ticks": "off"}).status_code, 200)
        sp = stats.sound_pref(p.guest_id)
        self.assertEqual((sp["vibrate"], sp["ticks"]), (False, False))
        html = p.http.get("/profile").get_data(as_text=True)
        self.assertIn('id="set-turn-vibrate"', html)
        self.assertNotRegex(html, r'id="set-turn-vibrate"[^>]*checked')
        self.assertIn("Vibrate on my turn", html)
        self.assertIn("Countdown ticks", html)
        self.assertEqual(p.post("/api/prefs", key="turn_ticks", value="maybe").status_code, 400)


class NoDuplicatesTests(WebTestCase):
    def test_no_turn_pill_badge_or_thinking_line(self):
        for name in TABLES:
            html = src("ui", "templates", name)
            self.assertNotIn('id="turn-timer"', html, name)
            self.assertNotIn("your-turn-badge", html, name)
            self.assertNotIn("badge thinking", html, name)
            self.assertNotIn("game.is_thinking',", html, name)
        js = src("ui", "static", "js", "team-table.js")
        self.assertNotIn("your-turn-badge", js)
        self.assertNotIn("'game.is_thinking'", js)


class ScoreChipTests(WebTestCase):
    def test_you_them_and_the_target_no_names(self):
        p = Player()
        p.post("/api/profile/name", name="Karim")
        p.http.post("/start", data={"target_score": 11, "_csrf_token": p.csrf})
        html = p.http.get("/").get_data(as_text=True)
        chips = re.search(r'id="table-match-scores".*?</div>\s*</div>\s*</div>', html, re.S).group(0)
        self.assertNotIn("table-opp-name", chips)
        for label in (">You<", ">Target<", ">Them<"):
            self.assertIn(label, chips)

    def test_team_tables_say_us_and_them(self):
        for name in ("team.html", "team_online.html"):
            html = src("ui", "templates", name)
            self.assertIn("{{ _('common.us') }}</span><span class=\"hs-val\" id=\"score-us\"", html)
            self.assertIn("{{ _('common.them') }}</span><span class=\"hs-val\" id=\"score-them\"", html)


class HelloHintTests(unittest.TestCase):
    def test_only_before_the_first_move(self):
        panels = src("ui", "templates", "partials", "side_panels.html")
        self.assertIn('class="qc-latest qc-hello"', panels)
        js = src("ui", "static", "js", "side-panels.js")
        self.assertIn("root.classList.add('qc-moved')", js)
        self.assertIn(".qc.qc-moved .qc-latest.qc-hello", src("ui", "static", "css", "turn.css"))
