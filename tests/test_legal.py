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
