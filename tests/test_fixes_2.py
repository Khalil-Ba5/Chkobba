"""Small fixes, round 2 (REPORT.md "Fixes 2"): https invite links, the friends
waiting room, the matchmaking online count, the history without empty
abandoned games, the top bar order, the credits, and Music / Effects."""
from __future__ import annotations

import os
import re
import sys
import time
import unittest
from unittest import mock

from services import public_url, stats
from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "perf"))
JS = os.path.join(ROOT, "ui", "static", "js")


def src(*parts):
    return open(os.path.join(ROOT, *parts), encoding="utf-8").read()


class InviteLinkTests(WebTestCase):
    def test_public_base_is_always_https(self):
        for env, want in (({"PUBLIC_BASE_URL": "https://chkobba.example/"}, "https://chkobba.example"),
                          ({"PUBLIC_BASE_URL": "http://chkobba.example"}, "https://chkobba.example"),
                          ({"PUBLIC_BASE_URL": "", "RENDER_EXTERNAL_URL": "http://app.onrender.com"}, "https://app.onrender.com"),
                          ({"PUBLIC_BASE_URL": "chkobba.example"}, "https://chkobba.example")):
            with mock.patch.dict(os.environ, {"PUBLIC_BASE_URL": "", "RENDER_EXTERNAL_URL": "", **env}):
                self.assertEqual(public_url.public_base("http://10.0.0.5:10000/"), want, env)

    def test_never_the_request_scheme(self):
        with mock.patch.dict(os.environ, {"PUBLIC_BASE_URL": "", "RENDER_EXTERNAL_URL": ""}):
            # Behind the host's proxy the app sees http: still https for the people who get the link.
            self.assertEqual(public_url.public_base("http://chkobba.example/"), "https://chkobba.example")
            # A local run keeps its own address.
            self.assertEqual(public_url.public_base("http://127.0.0.1:5000/"), "http://127.0.0.1:5000")

    def test_invite_endpoints_and_pages(self):
        env = {"PUBLIC_BASE_URL": "https://chkobba.example", "RENDER_EXTERNAL_URL": ""}
        with mock.patch.dict(os.environ, env):
            p = Player()
            r = p.http.post("/api/rooms/invite", json={"_csrf_token": p.csrf})
            body = r.get_json()
            self.assertEqual(body["invite_url"], f"https://chkobba.example/play/{body['room_id']}")
            page = p.http.get(f"/play/{body['room_id']}").get_data(as_text=True)
            self.assertIn(f'data-url="https://chkobba.example/play/{body["room_id"]}"', page)
            self.assertNotIn("http://localhost/play", page)           # the request's own address
            self.assertNotIn("http://chkobba.example", page)

    def test_every_invite_uses_the_helper(self):
        for path in ("ui/app.py", "ui/team_online.py"):
            self.assertNotIn("request.host_url.rstrip", src(path), path)


class FriendsWaitingRoomTests(WebTestCase):
    def test_no_raw_link_but_whatsapp_and_copy(self):
        p = Player()
        room = p.post("/api/rooms/invite").get_json()["room_id"]
        page = p.http.get(f"/play/{room}").get_data(as_text=True)
        self.assertNotIn('id="invite-url-text"', page)
        self.assertNotRegex(page, r'<p class="wait-link"')
        self.assertIn('id="whatsapp-invite-btn"', page)
        self.assertIn('id="copy-invite-btn"', page)
        self.assertIn("Link copied", page)                          # the confirmation the copy button shows


class MatchmakingOnlineCountTests(WebTestCase):
    def test_pill_hidden_below_the_minimum_and_refreshed(self):
        js = src("ui", "static", "js", "wait-screen.js")
        self.assertIn("/api/online", js)
        self.assertIn("pill.hidden = d.show === false;", js)       # the server's rule, never the page's own
        tpl = src("ui", "templates", "play.html")
        self.assertRegex(tpl, r'id="online-pill"\{\{ \' hidden\' if not show_online\(n_online\) \}\}')

    def test_api_follows_the_minimum(self):
        from services import settings
        p = Player()
        with mock.patch.object(settings, "min_online_to_show", return_value=10 ** 6):
            self.assertFalse(p.http.get("/api/online").get_json()["show"])
        with mock.patch.object(settings, "min_online_to_show", return_value=0):
            self.assertTrue(p.http.get("/api/online").get_json()["show"])


