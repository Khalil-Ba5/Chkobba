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


class ServiceWorkerTests(WebTestCase):
    def sw(self):
        r = app.test_client().get("/sw.js")
        self.assertEqual(r.status_code, 200)
        return r

    def test_served_at_the_root_never_cached_no_guest(self):
        before = guest_count()
        r = self.sw()
        self.assertEqual(r.mimetype, "application/javascript")
        self.assertIn("no-cache", r.headers["Cache-Control"])
        self.assertNotIn("Set-Cookie", r.headers)
        self.assertEqual(guest_count(), before)

    def test_version_follows_the_app_version(self):
        from unittest import mock
        from services import version
        v1 = re.search(r'var VERSION = "([0-9a-f]+)"', self.sw().get_data(as_text=True)).group(1)
        with mock.patch.object(version, "info", return_value={"hash": "deadbee", "date": ""}):
            body = self.sw().get_data(as_text=True)
        v2 = re.search(r'var VERSION = "([0-9a-f]+)"', body).group(1)
        self.assertNotEqual(v1, v2)
        self.assertIn("'chk-static-' + VERSION", body)                      # one cache per version
        self.assertIn("n !== STATIC_CACHE && n !== PAGES_CACHE", body)      # the others go on activate

    def test_does_not_skip_waiting_by_itself(self):
        body = self.sw().get_data(as_text=True)
        self.assertEqual(body.count("self.skipWaiting()"), 1)
        self.assertIn("event.data.type === 'SKIP_WAITING') self.skipWaiting()", body)

    def test_precache_and_offline_page(self):
        body = self.sw().get_data(as_text=True)
        offline = re.search(r'var OFFLINE_URL = "([^"]+)"', body).group(1)
        self.assertRegex(offline, r"^/offline\?v=[0-9a-f]{12}$")
        before = guest_count()
        r = app.test_client().get(offline)
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("Set-Cookie", r.headers)
        self.assertEqual(guest_count(), before)
        html = r.get_data(as_text=True)
        import json
        texts = json.loads(re.search(r"var TEXTS = (\{.*?\});", html).group(1))
        self.assertEqual(set(texts), {"en", "fr", "ar-TN"})
        self.assertEqual((texts["fr"]["title"], texts["fr"]["retrying"]), ("Pas de connexion", "Nouvelle tentative…"))
        self.assertEqual(texts["en"]["title"], "No connection")
        self.assertEqual(texts["ar-TN"]["title"], "ما فمّاش كونيكسيون")
        self.assertIn("/health", html)                    # retries by itself
        self.assertRegex(html, r'<img src="/static/pwa/icon-192\.png\?v=')

    def test_every_page_registers_it(self):
        html = app.test_client().get("/").get_data(as_text=True)
        self.assertRegex(html, r'src="/static/js/pwa\.js\?v=[0-9a-f]{12}"')


def _chrome():
    import os
    import sys
    sys.path.insert(0, str(ROOT / "tools" / "perf"))
    import harness as H
    return H if os.path.exists(H.CHROME) else None


import unittest  # noqa: E402


