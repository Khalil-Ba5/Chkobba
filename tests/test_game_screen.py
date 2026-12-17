"""Game screen polish on phones: the last moves under the hand, neutral brand
placeholders, the timer badge, the Chkobba counts, the capture piles, the
score labels, the "This match" order and the in-game top bar. The browser
side is checked with tools/perf/gameshots.py; these check what the server
sends and the shared scripts and styles."""
from __future__ import annotations

import os
import re

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(*parts):
    return open(os.path.join(ROOT, "ui", *parts), encoding="utf-8").read()


def solo_page(p=None, lang=None):
    p = p or Player()
    p.http.post("/start", data={"target_score": 11, "_csrf_token": p.csrf})
    headers = {"Accept-Language": lang} if lang else {}
    return p.http.get("/", headers=headers).get_data(as_text=True)


def team_page(p=None):
    p = p or Player()
    p.http.post("/team/start", data={"target_score": 11, "_csrf_token": p.csrf})
    return p.http.get("/team").get_data(as_text=True)


def online_page(lang=None):
    """An online 1v1 table with both players in, seen by the host."""
    host, guest = Player(), Player()
    room = host.post("/api/rooms/invite", target_score=11).get_json()["room_id"]
    guest.post(f"/api/rooms/{room}/join")
    headers = {"Accept-Language": lang} if lang else {}
    return host.http.get(f"/play/{room}", headers=headers).get_data(as_text=True)


def all_pages():
    """The three tables a test can open here (2v2 online shows its table only
    once a game runs; its template shares the same partials, checked below)."""
    return {"solo": solo_page(), "team": team_page(), "online": online_page()}


class LastMovesTests(WebTestCase):
    def test_every_game_page_has_the_strip(self):
        for name, html in all_pages().items():
            with self.subTest(name):
                m = re.search(r'<button type="button" class="last-moves" id="last-moves"[^>]*>', html)
                self.assertIsNotNone(m)
                self.assertIn('aria-controls="qc-match"', m.group(0))           # a tap opens This match
        self.assertIn("{% include 'partials/side_panels.html' %}", _src("templates", "team_online.html"))

    def test_script_and_styles(self):
        js = _src("static", "js", "side-panels.js")
        for s in ("function lastMoves", "function fitLast", "setMatch(true)", "card-chip",
                  "prefers-reduced-motion", "translateY("):
            self.assertIn(s, js)
        # Only transform and opacity are animated.
        for frames in re.findall(r"\.animate\(\[(.*?)\]", js, re.S):
            self.assertNotRegex(frames, r"\b(top|left|height|width|margin)\s*:")
        css = _src("static", "css", "bar.css")
        self.assertIn('.last-moves[data-rows="1"] .lm-line + .lm-line', css)
        self.assertRegex(css, r"@media \(max-height: 700px\) \{ \.qc\.dock \.last-moves \.lm-line \+ \.lm-line \{ display: none; \} \}")
        self.assertIn(".qc.dock .last-moves .lm-line + .lm-line { opacity: .5; }", css)
        self.assertIn(".last-moves { display: none; }", css)                     # wide screens: the panel

    def test_hello_hint_only_before_the_first_move(self):
        css = _src("static", "css", "bar.css")
        self.assertIn(".qc.dock.qc-moved .qc-talk > .qc-latest.qc-hello", css)
        js = _src("static", "js", "side-panels.js")
        self.assertIn("root.classList.add('qc-moved')", js)


class BrandPlaceholderTests(WebTestCase):
    def test_no_placeholder_brand_on_the_table(self):
        for name, html in all_pages().items():
            with self.subTest(name):
                self.assertNotIn("felt-logo", html)                 # the felt watermark is gone
                self.assertNotIn("orchom", html.lower())
        self.assertFalse(os.path.exists(os.path.join(ROOT, "ui", "static", "orchom-chkobba-logo.svg")))
        self.assertNotIn("orchom", _src("static", "style.css").lower())

    def test_card_back_has_no_letters(self):
        svg = _src("static", "card-back.svg")
        self.assertNotIn("<text", svg)
        self.assertNotIn("OC", re.sub(r"<!--.*?-->", "", svg, flags=re.S))
        self.assertFalse(os.path.exists(os.path.join(ROOT, "ui", "static", "oc-card-back.svg")))
        self.assertIn("/static/card-back.svg", _src("static", "style.css"))


