"""Legal pages and the facts behind them (docs/LEGAL-FACTS.md): no request to
another host from our pages (fonts are self-hosted), the impressum, privacy
policy and terms."""
from __future__ import annotations

import os
import re
from pathlib import Path

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)

ROOT = Path(__file__).resolve().parent.parent
# src= / href= / url() pointing to another host, in what the browser loads.
_EXTERNAL_LOAD = re.compile(
    r"""<(?:script|link|img|iframe|source|audio|video)\b[^>]*\b(?:src|href)\s*=\s*["'](?:https?:)?//"""
    r"""|@import\s+url\(\s*["']?(?:https?:)?//|url\(\s*["']?https?://""", re.I)


class NoIpInLogsTests(WebTestCase):
    """The privacy page says our own logs hold no IP addresses: only Render's
    server logs may (7 days). Rate limits keep IPs in memory only."""

    LEVELS = {"debug", "info", "warning", "error", "exception", "critical", "log"}
    IP = re.compile(r"client_ip|remote_addr|access_route|X-Forwarded-For|REMOTE_ADDR|ip", re.I)

    def test_no_log_call_takes_an_ip(self):
        import ast
        bad = []
        files = [ROOT / "serve.py"] + [f for d in ("ui", "services", "models", "engine") for f in (ROOT / d).rglob("*.py")]
        for f in files:
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call):
                    continue
                fn = node.func
                is_log = (isinstance(fn, ast.Attribute) and fn.attr in self.LEVELS
                          and isinstance(fn.value, ast.Name) and fn.value.id in ("logger", "logging", "log", "LOG"))
                is_print = isinstance(fn, ast.Name) and fn.id == "print"
                if (is_log or is_print) and self.IP.search(ast.unparse(node)):
                    bad.append(f"{f.relative_to(ROOT)}:{node.lineno}")
        self.assertEqual(bad, [])

    def test_no_access_log(self):
        self.assertIn("log_output=False", (ROOT / "serve.py").read_text(encoding="utf-8"))
        app_py = (ROOT / "ui/app.py").read_text(encoding="utf-8")
        self.assertIn("logger=False", app_py)
        self.assertIn("engineio_logger=False", app_py)


class NoThirdPartyTests(WebTestCase):
    def test_templates_and_css_load_nothing_from_other_hosts(self):
        bad = []
        for folder, pattern in (("ui/templates", "**/*.html"), ("ui/static/css", "*.css")):
            for f in (ROOT / folder).glob(pattern):
                text = f.read_text(encoding="utf-8")
                for m in _EXTERNAL_LOAD.finditer(text):
                    bad.append(f"{f.relative_to(ROOT)}: {text[m.start():m.start() + 90]!r}")
                if "fonts.googleapis.com" in text or "fonts.gstatic.com" in text:
                    bad.append(f"{f.relative_to(ROOT)}: Google Fonts")
        self.assertEqual(bad, [])

    def test_self_hosted_fonts_exist(self):
        for css in ("ui/static/css/fonts.css", "ui/static/css/fonts-arabic.css"):
            text = (ROOT / css).read_text(encoding="utf-8")
            files = re.findall(r"url\('\.\./fonts/([^']+)'\)", text)
            self.assertTrue(files, css)
            for name in files:
                data = (ROOT / "ui/static/fonts" / name).read_bytes()
                self.assertEqual(data[:4], b"wOF2", name)
        self.assertIn("Open Font License", (ROOT / "ui/static/fonts/LICENSES.md").read_text(encoding="utf-8"))
        for fam in ("Cinzel", "Inter", "Caveat"):
            self.assertIn(f"font-family: '{fam}'", (ROOT / "ui/static/css/fonts.css").read_text(encoding="utf-8"))

    def test_pages_link_the_local_fonts(self):
        p = Player()
        for path in ("/", "/lobby", "/profile", "/rules"):
            html = p.http.get(path).get_data(as_text=True)
            self.assertIn("/static/css/fonts.css", html, path)
            self.assertNotIn("googleapis", html, path)
        p.post("/api/profile/locale", locale="ar-TN")
        self.assertIn("/static/css/fonts-arabic.css", p.http.get("/").get_data(as_text=True))
        self.assertEqual(p.http.get("/static/fonts/" + os.listdir(ROOT / "ui/static/fonts")[0]).status_code, 200)


from unittest import mock  # noqa: E402

from tests.admin_helpers import AdminTestCase  # noqa: E402
from services import legal  # noqa: E402

