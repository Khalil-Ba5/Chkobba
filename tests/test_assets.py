"""Versioned static files and cache headers (ui/assets.py, ui/app.py)."""
import re
import unittest

import ui.app as web
from ui import assets, i18n

YEAR = "public, max-age=31536000, immutable"


class CacheHeaderTests(unittest.TestCase):
    def setUp(self):
        web.app.config["TESTING"] = True
        self.c = web.app.test_client()

    def test_versioned_static_files_are_kept_a_year(self):
        for path in ("js/chkobba-anim.js", "style.css", "img/court/KS.webp", "assets/sounds/deal.mp3",
                     "img/wood-table.webp", "avatar/sidi-daoued.webp"):
            url = assets.url(path)
            self.assertRegex(url, r"\?v=[0-9a-f]{12}$", path)
            r = self.c.get(url)
            self.assertEqual(r.status_code, 200, path)
            self.assertEqual(r.headers["Cache-Control"], YEAR, path)
            r.close()

    def test_unversioned_or_stale_static_is_revalidated(self):
        for url in ("/static/js/chkobba-anim.js", "/static/js/chkobba-anim.js?v=000000000000"):
            r = self.c.get(url)
            self.assertEqual(r.headers["Cache-Control"], "no-cache", url)
            r.close()

    def test_pages_and_api_are_not_cached(self):
        for url in ("/", "/api/online"):
            r = self.c.get(url)
            self.assertEqual(r.headers["Cache-Control"], "no-cache", url)

    def test_translation_bundle_is_versioned_by_content(self):
        v = i18n.version()
        self.assertRegex(v, r"^[0-9a-f]{12}$")
        self.assertEqual(self.c.get(f"/i18n/en.js?v={v}").headers["Cache-Control"], YEAR)
        self.assertEqual(self.c.get("/i18n/en.js?v=old").headers["Cache-Control"], "no-cache")


class VersionTests(unittest.TestCase):
    def test_css_points_at_versioned_files(self):
        css = assets.css_text("style.css")
        refs = re.findall(r"url\('(/static/[^']+)'\)", css)
        self.assertTrue(refs)
        for ref in refs:
            self.assertRegex(ref, r"\?v=[0-9a-f]{12}$")
        self.assertIn("/static/img/wood-table.webp?v=", css)
        self.assertIn("/static/img/wood-table-960.webp?v=", css)   # phones

    def test_a_changed_file_gets_a_new_url(self):
        tmp = assets.STATIC_DIR / "_version_test.txt"
        try:
            tmp.write_text("one", encoding="utf-8")
            first = assets.url("_version_test.txt")
            tmp.write_text("two!", encoding="utf-8")      # different size, so a new stamp at once
            self.assertNotEqual(assets.url("_version_test.txt"), first)
        finally:
            tmp.unlink(missing_ok=True)

    def test_a_changed_image_changes_the_stylesheet_url(self):
        before = assets.url("css/tokens.css")
        img = assets.STATIC_DIR / "img" / "pattern-zellige.svg"
        data = img.read_bytes()
        try:
            img.write_bytes(data + b"\n<!-- test -->")
            self.assertNotEqual(assets.url("css/tokens.css"), before)
        finally:
            img.write_bytes(data)
        self.assertEqual(assets.url("css/tokens.css"), before)

    def test_pages_hand_scripts_the_picture_card_urls(self):
        web.app.config["TESTING"] = True
        html = web.app.test_client().get("/").get_data(as_text=True)
        m = re.search(r"window\.CHK_ASSET_URLS=(\{.*?\});", html)
        self.assertIsNotNone(m)
        self.assertIn("img/court/KS.webp?v=", m.group(1))
        # Decoded by ChkAnim.prepare() before the first deal. Not the table
        # texture: it comes from the stylesheet, one per screen size.
        self.assertIn("oc-card-back.svg?v=", m.group(1))
        self.assertNotIn("wood-table", m.group(1))


if __name__ == "__main__":
    unittest.main()
