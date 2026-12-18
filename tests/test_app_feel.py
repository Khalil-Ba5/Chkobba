"""App feel (branch app-feel), Parts 4-6: the compact in-game header on
phones, the last move above the table, the decorated felt. Markup and CSS
here; tools/perf/appshots.py measures the real layout in a browser."""
from __future__ import annotations

import os
import re
from unittest import mock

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


class LastMoveTopTests(WebTestCase):
    """Part 5: the newest move, one line at the top of the table on phones;
    "This match" keeps the whole match."""

    def test_one_live_move_display_per_page(self):
        for name, html in (("solo", solo_page()), ("online", online_page()), ("team", team_page())):
            self.assertEqual(html.count('id="last-move-top"'), 1, name)
            m = re.search(r'<button type="button" class="last-move-top" id="last-move-top"[^>]*>', html)
            self.assertIn('aria-controls="qc-match"', m.group(0), name)        # a tap opens This match
            for gone in ('id="last-moves"', 'id="last-move-window"', "lmw-"):
                self.assertNotIn(gone, html, (name, gone))
        tpl = os.path.join(os.path.dirname(STATIC), "templates")
        for page in ("index.html", "team.html", "team_online.html", "play.html"):
            self.assertNotIn("last-move-window", open(os.path.join(tpl, page), encoding="utf-8").read(), page)
        self.assertNotIn("renderLastMove(", css("js/team-table.js"))

    def test_script(self):
        js = css("js/side-panels.js")
        add = js[js.index("function add("):js.index("function move(")]
        # Moves: the last two in the sheet, the newest on the top line, never in the bar.
        self.assertIn("while (list.children.length > MOVES_KEPT) list.lastChild.remove();", add)
        self.assertLess(add.index("lastMove(li);\n      return;"), add.index("$('qc-latest')"))
        self.assertIn("var MOVES_KEPT = 2;", js)        # only the last two moves, and no longer list on the client
        fit = js[js.index("function fitTop"):js.index("function chip")]
        for s in ("#table-match-scores", ".team-scores", "#seat-2 .seat-head", ".opp-zone .zone-identity"):
            self.assertIn(s, js[js.index("var TOP_ABOVE"):js.index("function fitTop")], s)
        self.assertIn("data-rows', free >= LM_LINE + 2 ? 1 : 0", fit)        # no room: hidden, never over a player
        self.assertIn("lm.textContent = '';", js)                             # newest only

    def test_styles(self):
        bar = css("css/bar.css")
        self.assertIn(".last-move-top { display: none; }", bar)             # wide screens: the panel beside the table
        block = bar[bar.index(".qc.dock .last-move-top.has-moves"):]
        self.assertIn("position: fixed;", block[:block.index("}")])          # floats: the table keeps its size
        self.assertIn("body:has(.selection-hint:not(:empty)) .qc.dock .last-move-top", bar)
        self.assertIn("body:has(.conn-banner.show) .qc.dock .last-move-top { display: none; }", bar)
        self.assertIn(".qc.dock .qc-moves { flex: 0 1 auto; max-height: 34vh; overscroll-behavior: contain; }", bar)
        self.assertNotIn("last-move-window", css("style.css"))


class FeltTests(WebTestCase):
    """Table restore: the felt as it was before Part 6 (smooth velvet green, soft
    light), with the faint brand words and the four suits in the centre. The words
    are ONE config value (services/brand.py FELT_TEXT)."""

    def test_watermark_on_every_table(self):
        from services import brand
        for name, html in (("solo", solo_page()), ("team", team_page()), ("online", online_page())):
            self.assertEqual(html.count('class="felt-logo"'), 1, name)
            self.assertIn(f">{brand.FELT_TEXT['top']}</text>", html, name)
            self.assertIn(f">{brand.FELT_TEXT['main']}</text>", html, name)
            self.assertEqual(html.count("<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 400 220\""), 1, name)
        tpl = os.path.join(os.path.dirname(STATIC), "templates")
        for page in ("index.html", "play.html", "team.html", "team_online.html"):
            self.assertIn("partials/felt_logo.html", open(os.path.join(tpl, page), encoding="utf-8").read(), page)

    def test_words_follow_the_config(self):
        from services import brand
        with mock.patch.object(brand, "FELT_TEXT", {"top": "Zorro", "main": "TESTWORD"}):
            html = solo_page()
        self.assertIn(">TESTWORD</text>", html)
        self.assertIn(">Zorro</text>", html)
        self.assertNotIn(">CHKOBBA</text>", html)
        self.assertEqual(brand.FELT_TEXT["main"], "CHKOBBA")
        with mock.patch.dict(os.environ, {"FELT_TEXT": "a|B"}):
            import importlib
            importlib.reload(brand)
            self.assertEqual(brand.FELT_TEXT, {"top": "a", "main": "B"})
        importlib.reload(brand)

    def test_felt_is_the_smooth_one(self):
        st = css("style.css")
        felt = st[st.index("FELT — green playing surface"):st.index("2.5D table")]
        self.assertIn("radial-gradient(ellipse 80% 70% at 50% 50%, #1a4d33 0%, #123d28 55%, var(--felt-deep) 100%) padding-box", felt)
        self.assertNotIn("repeating-linear-gradient", felt)                # no crosshatch grain
        self.assertNotIn("felt-emblem", st)                                # no large line emblem
        self.assertFalse(os.path.exists(os.path.join(STATIC, "img", "felt-emblem.svg")))
        self.assertNotIn("animation", felt)
        self.assertNotIn("transition", felt)
        logo = st[st.index(".felt-logo {"):]
        self.assertIn("opacity: .13;", logo[:logo.index("}")])             # faint
        self.assertIn("pointer-events: none;", logo[:logo.index("}")])