class TimerBadgeTests(WebTestCase):
    def test_badge_on_the_top_start_corner(self):
        css = _src("static", "css", "turn.css")
        rule = re.search(r"\.turn-num \{(.*?)\}", css, re.S).group(1)
        self.assertIn("top: -9px", rule)
        self.assertIn("inset-inline-start: -10px", rule)
        self.assertNotIn("bottom:", rule)                 # never below the avatar, where the name is
        self.assertNotIn("inset-inline-end", rule)        # never after it (2v2 partner: the name)


class ChkobbaCountTests(WebTestCase):
    def test_a_labelled_count_instead_of_the_star(self):
        for name, html in (("solo", solo_page()), ("online", online_page())):
            with self.subTest(name):
                self.assertNotIn("0✦", html)
                self.assertEqual(html.count('<span class="chk-count" role="img" aria-label="0 Chkobbas this match" '
                                            'title="0 Chkobbas this match"><span aria-hidden="true">🧹</span> <b>0</b></span>'), 2)
        fr = solo_page(lang="fr")
        self.assertIn('aria-label="0 Chkobba dans ce match"', fr)
        ar = solo_page(lang="ar-TN")
        self.assertIn('aria-label="حتى شكبّة في الماتش هذا"', ar)

    def test_the_script_builds_the_same_markup(self):
        js = _src("static", "js", "side-panels.js")
        self.assertIn("function chkCount", js)
        self.assertIn("table.chkobbas_count", js)
        for page in ("index.html", "play.html"):
            src = _src("templates", page)
            self.assertNotIn("✦</span>", src)
            self.assertEqual(src.count("window.ChkPanels.chkCount(st."), 2)


class CapturePileTests(WebTestCase):
    def test_empty_piles_draw_nothing_and_fade_in(self):
        css = _src("static", "css", "bar.css")
        self.assertNotIn("dashed", re.sub(r"/\*.*?\*/", "", css, flags=re.S))   # rules, not comments
        self.assertIn(".cap-pile::after { display: none !important; }", css)
        rule = re.search(r"\.cap-pile:not\(:has\(\.pile-card\)\) \{(.*?)\}", css, re.S).group(1)
        self.assertIn("opacity: 0", rule)
        self.assertIn("scale: .9", rule)
        self.assertNotIn("display: none", rule)                  # keeps its place: nothing moves
        self.assertIn(".cap-pile { transition: opacity .28s ease, scale .28s", css)


def _score_labels(html):
    bar = re.search(r'id="table-match-scores".*?</div>\s*</div>\s*</div>', html, re.S).group(0)
    return re.findall(r'<span class="table-score-lbl[^"]*"[^>]*>([^<]*)</span>', bar)


class ScoreLabelTests(WebTestCase):
    def test_1v1_against_a_bot_names_the_bot(self):
        labels = _score_labels(solo_page())
        self.assertEqual(labels[0], "You")
        self.assertNotIn("Them", labels)
        self.assertTrue(labels[2] and labels[2] != "Them")

    def test_1v1_online_uses_the_opponents_short_name(self):
        host, guest = Player(), Player()
        guest.post("/api/profile/name", name="Abdelwaheb Ben Salah")
        room = host.post("/api/rooms/invite", target_score=11).get_json()["room_id"]
        guest.post(f"/api/rooms/{room}/join")
        html = host.http.get(f"/play/{room}").get_data(as_text=True)
        self.assertEqual(_score_labels(html)[2], "Abdelwaheb")
        self.assertIn('id="table-score-opp-lbl" dir="auto" title="Abdelwaheb Ben Salah"', html)

    def test_2v2_keeps_us_and_them(self):
        html = team_page()
        self.assertNotIn('id="table-match-scores"', html)
        self.assertIn('<span class="hs-label">Us</span>', html)              # teams: "Us" and "Them"
        self.assertIn('<span class="hs-label">Them</span>', html)

    def test_this_match_names_the_opponents_column_in_1v1(self):
        panel = re.search(r'id="qc-match".*?</section>', solo_page(), re.S).group(0)
        heads = re.findall(r'<th scope="col">([^<]*)</th>', panel)
        self.assertEqual(heads[0], "You")
        self.assertNotEqual(heads[1], "Them")
        team = re.search(r'id="qc-match".*?</section>', team_page(), re.S).group(0)
        self.assertIn('<th scope="col">Them</th>', team)

    def test_script_updates_the_label(self):
        js = _src("static", "js", "side-panels.js")
        self.assertIn("function scoreName", js)
        self.assertEqual(_src("templates", "play.html").count("ChkPanels.scoreName("), 3)


