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
        html = p.http.get("/settings").get_data(as_text=True)
        self.assertIn('id="set-turn-vibrate"', html)
        self.assertNotRegex(html, r'id="set-turn-vibrate"[^>]*checked')
        self.assertIn(">Vibrations<small", html)                # one switch: buttons, cards, Chkobba, my turn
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
    def test_you_the_target_and_the_opponents_name(self):
        # 1v1: "You", the target, and the opponent's short name (not "Them":
        # there is one opponent; tests/test_game_screen.py ScoreLabelTests).
        p = Player()
        p.post("/api/profile/name", name="Karim")
        p.http.post("/start", data={"target_score": 11, "_csrf_token": p.csrf})
        html = p.http.get("/").get_data(as_text=True)
        chips = re.search(r'id="table-match-scores".*?</div>\s*</div>\s*</div>', html, re.S).group(0)
        self.assertNotIn("table-opp-name", chips)
        self.assertNotIn("Karim", chips)                         # my own name: "You"
        for label in (">You<", ">Target<"):
            self.assertIn(label, chips)
        self.assertNotIn(">Them<", chips)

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


class BottomBarTests(WebTestCase):
    def bar(self, html):
        return re.search(r'<div class="qc-row qc-bar-row">(.*?)\n        </div>', html, re.S).group(1)

    def test_bot_game_has_this_match_and_rules_only(self):
        p = Player()
        room_id = p.post("/api/rooms/create-bot").get_json()["room_id"]
        bar = self.bar(p.http.get(f"/play/{room_id}").get_data(as_text=True))
        self.assertIn('id="qc-match-btn"', bar)
        self.assertIn("data-guide-toggle", bar)                 # Rules
        for absent in ("qc-emoji", "qc-emoji-more", "qc-unread"):
            self.assertNotIn(absent, bar)

    def test_online_table_has_rules_reactions_and_chat(self):
        a, b = Player(), Player()
        room_id = a.post("/api/rooms/invite").get_json()["room_id"]
        b.post(f"/api/rooms/{room_id}/join")
        web.GameManager.create_mp(room_id, 11, app.game_store, 0)
        html = a.http.get(f"/play/{room_id}").get_data(as_text=True)
        bar = self.bar(html)
        for needle in ('id="qc-match-btn"', 'id="qc-rules-btn"', 'class="qc-item qc-emoji"', 'id="qc-emoji-more"',
                       'id="qc-toggle"', 'class="qc-unread"'):
            self.assertIn(needle, bar)
        self.assertIn('id="qc-rules"', html)                    # the rules sheet
        self.assertIn('id="qc-chat-close"', html)
        self.assertIn('id="qc-input"', html)                    # friends table: free text

    def test_a_table_of_bots_has_no_chat(self):
        tpl = src("ui", "templates", "team_online.html")
        self.assertIn("{% set sp_chat = ns.people %}", tpl)

    def test_one_row_sheets_and_safe_areas(self):
        css = src("ui", "static", "css", "bar.css")
        self.assertIn(".qc.dock .qc-talk > * { display: none; }", css)          # closed: one row only
        self.assertIn("env(safe-area-inset-bottom)", css)
        self.assertIn("html.kb-up .qc.dock .qc-talk { bottom: var(--kb, 0px)", css)
        self.assertIn("@media (max-width: 460px)", css)                         # reactions fold
        self.assertIn(".cap-pile::after { display: none !important; }", css)   # empty piles: no slot (test_game_screen)
        js = src("ui", "static", "js", "side-panels.js")
        for needle in ("'open-match': 'qc-match-btn'", "'open-rules': 'qc-rules-btn'", "visualViewport",
                       "has-unread", "setTimeout(function () { b.remove(); }, 4000)"):
            self.assertIn(needle, js)
        for name in TABLES:
            self.assertIn("css/bar.css", src("ui", "templates", name), name)
