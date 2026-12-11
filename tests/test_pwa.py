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


class InstallMetricsTests(WebTestCase):
    def setUp(self):
        super().setUp()
        conn = get_connection()
        try:
            conn.execute("DELETE FROM pwa_daily"); conn.commit()
        finally:
            conn.close()

    def post(self, c, body):
        with c.session_transaction() as s:
            s["_csrf_token"] = "tok"
        return c.post("/api/pwa/event", json=dict(body, _csrf_token="tok"))

    def test_counts_and_admin_table(self):
        from services import pwa_metrics
        c = app.test_client()
        for ev, pf in (("prompt_shown", "android"), ("prompt_shown", "android"), ("prompt_dismissed", "android"),
                       ("installed", "android"), ("prompt_shown", "ios"), ("session_standalone", "ios"),
                       ("session_browser", "ios"), ("session_browser", "ios"), ("session_browser", "windowsphone")):
            self.assertEqual(self.post(c, {"event": ev, "platform": pf}).status_code, 200)
        t = pwa_metrics.table()
        rows = {r["platform"]: r for r in t["rows"]}
        self.assertEqual((rows["Android"]["shown"], rows["Android"]["dismissed"], rows["Android"]["installed"]), (2, 1, 1))
        self.assertEqual(rows["iPhone / iPad"]["pct"], 33.3)
        self.assertEqual(rows["Other"]["browser"], 1)                   # unknown platform: "other"
        self.assertEqual(t["total"]["shown"], 3)
        self.assertEqual(t["total"]["pct"], 25.0)

    def test_rejects(self):
        c = app.test_client()
        self.assertEqual(c.post("/api/pwa/event", json={"event": "prompt_shown"}).status_code, 403)   # no CSRF
        self.assertEqual(self.post(c, {"event": "drop table", "platform": "ios"}).status_code, 400)

    def test_rate_limited(self):
        from unittest import mock
        from services import rate_limit
        c = app.test_client()
        with mock.patch.object(rate_limit, "enabled", return_value=True):
            rate_limit.reset() if hasattr(rate_limit, "reset") else None
            codes = [self.post(c, {"event": "session_browser", "platform": "ios"}).status_code for _ in range(45)]
        self.assertIn(429, codes)
        self.assertEqual(codes.count(200), rate_limit.LIMITS["pwa_event"][0])
        if hasattr(rate_limit, "reset"):
            rate_limit.reset()


