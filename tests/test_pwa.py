"""The installable app (PWA): manifest, icons, head tags."""
from __future__ import annotations

import re
from pathlib import Path

from PIL import Image

from tests.test_web import WebTestCase, app  # noqa: F401  (sets up the test DB)
from models.db import get_connection

ROOT = Path(__file__).resolve().parent.parent
PWA = ROOT / "ui" / "static" / "pwa"


def guest_count() -> int:
    conn = get_connection()
    try:
        return conn.execute("SELECT COUNT(*) FROM guests").fetchone()[0]
    finally:
        conn.close()


class ManifestTests(WebTestCase):
    def manifest(self, lang="fr"):
        r = app.test_client().get(f"/manifest.webmanifest?lang={lang}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, "application/manifest+json")
        return r.get_json()

    def test_fields(self):
        from services import brand
        m = self.manifest("fr")
        self.assertEqual((m["name"], m["short_name"]), (brand.APP_NAME, brand.SHORT_NAME))
        self.assertLessEqual(len(m["short_name"]), 12)
        self.assertEqual(m["start_url"], "/?source=pwa")
        self.assertEqual(m["scope"], "/")
        self.assertEqual(m["display"], "standalone")
        self.assertEqual(m["orientation"], "portrait")
        self.assertEqual(m["theme_color"], "#0f2a1e")
        self.assertEqual(m["background_color"], "#0f2a1e")
        self.assertEqual((m["lang"], m["dir"]), ("fr", "ltr"))
        self.assertIn("tunisien", m["description"])

    def test_language_and_direction(self):
        m = self.manifest("ar-TN")
        self.assertEqual((m["lang"], m["dir"]), ("ar-TN", "rtl"))
        self.assertIn("التونسية", m["description"])
        self.assertEqual(self.manifest("en")["dir"], "ltr")

    def test_name_comes_from_one_config_value(self):
        from unittest import mock
        from services import brand
        with mock.patch.object(brand, "APP_NAME", "Kartaa"), mock.patch.object(brand, "SHORT_NAME", "Kartaa"):
            m = self.manifest("en")
        self.assertEqual((m["name"], m["short_name"]), ("Kartaa", "Kartaa"))

    def test_icons(self):
        icons = self.manifest()["icons"]
        by = {(i["sizes"], i["purpose"]): i["src"] for i in icons}
        self.assertIn(("192x192", "any"), by)
        self.assertIn(("512x512", "any"), by)
        self.assertIn(("512x512", "maskable"), by)
        c = app.test_client()
        for (sizes, _), src in by.items():
            self.assertRegex(src, r"^/static/pwa/.+\.png\?v=[0-9a-f]{12}$")   # hashed: cached for good
            r = c.get(src)
            self.assertEqual(r.status_code, 200)
            n = int(sizes.split("x")[0])
            path = PWA / src.split("/static/pwa/")[1].split("?")[0]
            self.assertEqual(Image.open(path).size, (n, n))

    def test_maskable_icon_keeps_the_logo_in_the_safe_zone(self):
        img = Image.open(PWA / "icon-maskable-512.png").convert("RGB")
        # Outside the 80 % safe circle only the deep green background.
        for x, y in ((8, 8), (504, 8), (8, 504), (504, 504), (256, 20), (20, 256), (256, 492), (492, 256)):
            r, g, b = img.getpixel((x, y))
            self.assertLess(abs(r - 15) + abs(g - 42) + abs(b - 30), 12, (x, y))

    def test_no_guest_and_not_cached_long(self):
        before = guest_count()
        r = app.test_client().get("/manifest.webmanifest")
        self.assertNotIn("Set-Cookie", r.headers)
        self.assertEqual(guest_count(), before)
        self.assertIn("no-cache", r.headers["Cache-Control"])


class HeadTagTests(WebTestCase):
    def test_home_head(self):
        html = app.test_client().get("/", headers={"Accept-Language": "fr"}).get_data(as_text=True)
        self.assertIn('rel="manifest" href="/manifest.webmanifest?lang=fr"', html)
        self.assertIn('name="theme-color" content="#0f2a1e"', html)
        self.assertIn('name="apple-mobile-web-app-capable" content="yes"', html)
        self.assertIn('name="apple-mobile-web-app-status-bar-style" content="black-translucent"', html)
        self.assertRegex(html, r'name="apple-mobile-web-app-title" content="[^"]+"')
        self.assertRegex(html, r'rel="apple-touch-icon"[^>]+apple-touch-icon-180\.png\?v=')
        startup = re.findall(r'rel="apple-touch-startup-image"[^>]*>', html)
        self.assertGreaterEqual(len(startup), 8)
        for tag in startup:
            self.assertIn("orientation: portrait", tag)
            href = re.search(r'href="([^"]+)"', tag).group(1)
            w, h = map(int, re.search(r"/splash/(\d+)x(\d+)\.png", href).groups())
            self.assertEqual(Image.open(PWA / "splash" / f"{w}x{h}.png").size, (w, h))

    def test_brand_written_per_script(self):
        c = app.test_client()
        c.set_cookie("chk_lang", "ar-TN")
        self.assertIn("شكبّة", c.get("/").get_data(as_text=True))