OP = {"LEGAL_NAME": "Max Mustermann", "LEGAL_ADDRESS": "Musterstraße 1\n12345 Berlin\nGermany",
      "LEGAL_EMAIL": "kontakt@example.org"}
NONE = {k: "" for k in OP}


def guests():
    from models.db import get_connection
    conn = get_connection()
    try:
        return conn.execute("SELECT COUNT(*) FROM guests").fetchone()[0]
    finally:
        conn.close()


class LegalPageTests(WebTestCase):
    def get(self, path, env=OP, client=None):
        with mock.patch.dict(os.environ, env):
            r = (client or app.test_client()).get(path)
        self.assertEqual(r.status_code, 200, path)
        return r, r.get_data(as_text=True)

    def test_every_page_in_every_language_without_a_guest(self):
        before = guests()
        for kind in legal.KINDS:
            for q, tl, d in (("en", "en", "ltr"), ("fr", "fr", "ltr"), ("ar", "ar", "rtl")):
                r, html = self.get(f"/{kind}?lang={q}")
                self.assertIn(f'id="legal-{kind}" lang="{tl}" dir="{d}"', html)
                self.assertNotIn("chk_id=", r.headers.get("Set-Cookie", ""))
                self.assertIn("legal-prevails", html)
                self.assertIn('<time datetime="2026-12-10">', html)
                self.assertNotIn("legal-missing", html)
        self.assertEqual(guests(), before)                       # reading them never makes a guest

    def test_operator_from_the_environment(self):
        _r, html = self.get("/impressum?lang=en")
        self.assertIn("Impressum / Legal notice", html)
        for part in ("Max Mustermann", "Musterstraße 1", "12345 Berlin", "mailto:kontakt@example.org",
                     "§ 5 DDG", "§ 18 Abs. 2 MStV", "§ 36 VSBG"):
            self.assertIn(part, html)
        self.assertEqual(legal.operator()["address"], [])        # outside the patch: nothing hard-coded
        with mock.patch.dict(os.environ, {"LEGAL_ADDRESS": "A 1 | 2 B"}):
            self.assertEqual(legal.operator()["address"], ["A 1", "2 B"])

    def test_not_configured_is_visible(self):
        for kind in legal.KINDS:
            _r, html = self.get(f"/{kind}", env=NONE)
            self.assertIn('id="legal-missing"', html)
            self.assertIn("LEGAL_NAME, LEGAL_ADDRESS, LEGAL_EMAIL", html)

    def test_privacy_states_the_facts(self):
        _r, html = self.get("/privacy?lang=en")
        for fact in ("Art. 6(1)", "<b>(b)</b>", "<b>(f)</b>", "<b>(a)</b>", "separate controllers", "Render",
                     "Neon", "Sentry", "35 days", "90 days", "2 to 24 hours", "§ 25(2) no. 2 TDDDG", "at least 16",
                     "Delete my account", "chk_id", "No ads, no selling of data", "Art. 15", "Art. 20", "Art. 21",
                     "Art. 7(3)", "supervisory authority"):
            self.assertIn(fact, html, fact)
        self.assertIn("Bayerisches Landesamt für Datenschutzaufsicht (BayLDA)", html)
        self.assertIn("91522 Ansbach", html)
        # Facebook's deletion callback: only Facebook's data when another method remains (accounts.unlink).
        self.assertIn("we delete only the Facebook data", html)
        self.assertIn("Otherwise, we delete the whole account", html)
        self.assertIn("servers in Frankfurt", html)
        self.assertIn("not to store IP addresses", html)
        self.assertIn("deleted after 7 days", html)
        self.assertIn("EU-U.S. Data Privacy Framework", html)
        self.assertIn("Better Stack", html)
        self.assertIn("we delete the stored photo at once", html)
        # social-basics: the public player number and the block list, and what account deletion does to them.
        self.assertIn("<b>Your player number.</b>", html)
        self.assertIn("never given to anyone else", html)
        self.assertIn("<h3>Blocked players</h3>", html)
        self.assertIn("the players you blocked and the blocks others set on you", html)
        self.assertNotIn("[VERIFY:", html)                                  # everything is checked now

    def test_terms_cover_the_rules(self):
        _r, html = self.get("/terms?lang=en")
        for fact in ("no real money", "no gambling", "One account per person", "scripts", "leaderboard",
                     "mute or ban an account, temporarily or permanently", "gross negligence", "life, body or health", "German law",
                     "mandatory law of the country where you live", "at least 16", "Changes to these terms"):
            self.assertIn(fact, html, fact)
        self.assertNotIn("[VERIFY:", html)                     # no separate warning action: nothing left to check

    def test_the_three_languages_have_the_same_sections(self):
        for kind in legal.KINDS:
            counts = {}
            for q in ("en", "fr", "ar"):
                _r, html = self.get(f"/{kind}?lang={q}")
                art = html.split('<article class="panel simple-panel legal-page"')[1].split("</article>")[0]
                counts[q] = (art.count("<h2"), art.count("legal-verify"), art.count("<li"), art.count("<tr"))
            self.assertEqual(counts["en"], counts["fr"], kind)
            self.assertEqual(counts["en"], counts["ar"], kind)

    def test_french_typography(self):
        _r, html = self.get("/privacy?lang=fr")
        text = re.sub(r"<[^>]+>", " ", html.split('class="legal-prevails"')[1].split("</article>")[0])
        self.assertNotRegex(text, r"\w [:;!?](\s|$)")           # U+202F before : ; ! ?

    def test_lang_link_does_not_change_the_saved_language(self):
        p = Player()
        p.post("/api/profile/locale", locale="fr")
        _r, html = self.get("/privacy?lang=ar", client=p.http)
        self.assertIn('lang="ar" dir="rtl"', html)
        self.assertIn('<html lang="fr"', p.http.get("/profile").get_data(as_text=True))