@unittest.skipUnless(_chrome(), "Chrome is not installed")
class InstallOfferJsTests(unittest.TestCase):
    """js/pwa.js: when "Install the app" may show."""

    @classmethod
    def setUpClass(cls):
        cls.H = _chrome()
        cls.c = cls.H.browser(w=390, h=844)
        cls.c.call("Page.navigate", url="data:text/html,<meta name=csrf-token content=x><body></body>")
        import time
        time.sleep(0.5)

    @classmethod
    def tearDownClass(cls):
        cls.c.proc.kill()

    def js(self, expr):
        return self.c.js(expr)

    def setUp(self):
        # A fresh page state: an iPhone (the guide), stubbed storage, our script.
        self.js("""(function(){
          window.__store = {}; window.__sess = {};
          var mk = function (o) { return { getItem: function (k) { return k in o ? o[k] : null; },
                                          setItem: function (k, v) { o[k] = String(v); } }; };
          Object.defineProperty(window, 'localStorage', { value: mk(__store), configurable: true });
          Object.defineProperty(window, 'sessionStorage', { value: mk(__sess), configurable: true });
          Object.defineProperty(navigator, 'userAgent', { value: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1', configurable: true });
          window.__tracked = [];
          window.fetch = function (u, o) { if (u === '/api/pwa/event') __tracked.push(JSON.parse(o.body).event); return Promise.resolve({ ok: true }); };
          window.t = function (k) { return k; };
          document.body.className = '';
          document.body.innerHTML = '<div class="pwa-install" data-where="home" data-win="0" data-inapp="" hidden></div>';
          return 1; })()""")
        self.js((ROOT / "ui" / "static" / "js" / "pwa.js").read_text(encoding="utf-8").replace(
            "'use strict';", "'use strict'; window.ChkPwa = {};", 1))

    def visible(self):
        return self.js("!document.querySelector('.pwa-install').hidden")

    def new_visit(self):
        self.js("for (var k in __sess) delete __sess[k]; 1")
        self.js((ROOT / "ui" / "static" / "js" / "pwa.js").read_text(encoding="utf-8").replace(
            "'use strict';", "'use strict'; window.ChkPwa = {};", 1))

    def test_never_on_the_first_visit_then_from_the_second(self):
        self.assertEqual(self.js("ChkPwa.state().visits"), 1)
        self.assertFalse(self.visible())
        self.js("ChkPwa.refreshInstall(); 1")
        self.assertFalse(self.visible())
        self.new_visit()
        self.assertEqual(self.js("ChkPwa.state().visits"), 2)
        self.assertTrue(self.visible())
        self.assertEqual(self.js("document.querySelector('.pwa-install').getAttribute('data-mode')"), "ios")
        self.assertEqual(self.js("__tracked.filter(function(e){return e==='prompt_shown'}).length"), 1)

    def test_later_hides_for_14_days(self):
        self.new_visit()
        self.assertTrue(self.visible())
        self.js("document.querySelector('.pwa-install-later').click(); 1")
        self.assertFalse(self.visible())
        self.assertIn("prompt_dismissed", self.js("__tracked"))
        slot = "document.querySelector('.pwa-install')"
        self.assertFalse(self.js("ChkPwa.eligible(%s, Date.now() + 13.9 * 864e5)" % slot))
        self.assertTrue(self.js("ChkPwa.eligible(%s, Date.now() + 14.1 * 864e5)" % slot))

    def test_hidden_forever_when_installed_or_standalone(self):
        self.new_visit()
        self.js("ChkPwa.setState({installed: 1}); ChkPwa.refreshInstall(); 1")
        self.assertFalse(self.visible())
        self.js("ChkPwa.setState({installed: 0}); ChkPwa.standalone = function () { return true; }; ChkPwa.refreshInstall(); 1")
        self.assertFalse(self.visible())

    def test_never_with_a_save_prompt_or_in_a_game(self):
        self.new_visit()
        self.js("document.body.insertAdjacentHTML('afterbegin', '<section class=\"acct-prompt\" style=\"height:40px\">Save</section>');"
                "ChkPwa.refreshInstall(); 1")
        self.assertFalse(self.visible())
        self.js("document.querySelector('.acct-prompt').remove(); document.body.className = 'session-game'; ChkPwa.refreshInstall(); 1")
        self.assertFalse(self.visible())

    def test_results_only_after_a_win(self):
        self.new_visit()
        self.js("var s = document.querySelector('.pwa-install'); s.setAttribute('data-where', 'results');"
                "document.body.className = 'session-game'; ChkPwa.refreshInstall(); 1")
        self.assertFalse(self.visible())
        self.js("document.querySelector('.pwa-install').setAttribute('data-win', '1'); ChkPwa.refreshInstall(); 1")
        self.assertTrue(self.visible())

    def test_in_app_browser_says_open_in_browser(self):
        self.new_visit()
        self.js("document.querySelector('.pwa-install').setAttribute('data-inapp', 'facebook'); ChkPwa.refreshInstall(); 1")
        self.assertTrue(self.visible())
        self.assertEqual(self.js("document.querySelector('.pwa-install').getAttribute('data-mode')"), "inapp")
        self.assertIn("pwa.install.inapp", self.js("document.querySelector('.pwa-install').textContent"))

    def test_android_needs_chrome_prompt(self):
        self.js("Object.defineProperty(navigator, 'userAgent', { value: 'Mozilla/5.0 (Linux; Android 14) Chrome/131 Mobile', configurable: true }); 1")
        self.new_visit()
        self.assertFalse(self.visible())                     # no beforeinstallprompt yet: nothing to offer
        self.js("""var ev = new Event('beforeinstallprompt'); window.__prompted = 0;
                   ev.prompt = function () { __prompted++; }; ev.userChoice = Promise.resolve({outcome: 'accepted'});
                   window.dispatchEvent(ev); 1""")
        self.assertTrue(self.visible())
        self.js("document.querySelector('.pwa-install-btn').click(); 1")
        self.assertEqual(self.js("__prompted"), 1)
        self.js("window.dispatchEvent(new Event('appinstalled')); 1")
        self.assertFalse(self.visible())
        self.assertIn("installed", self.js("__tracked"))


