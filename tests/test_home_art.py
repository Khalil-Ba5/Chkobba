"""The home page's café scene: files, sizes, markup, and that no other screen has it."""
from __future__ import annotations

import json
import re
from pathlib import Path
from unittest import mock

from PIL import Image

from tests.test_web import WebTestCase, app  # noqa: F401  (sets up the test DB)

ROOT = Path(__file__).resolve().parent.parent
HOME = ROOT / "ui" / "static" / "img" / "home"


class HomeArtFilesTests(WebTestCase):
    def test_originals_kept_and_variants_built_from_one_list(self):
        from services import brand
        self.assertEqual(set(brand.HOME_ART), {"desktop", "phone"})
        manifest = json.loads((HOME / "art.json").read_text(encoding="utf-8"))
        for kind, name in brand.HOME_ART.items():
            self.assertTrue((ROOT / "assets" / "brand" / name).exists(), name)       # the original stays
            stem = Path(name).stem
            self.assertGreaterEqual(len(manifest[kind]), 2)                           # a small and a full size
            for v in manifest[kind]:
                self.assertEqual(Path(v["file"]).name.split("-")[0:2], stem.split("-"))
                self.assertTrue(v["file"].endswith(".webp"))

    def test_weights_and_sizes(self):
        manifest = json.loads((HOME / "art.json").read_text(encoding="utf-8"))
        for kind, limit_kb in (("desktop", 250), ("phone", 180)):
            sizes = []
            for v in manifest[kind]:
                p = ROOT / "ui" / "static" / v["file"]
                self.assertLess(p.stat().st_size / 1024, limit_kb, p.name)
                self.assertEqual(Image.open(p).size, (v["w"], v["h"]))
                sizes.append(v["w"])
            self.assertEqual(sizes, sorted(sizes))
            self.assertLess(sizes[0], sizes[-1])                                      # a smaller variant exists
        d = max(manifest["desktop"], key=lambda v: v["w"])
        p = max(manifest["phone"], key=lambda v: v["w"])
        self.assertGreater(d["w"] / d["h"], 1.5)                                      # wide
        self.assertLess(p["w"] / p["h"], 1.5)                                         # the phone scene: cropped to its useful top

    def test_art_urls_are_versioned(self):
        from ui import assets
        art = assets.home_art()
        for kind in ("desktop", "phone"):
            self.assertRegex(art[kind]["src"], r"^/static/img/home/.+\.webp\?v=[0-9a-f]{12}$")
            self.assertRegex(art[kind]["srcset"], r"\?v=[0-9a-f]{12} \d+w, ")
        self.assertIsNone(self._without_manifest())

    def _without_manifest(self):
        from ui import assets
        with mock.patch.object(assets, "STATIC_DIR", ROOT / "nowhere"):
            return assets.home_art()


class HomeArtPageTests(WebTestCase):
    def home(self, lang="fr"):
        c = app.test_client()
        c.set_cookie("chk_lang", lang)
        r = c.get("/")
        self.assertEqual(r.status_code, 200)
        return r.get_data(as_text=True)

    def test_markup(self):
        html = self.home()
        art = re.search(r'<div class="home-art" aria-hidden="true">(.*?)</div>', html, re.S).group(1)
        self.assertIn('<source media="(min-width: 1280px)"', art)
        self.assertRegex(art, r'<img src="/static/img/home/home-phone-\d+\.webp\?v=')
        self.assertIn('alt=""', art)
        self.assertIn('decoding="async"', art)
        self.assertIn('fetchpriority="low"', art)                  # never competes with the page
        self.assertNotIn('loading="lazy"', art)                    # it is above the fold: just low priority
        self.assertRegex(art, r'width="\d+" height="\d+"')         # reserved: no layout shift
        self.assertIn('<main class="home has-art">', html)
        self.assertRegex(html, r'href="/static/css/home-art\.css\?v=[0-9a-f]{12}"')
        self.assertIn("<noscript><style>.home-art img{opacity:1}</style></noscript>", html)

    def test_art_is_after_the_first_paint_content_in_priority_not_in_blocking(self):
        html = self.home()
        self.assertNotRegex(html, r'<link rel="preload"[^>]+home-')       # no preload of the art
        self.assertNotIn("<script", re.search(r'<div class="home-art".*?</div>', html, re.S).group(0))

    def test_page_without_the_art_still_renders(self):
        from ui import assets
        with mock.patch.object(assets, "home_art", return_value=None), \
                mock.patch.dict(app.jinja_env.globals, {"home_art": lambda: None}):
            html = self.home()
        self.assertNotIn('class="home-art"', html)
        self.assertIn('<main class="home">', html)

    def test_home_only(self):
        c = app.test_client()
        c.post("/api/profile/name", json={"name": "Art"})
        for path in ("/lobby", "/profile", "/rules", "/friends", "/privacy"):
            html = c.get(path).get_data(as_text=True)
            self.assertNotIn("home-art", html, path)

    def test_rtl_mirrors_the_wide_scene_only(self):
        css = (ROOT / "ui" / "static" / "css" / "home-art.css").read_text(encoding="utf-8")
        self.assertRegex(css, r'\[dir="rtl"\] \.home-art \{ transform: scaleX\(-1\); \}')
        wide = css[css.index("@media (min-width: 1280px)"):]
        self.assertIn('[dir="rtl"] .home-art', wide)
        self.assertEqual(css.count("transform: scaleX(-1);"), 1)                           # one rule; the banner is not flipped
        self.assertIn("inset-inline-end: 0", wide)                                        # logical: the side flips with dir
        self.assertIn("margin: 0; width: 100%", wide)                                       # full-width two-column grid now
        self.assertEqual(self.home("ar-TN").count('dir="rtl"') >= 1, True)

    def test_reduced_motion_and_text_scrim_not_needed(self):
        css = (ROOT / "ui" / "static" / "css" / "home-art.css").read_text(encoding="utf-8")
        self.assertIn("prefers-reduced-motion: reduce", css)
        self.assertIn("pointer-events: none", css)