@unittest.skipUnless(_chrome(), "Chrome is not installed")
class ServiceWorkerRouteJsTests(WebTestCase):
    """route() from the served sw.js, run in headless Chrome."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.H = _chrome()
        cls.c = cls.H.browser(w=400, h=300)
        src = app.test_client().get("/sw.js").get_data(as_text=True)
        cls.c.js(src)

    @classmethod
    def tearDownClass(cls):
        cls.c.proc.kill()
        super().tearDownClass()

    def route(self, url, method="GET", mode="cors", rng=False):
        import json
        return self.c.js("self.ChkSW.route(%s, %s, %s, %s, 'https://chk.test')" % (
            json.dumps(url), json.dumps(method), json.dumps(mode), json.dumps(rng)))

    def test_never_touched(self):
        for url in ("/socket.io/?EIO=4&transport=polling&t=abc", "/socket.io/?EIO=4&transport=websocket",
                    "/api/prefs", "/api/online", "/api/account/recovery", "/admin", "/admin/players",
                    "/admin/login/code", "/auth/google/start", "/auth/google/callback?code=1",
                    "/avatar/p/abc.webp", "/health", "/sw.js", "/manifest.webmanifest?lang=fr",
                    "/dev/shot", "https://cdn.other.test/x.js?v=1", "/static/js/pwa.js",
                    "/i18n/fr.js", "/static/img/x.png?w=1"):
            self.assertEqual(self.route(url), "bypass", url)
        for url in ("/socket.io/", "/admin/", "/auth/google/callback?state=x"):
            self.assertEqual(self.route(url, mode="navigate"), "bypass", url)       # not even a page
        self.assertEqual(self.route("/api/play", "POST"), "bypass")
        self.assertEqual(self.route("/", "POST", "navigate"), "bypass")

    def test_versioned_static_files_are_cache_first(self):
        for url in ("/static/js/pwa.js?v=0123456789ab", "/static/css/tokens.css?v=0123456789ab",
                    "/static/fonts/cairo-latin-caa2f5.woff2?v=0123456789ab",
                    "/static/img/court/KS.webp?v=0123456789ab", "/static/sounds/deal.ogg?v=0123456789ab",
                    "/i18n/ar-TN.js?v=0123456789ab"):
            self.assertEqual(self.route(url), "static", url)
        self.assertEqual(self.route("/static/sounds/background/x.ogg?v=0123456789ab", rng=True), "bypass")
        self.assertEqual(self.route("/static/fonts/cairo-latin-caa2f5.woff2"), "static")
        self.assertEqual(self.route("/static/fonts/LICENSES.md"), "bypass")

    def test_hashed_fonts_are_served_as_immutable(self):
        c = app.test_client()
        self.assertIn("immutable", c.get("/static/fonts/cairo-latin-caa2f5.woff2").headers["Cache-Control"])
        self.assertEqual(c.get("/static/js/pwa.js").headers["Cache-Control"], "no-cache")

    def test_pages_are_network_first(self):
        for url in ("/", "/?source=pwa", "/profile", "/play/abc123", "/privacy", "/rules", "/lobby"):
            self.assertEqual(self.route(url, mode="navigate"), "page", url)
        self.assertEqual(self.route("/profile"), "bypass")       # a fetch() of a page: not ours either

    def test_only_our_caches_are_cleaned(self):
        self.assertTrue(self.c.js("self.ChkSW.isOurs('chk-static-abc')"))
        self.assertFalse(self.c.js("self.ChkSW.isOurs('someone-else')"))


@unittest.skipUnless(_chrome(), "Chrome is not installed")
class UpdateBarJsTests(unittest.TestCase):
    """js/pwa.js: the update bar shows only between games."""

    @classmethod
    def setUpClass(cls):
        cls.H = _chrome()
        cls.c = cls.H.browser(w=390, h=844)
        cls.c.js("window.t = function (k) { return k; };")
        cls.c.js((ROOT / "ui" / "static" / "js" / "pwa.js").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.c.proc.kill()

    def setUp(self):
        self.c.js("document.body.className=''; document.body.innerHTML='';"
                  "window.__posted=[]; ChkPwa.updateReady({postMessage: function (m) { __posted.push(m.type); }}); 1")

    def bar(self):
        return self.c.js("(function(b){return !!b && document.body.contains(b) && !b.hidden})"
                         "(document.getElementById('pwa-update'))")

    def test_home_profile_lobby(self):
        self.assertTrue(self.c.js("ChkPwa.betweenGames()"))
        self.c.js("document.body.innerHTML=''; ChkPwa.updateReady(ChkPwa.__w = {postMessage: function(){}}); 1")
        self.assertTrue(self.bar())

    def test_never_during_a_game(self):
        self.c.js("document.body.className='session-game table-3d';"
                  "document.body.insertAdjacentHTML('beforeend','<div id=\"match-over-modal\" style=\"display:none\"></div>"
                  "<div id=\"team-match-over\" style=\"display:none\"></div>'); 1")
        self.assertFalse(self.c.js("ChkPwa.betweenGames()"))
        self.c.js("ChkPwa.updateReady({postMessage: function (m) { __posted.push(m.type); }}); 1")
        self.assertFalse(self.bar())
        self.c.js("ChkPwa.applyUpdate(); 1")
        self.assertEqual(self.c.js("__posted"), [])                 # no update from inside a game

    def test_results_screen(self):
        for overlay in ("match-over-modal", "team-match-over"):
            self.c.js("document.body.className='session-game';"
                      "document.body.innerHTML='<div id=\"%s\" style=\"display:flex;height:50px\"></div>'; 1" % overlay)
            self.assertTrue(self.c.js("ChkPwa.betweenGames()"), overlay)

    def test_waiting_for_an_opponent_is_in_a_game(self):
        self.c.js("document.body.className='session-game';"
                  "document.body.innerHTML='<div id=\"waiting-screen\" style=\"height:50px\"></div>'; 1")
        self.assertFalse(self.c.js("ChkPwa.betweenGames()"))
