"""Game table UX (Part 5): the deck-cut popup explains each choice and holds
the instruction, one score above the table, the "How to score" panel open for
the first 3 finished games (then the player's saved choice), 6 and 9 underlined."""
from __future__ import annotations

import os
import re

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from services import stats

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _record(gid, n, abandoned=False):
    return stats.record_game(gid, match_key=f"t-{gid}-{n}", mode="solo", category="bot",
                             opponents=["Bot"], my_score=5, opp_score=11, result="L",
                             abandoned=abandoned)


def _start(p):
    p.http.post("/start", data={"target_score": 11, "_csrf_token": p.csrf})
    return p.http.get("/").get_data(as_text=True)


class CutPopupTests(WebTestCase):
    def _cutter_page(self):
        p = Player()
        for _ in range(20):                          # who cuts is random: try until it is us
            html = _start(p)
            if 'id="cut-keep-btn"' in html:
                return html
            p.post("/api/solo/leave")
        self.skipTest("the bot cut 20 times in a row")

    def test_each_choice_has_a_short_line_and_the_instruction_is_in_the_popup(self):
        html = self._cutter_page()
        self.assertIn("It goes into your hand with 2 more cards; 4 other cards go on the table.", html)
        self.assertIn("It goes face up on the table with 3 more; you get 3 other cards.", html)
        choose = "Choose: keep the cut card in hand or place it on the table."
        self.assertEqual(html.count(choose), 1)
        self.assertIn(f'<p class="cut-choice-lead">{choose}</p>', html)
        hint = re.search(r'<p id="selection-hint"[^>]*>(.*?)</p>', html, re.S).group(1)
        self.assertEqual(hint.strip(), "")                       # nothing in the top bar

    def test_the_js_popup_uses_the_same_markup(self):
        src = open(os.path.join(ROOT, "ui", "static", "js", "cut-popup.js"), encoding="utf-8").read()
        for key in ("cut.choose_hint", "cut.keep_help", "cut.discard_help", "cut-keep-btn", "cut-discard-btn"):
            self.assertIn(key, src)


class ScoreTests(WebTestCase):
    def test_one_score_on_the_table(self):
        html = _start(Player())
        self.assertNotIn("qc-score", html)                       # the panel's duplicate bars are gone
        self.assertNotIn("qc-target", html)
        self.assertIn("table-score", html)
        panel = re.search(r'id="qc-match".*?</section>', html, re.S).group(0)
        self.assertIn("qc-cards", panel)                         # the panel keeps the details


class ScoreHelpPanelTests(WebTestCase):
    def guide_closed(self, p):
        tag = re.search(r'<div id="side-panels" class="([^"]*)"', _start(p)).group(1)
        return "guide-closed" in tag

    def test_open_for_the_first_three_finished_games(self):
        p = Player()
        self.assertFalse(self.guide_closed(p))
        _record(p.guest_id, 1)
        _record(p.guest_id, 2)
        _record(p.guest_id, 3, abandoned=True)                   # not a finished game
        self.assertFalse(self.guide_closed(p))
        _record(p.guest_id, 4)
        self.assertTrue(self.guide_closed(p))

    def test_the_players_choice_is_saved(self):
        p = Player()
        self.assertEqual(p.post("/api/prefs", key="score_help", value="off").status_code, 200)
        self.assertTrue(self.guide_closed(p))
        for n in range(3):
            _record(p.guest_id, n)
        p.post("/api/prefs", key="score_help", value="on")
        self.assertFalse(self.guide_closed(p))
        self.assertEqual(stats.get_pref(p.guest_id, "score_help"), "on")

    def test_unknown_settings_are_refused(self):
        p = Player()
        r = p.post("/api/prefs", key="score_help", value="maybe")
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "bad_pref"))
        self.assertEqual(p.post("/api/prefs", key="admin", value="on").status_code, 400)


class CardFaceTests(WebTestCase):
    def test_six_and_nine_are_underlined(self):
        src = open(os.path.join(ROOT, "ui", "static", "js", "chkobba-anim.js"), encoding="utf-8").read()
        self.assertIn("(rank === '6' || rank === '9') ? ' c-ul'", src)
        css = open(os.path.join(ROOT, "ui", "static", "css", "ux.css"), encoding="utf-8").read()
        self.assertRegex(css, r"\.c-ul \{ text-decoration: underline")
