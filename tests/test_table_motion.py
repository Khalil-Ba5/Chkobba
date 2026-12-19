"""Table and motion, Part 4 (REPORT.md): the computer's human pause, the face cards after the
background, calm animations, the "Ce match" sheet."""
from __future__ import annotations

import os
import re
import sys
import time
import unittest

from PIL import Image

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "perf"))
JS = os.path.join(ROOT, "ui", "static", "js")
STATIC = os.path.join(ROOT, "ui", "static")


def src(*parts):
    return open(os.path.join(ROOT, *parts), encoding="utf-8").read()


class ComputerPauseTests(unittest.TestCase):
    def test_the_whole_reply_lasts_between_0_7_and_1_3_seconds_and_varies(self):
        from ui import sockets
        fixed = sockets._BOT_FIXED_S
        totals = [fixed + sockets.bot_reply_pause() for _ in range(400)]
        self.assertGreaterEqual(min(totals), 0.7 - 1e-9)
        self.assertLessEqual(max(totals), 1.3 + 1e-9)
        self.assertGreater(max(totals) - min(totals), 0.4, "a different wait each time")

    def test_the_turn_uses_it(self):
        s = src("ui", "sockets.py")
        self.assertIn("socketio.sleep(bot_reply_pause())", s)
        self.assertNotIn("socketio.sleep(0.55)", s)


class WaitsForMyFlightTests(unittest.TestCase):
    def test_the_computer_card_waits_while_one_of_mine_flies(self):
        page = src("ui", "templates", "index.html")
        body = page[page.index("function resumeBotPendingAfterZoneAnim"):]
        body = body[:body.index("var live = _playStateForBotAnim(fallbackSt);")]
        self.assertIn("ChkAnim.flightsActive()", body)
        self.assertIn("setTimeout(function(){ resumeBotPendingAfterZoneAnim(fallbackSt, opts); }, 90)", body)


class FaceCardTests(WebTestCase):
    def test_pictures_are_right_sized(self):
        d = os.path.join(STATIC, "img", "court")
        files = [f for f in os.listdir(d) if f.endswith(".webp")]
        self.assertEqual(len(files), 12)
        for f in files:
            w, h = Image.open(os.path.join(d, f)).size
            self.assertLessEqual(w, 320, f)
            self.assertLess(os.path.getsize(os.path.join(d, f)), 45000, f)

    def test_service_worker_precaches_every_face(self):
        from ui import assets, pwa
        with app.test_request_context("/sw.js"):
            pre = pwa.sw_context()["precache"]
        for f in assets.COURT_FILES:
            self.assertIn(assets.url(f), pre, f)

    def test_faces_are_not_lazy(self):
        js = src("ui", "static", "js", "chkobba-anim.js")
        m = re.search(r"<img class=\"c-art\"[^;]*", js)
        self.assertIn('decoding="sync"', m.group(0))
        self.assertIn('loading="eager"', m.group(0))
        self.assertNotIn("lazy", m.group(0))

    def test_decoded_again_when_the_page_comes_back(self):
        js = src("ui", "static", "js", "chkobba-anim.js")
        self.assertIn("if (!document.hidden) redecodeFaces();", js)
        self.assertIn("window.addEventListener('pageshow', function () { redecodeFaces(); });", js)


class CalmTests(WebTestCase):
    def test_every_page_loads_the_calm_files(self):
        page = Player().http.get("/").get_data(as_text=True)
        self.assertIn("css/calm.css", page)
        self.assertIn("js/calm.js", page)

    def test_hidden_pages_pause_and_flights_pause_the_table_loops(self):
        css = src("ui", "static", "css", "calm.css")
        self.assertIn("html.chk-away *", css)
        self.assertIn("animation-play-state: paused !important", css)
        self.assertIn("html.chk-flying .badge.thinking", css)
        anim = src("ui", "static", "js", "chkobba-anim.js")
        self.assertIn("classList.add('chk-flying')", anim)
        self.assertIn("classList.remove('chk-flying')", anim)

    def test_the_reconnect_ring_does_not_animate_a_shadow(self):
        css = src("ui", "static", "style.css")
        block = css[css.index("@keyframes connRing"):]
        block = block[:block.index("}")]
        self.assertNotIn("box-shadow", block)


@unittest.skipUnless(os.path.exists(__import__("harness").CHROME), "Chrome is not installed")
class FacesAfterBackgroundBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import harness as H
        cls.H = H
        cls.c = H.browser(w=390, h=844)
        png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
        cls.c.js("window.CHK_ASSET_URLS=(function(){var o={};'KQJ'.split('').forEach(function(r){'SHDC'.split('').forEach(function(s){"
                 "o['img/court/'+r+s+'.webp']='%s#'+r+s;});});return o;})(); 1" % png)
        cls.c.js("document.body.innerHTML='<div class=\"felt\"></div>'; window.ChkAudio={ready:function(){return new Promise(function(){});}}; 1")
        for _n in ("table-constants.js", "chkobba-anim.js"):
            cls.c.js(open(os.path.join(JS, _n), encoding="utf-8").read() + "\n;1")

    @classmethod
    def tearDownClass(cls):
        cls.H.cleanup()

    def test_every_face_is_decoded_again_on_return(self):
        self.c.js("window.__dec=0; var o=HTMLImageElement.prototype.decode;"
                  "HTMLImageElement.prototype.decode=function(){window.__dec++;return o.call(this);}; 1")
        self.c.js("Object.defineProperty(document,'hidden',{configurable:true,get:function(){return false;}});"
                  "document.dispatchEvent(new Event('visibilitychange')); 1")
        time.sleep(0.3)
        self.assertGreaterEqual(self.c.js("window.__dec"), 12)
        self.c.js("window.__dec=0; window.dispatchEvent(new Event('pageshow')); 1")
        time.sleep(0.3)
        self.assertGreaterEqual(self.c.js("window.__dec"), 12)

    def test_a_face_that_failed_to_load_is_fetched_again(self):
        self.c.js("document.body.insertAdjacentHTML('beforeend','<img class=\"c-art\" id=\"bad\" src=\"data:image/webp;base64,AAAA\">'); 1")
        time.sleep(0.3)
        self.c.js("window.__srcs=0; var d=Object.getOwnPropertyDescriptor(HTMLImageElement.prototype,'src');"
                  "Object.defineProperty(HTMLImageElement.prototype,'src',{configurable:true,get:d.get,"
                  "set:function(v){window.__srcs++;d.set.call(this,v);}}); ChkAnim.redecodeFaces(); 1")
        self.assertGreaterEqual(self.c.js("window.__srcs"), 1)

    def test_flights_mark_the_page_and_clear_it(self):
        self.assertFalse(self.c.js("document.documentElement.classList.contains('chk-flying')"))