class HistoryTests(WebTestCase):
    def test_abandoned_computer_games_before_the_first_score_are_not_listed(self):
        p = Player()
        stats.record_game(p.guest_id, match_key="h-ok", mode="solo", category="bot", opponents=["Sidi"],
                          my_score=11, opp_score=4, result="W")
        stats.record_game(p.guest_id, match_key="h-empty", mode="solo", category="bot", opponents=["Sidi"],
                          my_score=0, opp_score=0, result="L", abandoned=True)
        stats.record_game(p.guest_id, match_key="h-left", mode="solo", category="bot", opponents=["Sidi"],
                          my_score=2, opp_score=5, result="L", abandoned=True)
        keys = [h["my_score"] for h in stats.history(p.guest_id)]
        self.assertEqual(keys, [2, 11])                              # the empty one is gone, a played one stays
        self.assertEqual(len(stats.summary(p.guest_id)["recent"]), 2)
        self.assertNotIn('class="res res-A"', p.http.get("/history").get_data(as_text=True))   # no "Abandoned" row
        # Nothing is deleted: the row is still there (admin, accounts).
        from models.db import get_connection
        conn = get_connection()
        try:
            n = conn.execute("SELECT COUNT(*) FROM player_matches WHERE guest_id = ?", (p.guest_id,)).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(n, 3)

    def test_online_forfeits_stay(self):
        p = Player()
        stats.record_game(p.guest_id, match_key="h-on", mode="1v1", category="online", opponents=["Yasmine"],
                          my_score=0, opp_score=0, result="L", abandoned=True)
        self.assertEqual(len(stats.history(p.guest_id)), 1)


class TopBarOrderTests(WebTestCase):
    def test_sound_then_friends_on_every_page(self):
        p = Player()
        for path in ("/", "/lobby", "/leaderboard", "/goals", "/profile", "/settings", "/history", "/friends"):
            html = p.http.get(path).get_data(as_text=True)
            head = html[html.index('<header class="hud'):html.index("</header>")]
            if "phud-friends" not in head:
                continue
            sound = max(head.find("data-audio-toggle"), head.find('id="sound-btn"'))
            self.assertGreater(sound, -1, path)
            self.assertLess(sound, head.index("phud-friends"), path)
            self.assertLess(head.index("phud-friends"), head.index("hud-user-wrap"), path)


class CreditsTests(WebTestCase):
    def test_saliha_is_gone(self):
        self.assertFalse(os.path.exists(os.path.join(ROOT, "ui", "static", "sounds", "background", "saliha-bakhnoug-1min.ogg")))
        for path in ("ui/templates/settings.html", "ui/static/js/music.js", "ui/static/js/audio.js",
                     "ui/templates/partials/sound_urls.html", "ui/assets.py", "REPORT.md.skip"):
            if os.path.exists(os.path.join(ROOT, path)):
                self.assertNotIn("saliha", src(path).lower(), path)
        for locale in ("en", "fr", "ar-TN"):
            self.assertNotIn("saliha", src("locales", locale + ".json").lower())
        page = Player().http.get("/settings").get_data(as_text=True)
        self.assertNotIn("Saliha", page)
        for name in ("oud-c-arabian-400521", "playzz-thud-491559"):
            self.assertIn(name, page)
            self.assertTrue(os.path.exists(os.path.join(ROOT, "ui", "static", "sounds", "background", name + ".mp3")))


class SoundPrefMigrationTests(WebTestCase):
    def test_old_single_setting_becomes_both(self):
        for old, want in (("off", False), ("on", True)):
            p = Player()
            p.post("/api/prefs", prefs={"sound": old, "volume": "40"})
            sp = stats.sound_pref(p.guest_id)
            self.assertEqual((sp["music"], sp["effects"], sp["music_volume"], sp["effects_volume"]), (want, want, 0.4, 0.4), old)

    def test_nothing_saved(self):
        sp = stats.sound_pref(Player().guest_id)
        self.assertEqual((sp["music"], sp["effects"], sp["music_volume"], sp["effects_volume"]), (None, None, None, None))

    def test_saved_separately_and_given_to_every_page(self):
        p = Player()
        p.post("/api/prefs", prefs={"sound": "off"})                       # the old value
        r = p.post("/api/prefs", prefs={"music": "off", "effects": "on", "music_volume": "20", "effects_volume": "90"})
        self.assertEqual(r.status_code, 200)
        want = {"music": False, "effects": True, "music_volume": 0.2, "effects_volume": 0.9, "vibrate": True, "ticks": True}
        self.assertEqual(stats.sound_pref(p.guest_id), want)               # the new ones win over the old
        for path in ("/", "/lobby", "/settings"):
            page = p.http.get(path).get_data(as_text=True)
            import json
            self.assertEqual(json.loads(re.search(r"window\.CHK_SOUND_PREF=(\{.*?\});", page).group(1)), want, path)

    def test_one_new_value_keeps_the_other_from_the_old(self):
        p = Player()
        p.post("/api/prefs", prefs={"sound": "off"})
        p.post("/api/prefs", prefs={"effects": "on"})
        sp = stats.sound_pref(p.guest_id)
        self.assertEqual((sp["music"], sp["effects"]), (False, True))

    def test_bad_values_are_refused(self):
        p = Player()
        for prefs in ({"music_volume": "101"}, {"effects": "maybe"}, {"effects_volume": "-1"}, {"music": "x"}):
            self.assertEqual(p.post("/api/prefs", prefs=prefs).status_code, 400, prefs)

    def test_follows_a_saved_account(self):
        self.assertIn("FROM player_prefs WHERE guest_id = ?", src("services", "accounts.py"))   # all keys move as they are

    def test_settings_page_has_two_switches_and_two_sliders(self):
        page = Player().http.get("/settings").get_data(as_text=True)
        for s in ('id="set-music"', 'id="set-music-volume"', 'id="set-effects"', 'id="set-effects-volume"'):
            self.assertIn(s, page)
        self.assertNotIn('id="set-sound"', page)
        self.assertNotIn('id="sound-slider"', Player().http.get("/").get_data(as_text=True))   # the top bar: one quick mute