class LegalAdminTests(AdminTestCase):
    def test_dashboard_warns_in_production_when_missing(self):
        a = self.signed_in()
        with mock.patch.dict(os.environ, {**NONE, "RENDER": "true"}):
            self.assertEqual(legal.dashboard_warning(), ["LEGAL_NAME", "LEGAL_ADDRESS", "LEGAL_EMAIL"])
        with mock.patch.object(legal, "dashboard_warning", return_value=["LEGAL_EMAIL"]):
            html = a.get("/admin/").get_data(as_text=True)
        self.assertIn('id="legal-missing"', html)
        self.assertIn("<code>LEGAL_EMAIL</code>", html)
        with mock.patch.dict(os.environ, {**OP, "RENDER": "true"}):
            self.assertIsNone(legal.dashboard_warning())
        with mock.patch.dict(os.environ, NONE):
            self.assertIsNone(legal.dashboard_warning())          # locally: the pages' notice is enough


class LegalLinkTests(WebTestCase):
    LINKS = ('href="/impressum"', 'href="/privacy"', 'href="/terms"')

    def has_links(self, html, where):
        for link in self.LINKS:
            self.assertIn(link, html, (where, link))

    def test_footer_menu_sheet_and_first_visit(self):
        p = Player()
        home = p.http.get("/").get_data(as_text=True)
        self.assertIn('class="site-footer"', home)
        fv = home[home.index('id="first-visit"'):home.index("</aside>", home.index('id="first-visit"'))]
        for link in self.LINKS:                                       # home-polish: not in the card
            self.assertNotIn(link, fv)
        sheet = home[home.index('id="signin-sheet"'):home.index("</dialog>", home.index('id="signin-sheet"'))]
        self.has_links(sheet, "sign-in sheet")
        for path in ("/lobby", "/profile", "/rules", "/friends", "/privacy"):
            html = p.http.get(path).get_data(as_text=True)
            self.assertIn('class="site-footer"', html, path)
            self.has_links(html.split('class="site-footer"')[1], path)

    def test_game_pages_have_them_in_the_menu(self):
        a, _b, room_id, _m = self.room_1v1()
        html = a.http.get(f"/play/{room_id}").get_data(as_text=True)
        menu = html[html.index('id="hud-user-dropdown"'):html.index("</div>", html.index("hud-menu-legal"))]
        self.has_links(menu, "game menu")
        self.assertIn('target="_blank" rel="noopener"', menu)           # the game stays open

    def test_pages_work_without_script_or_cookies(self):
        html = app.test_client().get("/terms?lang=en", headers={"User-Agent": "curl/8"}).get_data(as_text=True)
        body = re.sub(r"<script\b.*?</script>", "", html, flags=re.S)
        self.assertIn("One account per person", body)                   # the text is in the HTML itself


class AdminLoginLinkTests(AdminTestCase):
    def test_admin_login_links(self):
        from tests.admin_helpers import AdminClient
        html = AdminClient().get("/admin/login").get_data(as_text=True)
        for kind in ("impressum", "privacy", "terms"):
            self.assertIn(f'href="/{kind}?lang=en"', html)
