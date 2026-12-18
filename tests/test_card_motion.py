"""Card motion (branch card-motion): the shared animation module's contracts,
and an optional browser check that plays a short game and finds no jump, pop,
gap, double, offset or covered card (tools/perf/motion.js).

The browser check needs Chrome: CHKOBBA_BROWSER_TESTS=1 to run it."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def src(*parts):
    return open(os.path.join(ROOT, *parts), encoding="utf-8").read()


ANIM = ("ui", "static", "js", "chkobba-anim.js")


class MotionModuleTests(unittest.TestCase):
    def test_tempo_and_rules_are_in_one_place(self):
        js = src(*ANIM)
        head = js[: js.index("function isRed")]
        for name in ("EASE", "PLAY_MS", "SHIFT_MS", "DEAL_FLY_MS", "DEAL_STEP_MS", "CAPTURE_TRAVEL_MS",
                     "BOT_REVEAL_FLIP_MS", "CHKOBBA_MS"):
            self.assertRegex(head, r"var %s = " % name)
        self.assertIn("only transform and opacity move", head)
        self.assertIn("prefers-reduced-motion", head)

    def test_rows_glide_on_top_of_the_turn_lift(self):
        js = src(*ANIM)
        glide = js[js.index("function _glide"):js.index("function _watchRow")]
        self.assertIn("translate:", glide)
        self.assertIn("composite: 'add'", glide)               # never replaces the lift
        for row in ("#hand-cards", "#bot-cards", "#seat-cards-1", "#seat-cards-2", "#seat-cards-3"):
            self.assertIn("'%s'" % row, js)
        watch = js[js.index("function _watchRow"):js.index("function _watchRows")]
        self.assertIn("REDUCED_MOTION", watch)
        check = watch[watch.index("function check()"):]
        self.assertNotIn("requestAnimationFrame", check)       # a change is measured before the paint

    def test_table_fit_sees_the_whole_deck_and_every_slot(self):
        js = src(*ANIM)
        fit = js[js.index("function fitTable"):js.index("function scatterAndFlip")]
        self.assertIn("'.table-card, .table-col'", fit)        # the memo key counts slots in columns
        self.assertIn("deckLayers", fit)
        self.assertIn(".pile-card, .deck-count", fit)          # the fanned stack, not only the badge
        self.assertIn("{ b: dr.height + 6 }", fit)             # rows may move up instead of shrinking

    def test_reveal_and_flights_are_in_the_top_layer(self):
        js = src(*ANIM)
        rev = js[js.index("function revealCard"):js.index("function floatingCard")]
        self.assertIn("document.body.appendChild(reveal)", rev)
        self.assertIn("'fixed'", rev)
        for page in ("play.html", "index.html"):
            html = src("ui", "templates", page)
            self.assertNotIn(".opp-zone .opp-reveal-card", html, page)

    def test_cut_card_flies_from_the_popup(self):
        js = src(*ANIM)
        self.assertIn("noteCutCard: noteCutCard", js)
        self.assertIn("_flyIn(order.shown, cf.r, { matchSize: true })", js)
        for page in ("play.html", "index.html"):
            html = src("ui", "templates", page)
            self.assertGreaterEqual(html.count("ChkAnim.noteCutCard(document.getElementById('cut-card-display'))"), 2, page)

    def test_deck_count_goes_down_card_by_card(self):
        js = src(*ANIM)
        self.assertIn("function setDeckCount", js)
        self.assertEqual(js.count("_deckCountdown("), 3)           # defined, deal, dealItems
        for page in ("play.html", "index.html"):
            html = src("ui", "templates", page)
            self.assertEqual(len(re.findall(r"dCount\.textContent ?= ?st\.deck_remaining;", html)), 2, page)
            self.assertEqual(html.count("ChkAnim.setDeckCount(st.deck_remaining||0)"), 2, page)
        self.assertIn("A.setDeckCount(n)", src("ui", "static", "js", "team-table.js"))

    def test_turn_cue_waits_for_cards_on_their_way(self):
        js = src("ui", "static", "js", "turn-ui.js")
        self.assertIn("A.flightsActive() > 0", js)
        self.assertIn("body > .opp-reveal-card, body > .card-in-flight", js)
        self.assertIn("style.visibility === 'hidden'", js)        # my hand still being dealt

    def test_2v2_table_always_slides(self):
        js = src("ui", "static", "js", "team-table.js")
        render = js[js.index("function renderTable"):js.index("function renderSeat")]
        self.assertIn("if (!snap) snap = A.takeSnap(null);", render)

    def test_2v2_move_never_draws_over_a_new_round(self):
        # M9: every timer of a move that is still playing checks that no new
        # round or view took over before it draws.
        js = src("ui", "static", "js", "team-table.js")
        move = js[js.index("function animateEvent"):js.index("function run(")]
        self.assertIn("var g0 = _gen;", move)
        for step in (r"function afterMove\(\) \{\s*if \(stale\(\)\) return;",
                     r"function fly\(\) \{\s*if \(stale\(temp\)\) return;",
                     r"function doTrail\(sourceEl\) \{\s*if \(stale\(sourceEl\)\) return;",
                     r"\.then\(function \(revealEl\) \{\s*if \(stale\(revealEl\)\) return;"):
            self.assertRegex(move, step)
        self.assertEqual(move.count("if (stale("), 6)

    def test_phone_panels_are_placed_without_measuring(self):
        js = src("ui", "static", "js", "side-panels.js")
        place = js[js.index("function place()"):js.index("function stats")]
        narrow = place[place.index("window.innerWidth < MIN_WIDE"):place.index("Always measure")]
        self.assertNotIn("getBoundingClientRect", narrow)


@unittest.skipUnless(os.environ.get("CHKOBBA_BROWSER_TESTS") == "1", "needs Chrome: CHKOBBA_BROWSER_TESTS=1")
class MotionBrowserTests(unittest.TestCase):
    BAD = ("jump", "pop", "gap", "double", "land", "covered", "clipped", "flicker")
    START_PX = 12         # a played card's copy may start up to 12 px off (REPORT.md, M5)

    def test_solo_game_moves_cleanly(self):
        out = tempfile.mkdtemp(prefix="motion-")
        env = dict(os.environ, TURNS="8", NORIG="1", PYTHONIOENCODING="utf-8")
        subprocess.run([sys.executable, os.path.join(ROOT, "tools", "perf", "motion.py"), out, "5991", "check",
                        "solo", "390x844@1"], cwd=ROOT, env=env, check=True, timeout=600)
        res = json.load(open(os.path.join(out, "check.motion.json"), encoding="utf-8"))["solo 390x844@1"]
        self.assertGreater(res.get("turns", 0), 0, res)
        bad = [i for i in res["issues"] if i[1] in self.BAD
               or i[1] == "start" and int(i[2].split("px")[0].split()[-1]) > self.START_PX]
        self.assertEqual(bad, [], bad)
        self.assertEqual(res.get("mismatches"), [], res.get("mismatches"))

    def test_2v2_new_round_is_dealt_over_a_capture_in_progress(self):
        # M9: a new round arrives while an opponent's capture still plays.
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "perf", "m9check.py"), "5992"],
                           cwd=ROOT, env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                           capture_output=True, text=True, encoding="utf-8", check=True, timeout=300)
        res = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertTrue(res["ok"], res)


if __name__ == "__main__":
    unittest.main()
