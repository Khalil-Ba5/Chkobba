"""Home page polish on phones (branch home-polish): the first-visit card
without legal links, one compact profile line, the two mode tiles, the first
goals without "Not yet", and MIN_ONLINE_TO_SHOW for the players-online pill."""
from __future__ import annotations

import json
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from tests.test_web import Player, WebTestCase, app  # noqa: F401  (sets up the test DB)
from services import settings as S, stats
from models import admin as A

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "ui/static/css/ux.css").read_text(encoding="utf-8")
LEGAL = ('href="/impressum"', 'href="/privacy"', 'href="/terms"')


def part(html, start, end):
    i = html.index(start)
    return html[i:html.index(end, i)]


def home(p, lang="en"):
    p.post("/api/profile/locale", locale=lang)
    return p.http.get("/").get_data(as_text=True)


class FirstVisitCardTests(WebTestCase):
    def test_no_legal_links_in_the_card(self):
        html = home(Player())
        card = part(html, 'id="first-visit"', "</aside>")
        for link in LEGAL:
            self.assertNotIn(link, card)
        self.assertIn('id="fv-account"', card)                    # "I already have an account" stays
        footer = html.split('class="site-footer"')[1]
        sheet = part(html, 'id="signin-sheet"', "</dialog>")
        for link in LEGAL:
            self.assertIn(link, footer)
            self.assertIn(link, sheet)


class ProfileLineTests(WebTestCase):
    def test_one_line_name_and_xp_bar_no_second_avatar(self):
        html = home(Player())
        head = part(html, 'class="m-head"', "</a>")
        self.assertNotIn("avatar", head)
        self.assertIn("landing-player-name", head)
        self.assertIn('role="progressbar"', head)
        self.assertNotIn("m-head-lvl", html)                      # the level is in the top bar's chip
        self.assertIn('class="hud-user-level"', html)                # the top bar chip keeps avatar + level

    def test_css_one_line(self):
        rule = re.search(r"\.m-head \{([^}]*)\}", CSS).group(1)
        self.assertIn("display: flex", rule)
        self.assertNotIn("flex-direction: column", rule)
        self.assertNotIn(".m-head-avatar", CSS)


class ModeTileTests(WebTestCase):
    HINTS = {"en": ("Private link to share", "1v1 or 2v2 · 3 levels"),
             "fr": ("Lien privé à partager", "1v1 ou 2v2 · 3 niveaux"),
             "ar-TN": ("رابط خاصّ تبعثو", "3 مستويات · 1v1 ولا 2v2")}

    def test_short_hints_in_three_languages(self):
        for lang, (friends, bots) in self.HINTS.items():
            m = json.loads((ROOT / f"locales/{lang}.json").read_text(encoding="utf-8"))["home"]["m"]
            self.assertEqual((m["friends_hint"], m["bots_hint"]), (friends, bots), lang)
            self.assertLessEqual(max(len(friends), len(bots)), 24, lang)

    def test_titles_on_the_first_row_one_line(self):
        self.assertRegex(CSS, r"\.m-tile b, \.m-tile small \{[^}]*white-space: nowrap")
        self.assertRegex(CSS, r"\.m-tile small \{[^}]*grid-column: 1 / -1")
        self.assertNotRegex(CSS, r"\.m-tile \.mode-icon \{[^}]*grid-row: span 2")


class GoalTests(WebTestCase):
    def test_no_not_yet_text_done_stays(self):
        p = Player()
        stats.record_game(p.guest_id, match_key=f"{p.guest_id}-1", result="W", mode="solo", category="bot",
                          opponents=["Sidi Daoued"], my_score=11, opp_score=5)
        html = home(p)
        goals = part(html, 'id="first-goals"', "</ul>")
        self.assertNotIn("Not yet", goals)
        self.assertEqual(goals.count('class="goal-state"'), 1)
        win = part(goals, 'data-goal="win"', "</li>")
        self.assertIn(">Done<", win)
        for lang in ("en", "fr", "ar-TN"):
            g = json.loads((ROOT / f"locales/{lang}.json").read_text(encoding="utf-8"))["goals"]
            self.assertNotIn("todo", g, lang)


class MinOnlineTests(WebTestCase):
    def setUp(self):
        super().setUp()
        A.set_setting("min_online_to_show", None)
        S._cache.clear()
        self.addCleanup(S._cache.clear)

    def pills_hidden(self, env, online):
        """(the online card's pill hidden, /api/online's "show") for this env and count.
        The phone's "Live" badge follows it, and also stays hidden for one player."""
        with mock.patch.dict(os.environ, {"MIN_ONLINE_TO_SHOW": env}),                 mock.patch("services.presence.online_count", return_value=online):
            S._cache.clear()
            p = Player()
            html = p.http.get("/").get_data(as_text=True)
            pills = re.findall(r'<p class="online-pill js-online-pill"[^>]*>', html)
            badge = re.findall(r'<p class="online-pill js-online-pill m-live"[^>]*>', html)
            self.assertEqual((len(pills), len(badge)), (1, 1))    # the online card and the phone badge
            hidden = " hidden" in pills[0]
            self.assertEqual(" hidden" in badge[0], hidden or online < 2)
            return hidden, p.http.get("/api/online").get_json()["show"]

    def test_default_zero_always_shows(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("MIN_ONLINE_TO_SHOW", None)
            S._cache.clear()
            self.assertEqual(S.min_online_to_show(), 0)
        self.assertEqual(self.pills_hidden("0", 0), (False, True))

    def test_hidden_below_the_value(self):
        self.assertEqual(self.pills_hidden("20", 19), (True, False))
        self.assertEqual(self.pills_hidden("20", 20), (False, True))

    def test_render_yaml_has_it(self):
        self.assertRegex((ROOT / "render.yaml").read_text(encoding="utf-8"),
                         r'- key: MIN_ONLINE_TO_SHOW\n\s+value: "0"')


if __name__ == "__main__":
    unittest.main()