class TransferCodeTests(WebTestCase):
    """Safari → the iPhone home-screen app: services/transfer.py, /api/pwa/transfer*."""

    def client(self, name=None):
        """A browser with its own guest once a name is set."""
        c = app.test_client()
        c.get("/")
        with c.session_transaction() as s:
            s["_csrf_token"] = "tok"
        if name:
            r = c.post("/api/profile/name", json={"name": name, "_csrf_token": "tok"})
            self.assertIn(r.status_code, (200, 201), r.get_data(as_text=True))
        return c

    def gid(self, c):
        with c.session_transaction() as s:
            return s.get("guest_id")

    def post(self, c, url, body=None):
        return c.post(url, json=dict(body or {}, _csrf_token="tok"))

    def test_code_shape_hashed_and_stored(self):
        safari = self.client("Safari")
        r = self.post(safari, "/api/pwa/transfer")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertRegex(d["code"], r"^\d{6}$")
        self.assertEqual(d["expires_in"], 900)
        conn = get_connection()
        try:
            rows = conn.execute("SELECT code_hash, guest_id FROM transfer_codes WHERE guest_id = ?",
                                (self.gid(safari),)).fetchall()
        finally:
            conn.close()
        self.assertEqual(len(rows), 1)
        self.assertNotIn(d["code"], rows[0]["code_hash"])           # never in clear
        self.assertEqual(len(rows[0]["code_hash"]), 64)
        self.assertEqual(rows[0]["guest_id"], self.gid(safari))

    def test_new_app_gets_the_same_player_once(self):
        safari = self.client("Safari")
        code = self.post(safari, "/api/pwa/transfer").get_json()["code"]
        app_ = self.client()                                          # the home-screen app: new cookies
        r = self.post(app_, "/api/pwa/transfer/use", {"code": code[:3] + " " + code[3:]})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(r.get_json()["status"], "signed_in")
        self.assertEqual(self.gid(app_), self.gid(safari))            # same account, Safari keeps it too
        self.assertEqual(app_.get("/profile").status_code, 200)
        other = self.client()
        r = self.post(other, "/api/pwa/transfer/use", {"code": code})  # single use
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "transfer_wrong"))

    def test_expiry(self):
        from datetime import timedelta
        from services import transfer
        safari = self.client("Safari")
        code, expires = transfer.create(self.gid(safari))
        self.assertIsNone(transfer.redeem(code, now=expires + timedelta(seconds=1)))
        self.assertEqual(transfer.redeem(code, now=expires - timedelta(seconds=5)), self.gid(safari))

    def test_a_new_code_replaces_the_old(self):
        from services import transfer
        safari = self.client("Safari")
        old, _ = transfer.create(self.gid(safari))
        new, _ = transfer.create(self.gid(safari))
        if old != new:
            self.assertIsNone(transfer.redeem(old))
        self.assertEqual(transfer.redeem(new), self.gid(safari))

    def test_wrong_and_malformed(self):
        from services import transfer
        app_ = self.client()
        for bad in ("", "12345", "1234567", "abcdef", "١٢٣٤٥٦"):
            r = self.post(app_, "/api/pwa/transfer/use", {"code": bad})
            self.assertEqual(r.status_code, 400, bad)
        self.assertIsNone(transfer.normalize("١٢٣٤٥٦"))
        self.assertEqual(transfer.normalize("123-456"), "123456")
        self.assertEqual(app_.post("/api/pwa/transfer/use", json={"code": "123456"}).status_code, 403)   # CSRF

    def test_rate_limits(self):
        from unittest import mock
        from services import rate_limit
        safari = self.client("Safari")
        app_ = self.client()
        with mock.patch.object(rate_limit, "enabled", return_value=True):
            rate_limit.reset()
            made = [self.post(safari, "/api/pwa/transfer").status_code for _ in range(8)]
            tries = [self.post(app_, "/api/pwa/transfer/use", {"code": "000000"}).status_code for _ in range(8)]
            rate_limit.reset()
        self.assertEqual(made.count(200), rate_limit.LIMITS["transfer_new"][0])
        self.assertEqual(made[-1], 429)
        self.assertEqual(tries[:5], [400] * 5)
        self.assertEqual(tries[5:], [429] * 3)

    def test_progress_in_the_app_is_never_lost(self):
        """The app played a game before typing the code: the usual keep-or-merge choice."""
        from unittest import mock
        safari = self.client("Safari")
        code = self.post(safari, "/api/pwa/transfer").get_json()["code"]
        app_ = self.client("App")
        app_gid = self.gid(app_)
        with mock.patch("ui.accounts._has_progress", return_value=True):
            r = self.post(app_, "/api/pwa/transfer/use", {"code": code})
        self.assertEqual(r.get_json()["status"], "choose")
        self.assertEqual(self.gid(app_), app_gid)                       # nothing switched yet
        with mock.patch("ui.accounts.accounts.merge") as merge:
            r = self.post(app_, "/api/account/choose", {"choice": "merge"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        merge.assert_called_once_with(app_gid, self.gid(safari))
        self.assertEqual(self.gid(app_), self.gid(safari))

    def test_first_start_flag(self):
        import json as _json
        c = self.client("Safari")
        def info(path):
            html = c.get(path).get_data(as_text=True)
            return _json.loads(re.search(r"window\.CHK_PWA=(\{.*?\});", html).group(1))
        self.assertFalse(info("/")["fresh"])                          # not the app's start URL
        self.assertTrue(info("/?source=pwa")["fresh"])                 # a new guest, no game yet
        from unittest import mock
        with mock.patch("services.stats.finished_games", return_value=2):
            self.assertFalse(info("/?source=pwa")["fresh"])

    def test_deleting_the_account_removes_its_codes(self):
        from services import accounts, transfer
        safari = self.client("Safari")
        transfer.create(self.gid(safari))
        conn = get_connection()
        try:
            accounts.forget(conn, self.gid(safari)); conn.commit()
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM transfer_codes WHERE guest_id = ?",
                                          (self.gid(safari),)).fetchone()[0], 0)
        finally:
            conn.close()