@unittest.skipUnless(os.path.exists(__import__("harness").CHROME), "Chrome is not installed")
class MusicAndEffectsTests(unittest.TestCase):
    """js/audio.js in headless Chrome: muting music keeps the effects playing, and the reverse."""

    @classmethod
    def setUpClass(cls):
        import harness as H
        cls.H = H
        cls.c = H.browser(w=390, h=844)

    @classmethod
    def tearDownClass(cls):
        cls.H.cleanup()

    def boot(self, server=None):
        # A stand-in for Audio that only counts the plays (a real one would need a real file).
        self.c.js("window.__plays=0; window.Audio=function(){return {paused:true,ended:false,readyState:4,currentTime:0,"
                  "volume:1,preload:'',src:'',getAttribute:function(){return null;},setAttribute:function(){},"
                  "addEventListener:function(){},removeEventListener:function(){},pause:function(){},"
                  "play:function(){window.__plays++;return Promise.resolve();},"
                  "cloneNode:function(){return window.Audio();}};}; 1")
        self.c.js("window.CHK_SOUND_URLS={tap:'data:audio/mpeg;base64,AAAA',card_play:'data:audio/mpeg;base64,AAAA'};"
                  "window.CHK_SOUND_PREF=%s; try{sessionStorage.clear();localStorage.clear();}catch(e){}; 1" % (server or "{}"))
        self.c.js(open(os.path.join(JS, "audio.js"), encoding="utf-8").read() + "\n;1")

    def state(self):
        time.sleep(0.15)                       # past a sound's own minimum gap
        return self.c.js("(function(){var A=window.ChkAudio;return {music:A.musicOn(),effects:A.effectsOn(),"
                         "muted:A.isMuted(),s:A.settings(),plays:(function(){var n=window.__plays;A.play('card_play');return window.__plays>n;})()};})()")

    def test_never_chosen_is_silent_and_the_chip_turns_on_both(self):
        self.boot()
        st = self.state()
        self.assertEqual((st["music"], st["effects"], st["plays"]), (False, False, False))
        self.c.js("window.ChkAudio.enableAll()")
        st = self.state()
        self.assertEqual((st["music"], st["effects"], st["plays"]), (True, True, True))
        self.assertTrue(st["s"]["music"] and st["s"]["effects"])

    def test_muting_music_keeps_effects_and_the_reverse(self):
        self.boot("{music:true,effects:true,music_volume:0.5,effects_volume:0.5}")
        self.assertEqual(self.state()["plays"], True)
        self.c.js("window.ChkAudio.setMusic(false)")
        st = self.state()
        self.assertEqual((st["music"], st["effects"], st["plays"]), (False, True, True))
        self.c.js("window.ChkAudio.setMusic(true); window.ChkAudio.setEffects(false)")
        time.sleep(0.05)
        st = self.state()
        self.assertEqual((st["music"], st["effects"], st["plays"]), (True, False, False))

    def test_each_has_its_own_volume(self):
        self.boot("{music:true,effects:true,music_volume:0,effects_volume:0.7}")
        st = self.state()
        self.assertEqual((st["music"], st["effects"]), (False, True))          # volume 0 is silence for music only
        self.assertAlmostEqual(st["s"]["effectsVolume"], 0.7)
        self.assertEqual(st["s"]["musicVolume"], 0)

    def test_the_top_bar_button_is_a_quick_mute_only(self):
        self.boot("{music:true,effects:false,music_volume:0.5,effects_volume:0.5}")
        self.c.js("window.ChkAudio.toggleMuted()")
        st = self.state()
        self.assertEqual((st["muted"], st["s"]["sessionMuted"]), (True, True))
        self.assertEqual((st["s"]["music"], st["s"]["effects"]), (True, False))   # the saved switches did not move
        self.c.js("window.ChkAudio.toggleMuted()")
        st = self.state()
        self.assertEqual((st["music"], st["effects"], st["s"]["sessionMuted"]), (True, False, False))

    def test_old_single_setting_from_the_server_is_two_switches(self):
        # The server turns "sound off" into both off (stats.sound_pref); the page just reads them.
        self.boot("{music:false,effects:false,music_volume:0.35,effects_volume:0.35}")
        st = self.state()
        self.assertEqual((st["music"], st["effects"], st["plays"]), (False, False, False))