class ThisMatchTests(WebTestCase):
    def test_the_order_is_explicit_in_three_languages(self):
        for lang, text in (("en", "Last moves (newest at the top)"),
                           ("fr", "Derniers coups (le plus récent en haut)"),
                           ("ar-TN", "آخر اللعبات (الجديدة الفوق)")):
            with self.subTest(lang):
                html = solo_page(lang=lang)
                self.assertIn(f'<h3 class="qc-sub">{text}</h3>', html)

    def test_no_live_standing_of_the_points(self):
        # Counting Karta, Dinari, the 7aya and Bermila is part of the game:
        # the sheet keeps cards taken and Chkobbas, nothing else.
        panel = re.search(r'id="qc-match".*?</section>', solo_page(), re.S).group(0)
        rows = re.findall(r'<th scope="row">([^<]*)</th>', panel)
        self.assertEqual(rows, ["Cards taken", "Chkobbas"])
        for word in ("Karta", "Dinari", "7aya", "Bermila"):
            self.assertNotIn(word, panel)


class TopBarTests(WebTestCase):
    def test_leave_replaces_the_lobby_link_online(self):
        html = online_page()
        hud = re.search(r'<header class="hud">.*?</header>', html, re.S).group(0)
        self.assertNotIn(">Lobby<", hud)
        self.assertIn('<button type="button" class="hud-btn" id="hud-leave-btn">Leave</button>', hud)
        self.assertIn("document.getElementById('hud-leave-btn')", html)        # opens the confirmation
        self.assertIn('id="leave-game-modal"', html)

    def test_the_confirmation_explains_the_forfeit(self):
        # The dialog's online text comes from the page's i18n bundle (leave.msg_online).
        # The seconds are the room's real reconnect window (services/reconnect.py), never a number in the text.
        p = Player()
        for lang, part in (("en", "If you are not back within {{s}} seconds, the computer takes your seat: "
                                  "you lose by forfeit and your opponent wins."),
                           ("fr", "Quitter ce match ? Si tu ne reviens pas dans les {{s}} secondes, l’ordi "
                                  "prend ta place : tu perds par forfait et ton adversaire gagne."),
                           ("ar-TN", "كان ما ترجعش في {{s}} ثانية، الكمبيوتر ياخو بلاصتك: تخسر بالفورفي والخصم يربح.")):
            with self.subTest(lang):
                js = p.http.get(f"/i18n/{lang}.js").get_data(as_text=True)     # ensure_ascii=False
                self.assertIn(part, js)

    def test_no_globe_in_a_game_and_languages_in_the_menu(self):
        css = _src("static", "style.css")
        self.assertIn("body.session-game .hud .lang-wrap { display: none; }", css)
        self.assertIn("body.session-game .hud-menu-langs { display: block;", css)
        html = solo_page()
        self.assertIn('class="session-game', html)
        menu = re.search(r'<div class="hud-menu-langs".*?</div>', html, re.S).group(0)
        self.assertEqual(len(re.findall(r'data-lang="', menu)), 3)
        self.assertIn('data-lang="en"\n                    aria-checked="true"', menu)

    def test_connection_dot_is_labelled_and_reconnecting_is_orange(self):
        for name, html in (("solo", solo_page()), ("online", online_page())):
            with self.subTest(name):
                self.assertIn('<span class="conn-dot" id="conn-dot" role="img" aria-label="Connecting…" title="Connecting…"></span>', html)
        js = _src("static", "js", "socket-client.js")
        self.assertIn("'reconnecting'", js)
        self.assertIn("dot.setAttribute('aria-label', text)", js)
        self.assertIn("reconnect_failed", js)
        css = _src("static", "style.css")
        # Reconnecting: full-strength amber with a spreading ring, never faded.
        self.assertIn(".conn-dot.reconnecting {\n    background: #ffb22e;", css)
        self.assertIn("animation: connRing", css)
        self.assertNotIn("connPulse", css)
        self.assertIn(".conn-dot.disconnected {\n    background: #e53935;", css)
