"""App feel (branch app-feel), Parts 4-6: the compact in-game header on
phones, the last move above the table, the decorated felt. Markup and CSS
here; tools/perf/appshots.py measures the real layout in a browser."""
from __future__ import annotations

import os
import re

from tests.test_game_screen import online_page, solo_page, team_page
from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ui", "static")


def css(name):
    return open(os.path.join(STATIC, *name.split("/")), encoding="utf-8").read()


def header(html):
    return html[html.index('<header class="hud'):html.index("</header>")]


class CompactHeaderTests(WebTestCase):
    def test_every_game_page_has_the_back_button(self):
        for name, html, leave, slot in (("solo", solo_page(), "", True),
                                        ("online", online_page(), "#hud-leave-btn", True),
                                        ("team", team_page(), "#team-quit-btn", False)):
            head = header(html)
            self.assertIn(f'class="hud-game-back" data-leave="{leave}"', head, name)
            self.assertEqual('id="hud-score-slot"' in head, slot, name)
            if leave:
                self.assertIn(f'id="{leave[1:]}"', html, name)           # what it presses exists
        self.assertIn('id="table-match-scores"', solo_page())          # the pills stay in the page (moved on phones)

    def test_2v2_online_header(self):
        src = open(os.path.join(os.path.dirname(STATIC), "templates", "team_online.html"), encoding="utf-8").read()
        self.assertIn("{% if active %}{{ hud_game_back('#t-leave-btn') }}{% endif %}", src)

    def test_not_outside_a_game(self):
        p = Player()
        home = p.http.get("/").get_data(as_text=True)                   # the start screen
        self.assertNotIn('class="hud-game-back"', home)
        self.assertNotIn('class="hud-game-back"', p.http.get("/team").get_data(as_text=True))   # 2v2 setup
        self.assertNotIn('class="hud-game-back"', p.http.get("/profile").get_data(as_text=True))

    def test_phone_css(self):
        ui = css("css/game-ui.css")
        block = ui[ui.index("Compact game header"):]
        self.assertIn("--topbar-h: 48px", block)
        for hidden in (".hud-brand", ".team-mode-tag", ".hud-user-wrap", "#hud-leave-btn", "#t-leave-btn", "form.inl"):
            self.assertIn(hidden, block[:block.index("display: none !important")], hidden)
        self.assertIn(".hud > .hud-score-slot { display: flex;", block)
        # The 2v2 board no longer keeps the bottom bar's room twice (the page scrolled).
        self.assertIn(".team-board { padding-bottom: .35rem; }", block)
        st = css("style.css")
        fit = st[st.index("PHONE TABLE FIT"):st.index("CAPTURE PICKER")]
        self.assertIn("calc(100dvh - var(--card-h) - var(--card-back-h) - 298px)", fit)   # 42px more for the felt
        self.assertRegex(fit, r"min-height: 800px\) \{\s*body\.session-game[^{]+\{ --card-w: 76px;")
        self.assertTrue(re.search(r"min\(72px, calc\(\(100vw - 64px\) / 5\)\)", fit))