class HomeLayoutTests(WebTestCase):
    """Wide screens: the mode cards are 3 across or 1 per row (never 2+1); the hero stays first."""

    def css(self):
        return (ROOT / "ui" / "static" / "css" / "home-art.css").read_text(encoding="utf-8")

    def test_cards_never_two_plus_one(self):
        css = self.css()
        wide = css[css.index("@media (min-width: 1280px)"):]
        self.assertRegex(wide, r"\.has-art \.play-modes \{ grid-template-columns: minmax\(0, 1fr\);")
        big = wide[wide.index("@media (min-width: 1600px)"):]
        self.assertIn("repeat(3, minmax(0, 1fr))", big)
        self.assertNotIn("repeat(2", wide)

    def test_hero_before_save_card_and_wrapper(self):
        css = self.css()
        self.assertRegex(css, r"\.has-art \.home-hero \{[^}]*order: -2")
        self.assertRegex(css, r"\.has-art \.acct-prompt \{ order: -1")
        c = app.test_client()
        c.post("/api/profile/name", json={"name": "Lay"})
        html = c.get("/").get_data(as_text=True)
        self.assertIn('<div class="home-main">', html)
        self.assertLess(html.index('<div class="home-main">'), html.index('class="home-lower"'))

    def test_lower_row_fills_the_right_column(self):
        css = self.css()
        self.assertRegex(css, r"\.has-art \.home-lower \{\s*grid-column: 2; grid-row: 1;")


class PhoneHomeTests(WebTestCase):
    """The phone home (branch mobile-home): badge, title, one Play button, two tiles, open tables."""

    def page(self):
        c = app.test_client()
        c.post("/api/profile/name", json={"name": "Phone"})
        return c, c.get("/").get_data(as_text=True)

    def test_live_badge_never_shows_one_player(self):
        from unittest import mock as m
        for n, shown in ((1, False), (4, True)):
            with m.patch("services.presence.online_count", return_value=n):
                _, html = self.page()
            tag = re.search(r'<p class="online-pill js-online-pill m-live"[^>]*>', html).group(0)
            self.assertEqual("hidden" not in tag, shown, n)

    def test_open_tables_section_starts_without_a_count(self):
        c, html = self.page()
        self.assertIn('id="m-tables"', html)
        self.assertIn('data-state="loading"', html)
        self.assertIn('<span class="m-tables-count" id="m-tables-count" hidden></span>', html)
        self.assertIn('id="m-tables-empty" hidden', html)
        self.assertIn("js/home-tables.js", html)
        self.assertEqual(c.get("/api/lobby/tables").get_json()["tables"].__class__, list)

    def test_phone_only(self):
        css = (ROOT / "ui" / "static" / "css" / "home-mobile.css").read_text(encoding="utf-8")
        self.assertIn("@media (min-width: 821px) { .online-pill.m-live, .m-tables { display: none; } }", css)

    def test_table_row_parts_keep_their_order_right_to_left(self):
        js = (ROOT / "ui" / "static" / "js" / "home-tables.js").read_text(encoding="utf-8")
        self.assertIn("return '\\u2068' + x + '\\u2069';", js)