class StandalonePolishTests(WebTestCase):
    """Part 6: nothing that needs the browser's own buttons or bars."""

    def test_safe_areas(self):
        css = (ROOT / "ui" / "static" / "css" / "pwa.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"html body\.session-game \.hud[^{]*\{[^}]*safe-area-inset-top")
        self.assertRegex(css, r"\.site-footer-inner \{[^}]*safe-area-inset-bottom")
        self.assertRegex(css, r"\.pwa-sheet \{[^}]*safe-area-inset-bottom")
        self.assertRegex(css, r"\.pwa-bar \{[^}]*safe-area-inset-bottom")
        for page in ("index.html", "lobby.html", "page_base.html", "play.html", "profile.html", "team.html",
                     "team_online.html"):
            html = (ROOT / "ui" / "templates" / page).read_text(encoding="utf-8")
            self.assertIn("viewport-fit=cover", html, page)

    def test_every_page_has_an_in_app_way_home(self):
        """No browser back button in the app: pages outside games show "home" in their bar."""
        c = app.test_client()
        c.post("/api/profile/name", json={"name": "Back"})
        for path in ("/profile", "/lobby", "/rules", "/privacy", "/friends"):
            html = c.get(path).get_data(as_text=True)
            self.assertRegex(html, r'class="phud-back[^"]*"', path)

    def test_share_uses_the_share_sheet(self):
        js = (ROOT / "ui" / "static" / "js" / "share.js").read_text(encoding="utf-8")
        self.assertIn("navigator.share", js)
