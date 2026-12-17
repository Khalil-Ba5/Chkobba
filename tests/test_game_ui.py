"""Game UI (branch game-ui): fonts, icons, HUD, avatars, effects and the
results screen. Checks the pieces a test can see: files, budgets, markup."""
from __future__ import annotations

import os
import re
import unittest

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "ui", "static")


class FontTests(unittest.TestCase):
    def test_display_fonts_are_self_hosted_with_their_licences(self):
        css = open(os.path.join(STATIC, "css", "fonts.css"), encoding="utf-8").read()
        lic = open(os.path.join(STATIC, "fonts", "LICENSES.md"), encoding="utf-8").read()
        for fam in ("cairo",):                                        # game-ui-tone: Cairo chosen
            files = re.findall(rf"url\('\.\./fonts/({fam}-[a-z-]+-[0-9a-f]{{6}}\.woff2)'\)", css)
            self.assertEqual(len(files), 3, fam)                      # arabic, latin-ext, latin
            for f in files:
                self.assertTrue(os.path.isfile(os.path.join(STATIC, "fonts", f)), f)
            self.assertIn(f"## {fam.title()}", lic)
        self.assertNotIn("googleapis", css)
        for gone in ("Baloo", "Rubik"):                               # gone, files too
            self.assertNotIn(gone, css + lic)
        self.assertFalse([f for f in os.listdir(os.path.join(STATIC, "fonts")) if f.startswith(("baloo", "rubik"))])

    def test_cairo_is_the_display_font(self):
        tokens = open(os.path.join(STATIC, "css", "tokens.css"), encoding="utf-8").read()
        self.assertIn("--font-display: 'Cairo'", tokens)


class EmojiTests(unittest.TestCase):
    def test_the_list_and_the_folder_match(self):
        from services.emoji import EMOJI
        folder = os.path.join(STATIC, "img", "emoji")
        on_disk = {f[:-5] for f in os.listdir(folder) if f.endswith(".webp")}
        self.assertEqual(on_disk, set(EMOJI))                         # only the files used
        self.assertTrue(os.path.isfile(os.path.join(folder, "LICENSE.md")))
        total = sum(os.path.getsize(os.path.join(folder, k + ".webp")) for k in EMOJI)
        self.assertLess(total, 120_000)                               # small WebP files

    def test_credit_on_the_legal_notice(self):
        c = app.test_client()
        for q, word in (("en", "Phosphor Icons and Fluent Emoji by Microsoft (MIT licence)"),
                        ("fr", "Phosphor Icons et Fluent Emoji de Microsoft"), ("ar", "Phosphor Icons وFluent Emoji من Microsoft")):
            self.assertIn(word, c.get(f"/impressum?lang={q}").get_data(as_text=True), q)


class HomeIconTests(WebTestCase):
    def test_navigation_tiles_and_profile_use_the_flat_icons(self):
        p = Player()
        html = p.http.get("/").get_data(as_text=True)
        for key in ("zap", "friends", "bots", "sound-on"):
            self.assertRegex(html, rf'<use href="/static/img/icons\.svg\?v=[0-9a-f]+#i-{key}"/>')
        self.assertNotIn('src="/static/img/emoji/zap.webp', html)        # no 3D emoji outside rewards
        self.assertNotIn('class="emoji3d', html)
        self.assertIn("window.CHK_EMOJI=", html)                           # still there for the reward moment
        self.assertIn("window.CHK_ICONS=", html)
        html = p.http.get("/profile").get_data(as_text=True)
        for key in ("games", "winrate", "streak", "medal", "chkobba", "haya"):
            self.assertIn(f"#i-{key}", html)
        self.assertNotIn('class="emoji3d', html)

    def test_the_sprite_has_every_icon_and_is_small(self):
        from services.emoji import EMOJI
        svg = open(os.path.join(STATIC, "img", "icons.svg"), encoding="utf-8").read()
        for key in set(EMOJI) - {"party", "pensive"}:                  # those two: rewards and results only
            self.assertIn(f'<symbol id="i-{key}" viewBox="0 0 256 256" fill="currentColor">', svg)
        self.assertLess(len(svg.encode()), 16_000)
        self.assertTrue(os.path.isfile(os.path.join(STATIC, "img", "icons-LICENSE.md")))


class PhoneHudTests(WebTestCase):
    def test_home_profile_and_friends_have_the_phone_hud(self):
        p = Player()
        for path in ("/", "/profile", "/friends", "/lobby"):
            html = p.http.get(path).get_data(as_text=True)
            self.assertIn('class="phud-me"', html, path)
            self.assertIn('id="phud-friends"', html, path)
            self.assertIn('href="/profile" class="phud-me"', html, path)
        self.assertNotIn('class="phud-back', p.http.get("/").get_data(as_text=True))       # home: no back
        self.assertIn('class="phud-back', p.http.get("/profile").get_data(as_text=True))

    def test_the_friends_badge_counts_pending_requests(self):
        from tests.test_blocks import save
        a, b = save(Player()), save(Player())
        html = a.http.get("/").get_data(as_text=True)
        self.assertIn('id="phud-friends-count" data-count="0" hidden', html)
        self.assertEqual(b.post("/api/friends/add", guest_id=a.guest_id).status_code, 200)
        html = a.http.get("/").get_data(as_text=True)
        self.assertIn('id="phud-friends-count" data-count="1">1</span>', html)

    def test_not_during_a_game(self):
        a, b, room_id, _m = self.room_1v1()
        html = a.http.get(f"/play/{room_id}").get_data(as_text=True)
        self.assertNotIn('class="phud-me"', html)

    def test_the_first_visit_card_offers_the_languages(self):
        html = Player().http.get("/").get_data(as_text=True)
        self.assertIn('class="fv-langs"', html)
        for code in ("en", "fr", "ar-TN"):
            self.assertIn(f'class="fv-lang" lang="{code}"', html)


class AvatarSetTests(WebTestCase):
    def test_one_folder_one_list(self):
        from services.avatars import AVATAR_SET
        folder = os.path.join(STATIC, "avatar", "set")
        self.assertEqual({f[:-4] for f in os.listdir(folder) if f.endswith(".svg")}, {k for k, _ in AVATAR_SET})
        self.assertLess(sum(os.path.getsize(os.path.join(folder, f)) for f in os.listdir(folder)), 30_000)

    def test_frames_and_level_badges(self):
        from tests.test_blocks import save
        a, b = save(Player()), save(Player())                         # saved: the Founder frame
        home = a.http.get("/?view=table").get_data(as_text=True)
        self.assertIn("window.ChkAvatar=", home)
        # Friends: level and founder in the list, for the badge and the frame.
        self.assertEqual(b.post("/api/friends/add", guest_id=a.guest_id).status_code, 200)
        req = a.http.get("/api/friends/requests").get_json()["requests"][0]
        self.assertEqual(a.post("/api/friends/respond", request_id=req["request_id"], accept=True).status_code, 200)
        f = b.http.get("/api/friends/list").get_json()["friends"][0]
        self.assertTrue(f["founder"])
        self.assertGreaterEqual(f["level"], 1)
        # The table: the opponent's frame and badge (as of joining).
        room_id = a.post("/api/rooms/invite").get_json()["room_id"]
        self.assertEqual(b.post(f"/api/rooms/{room_id}/join").status_code, 200)
        web.GameManager.create_mp(room_id, 11, app.game_store, 0).commit_opening_cut_choice(True, 0)
        html = b.http.get(f"/play/{room_id}").get_data(as_text=True)
        self.assertRegex(html, r'class="opp-profile-trigger zone-avatar-inline av-frame av-founder" data-level="\d+"')
        self.assertRegex(html, r'human-avatar-slot av-frame av-founder" data-level="\d+" id="zone-player-avatar"')

    def test_bots_get_a_picture_of_the_set(self):
        p = Player()
        p.http.post("/team/start", data={"target_score": 11, "_csrf_token": p.csrf})
        html = p.http.get("/team").get_data(as_text=True)
        self.assertNotIn('team-avatar ally" aria-hidden="true">S<', html)
        self.assertEqual(len(re.findall(r'<img class="avatar-img team-avatar (?:ally|opp)" src="/static/avatar/set/\w+\.svg\?v=', html)), 3)

    def test_the_picker_offers_the_set(self):
        html = Player().http.get("/profile").get_data(as_text=True)
        keys = re.findall(r'class="avatar-pick-btn[^"]*" role="radio"\s+data-key="(\w+)"', html)
        from services.avatars import AVATAR_SET
        self.assertEqual(keys, [k for k, _ in AVATAR_SET])


class NoLetterAvatarTests(WebTestCase):
    """game-ui-atmosphere: a player without a picture (an old row, a test
    account) gets one of the 12, everywhere; never a letter."""
    SET_URL = r"/static/avatar/set/\w+\.svg\?v=[0-9a-f]+"

    def _no_picture(self, p):
        from models.db import get_connection
        conn = get_connection()
        conn.execute("UPDATE guests SET avatar_key = NULL WHERE guest_id = ?", (p.guest_id,))
        conn.commit(); conn.close()
        with p.http.session_transaction() as s:
            s.pop("avatar_key", None)

    def test_the_fallback_is_a_set_picture_fixed_per_player(self):
        with app.test_request_context():
            u1 = web._player_avatar_url(None, "guest-a")
            self.assertRegex(u1, self.SET_URL)
            self.assertEqual(u1, web._player_avatar_url(None, "guest-a"))      # the same each time
            self.assertRegex(web._player_avatar_url("not-a-key", "x"), self.SET_URL)
            self.assertRegex(web._player_avatar_url(None), self.SET_URL)        # even with nothing known
            seen = {web._player_avatar_url(None, f"g{i}") for i in range(60)}
            self.assertGreater(len(seen), 6)                                    # spread over the set

    def test_pages_and_lists_show_no_letter(self):
        from tests.test_blocks import save
        a, b = save(Player()), save(Player())
        self._no_picture(a); self._no_picture(b)
        self.assertEqual(b.post("/api/friends/add", guest_id=a.guest_id).status_code, 200)
        req = a.http.get("/api/friends/requests").get_json()["requests"][0]
        self.assertEqual(a.post("/api/friends/respond", request_id=req["request_id"], accept=True).status_code, 200)
        for path in ("/", "/profile", "/friends", "/lobby"):
            html = a.http.get(path).get_data(as_text=True)
            self.assertIsNone(re.search(r'class="avatar-dot(?! avatar-lg (?:waiting-avatar-empty|t2-empty-dot))[^"]*"', html), path)
        self.assertRegex(b.http.get("/api/friends/list").get_json()["friends"][0]["avatar_url"], self.SET_URL)
        summary = b.http.get(f"/api/players/{a.guest_id}/summary").get_json()
        self.assertRegex(summary["avatar_url"], self.SET_URL)
        # The table: the opponent's picture.
        room_id = a.post("/api/rooms/invite").get_json()["room_id"]
        self.assertEqual(b.post(f"/api/rooms/{room_id}/join").status_code, 200)
        html = b.http.get(f"/play/{room_id}").get_data(as_text=True)
        self.assertNotIn('class="avatar-dot avatar-lg" style', html)
        self.assertIsNone(re.search(r'class="avatar-dot[^"]*" style="background', html))

    def test_empty_seats_have_no_question_mark(self):
        a, b, room_id, _m = self.room_1v1()
        html = a.http.get("/lobby").get_data(as_text=True) + a.http.get(f"/play/{room_id}").get_data(as_text=True)
        self.assertNotIn('waiting-avatar-empty">?<', html)


class JuiceTests(WebTestCase):
    def test_the_record_for_the_reward_moment_has_no_guest_id(self):
        import json
        p = Player()
        html = p.http.get("/profile").get_data(as_text=True)
        self.assertIn("/static/js/game-juice.js?v=", html)
        m = re.search(r"window\.CHK_ME=(\{.*?\});", html)
        self.assertIsNotNone(m)
        me = json.loads(m.group(1))
        self.assertEqual(set(me), {"id", "level", "goals", "founder", "goal_xp", "founder_xp"})
        self.assertRegex(me["id"], r"^\d{8}$")                         # the public number
        self.assertNotIn(p.guest_id, m.group(1))
        first = app.test_client().get("/").get_data(as_text=True)       # first visit: no account yet
        self.assertNotIn("window.CHK_ME=", first)

    def test_counts_up_and_vibrations_setting(self):
        p = Player()
        self.assertIn('<dd data-countup="0">0</dd>', p.http.get("/profile").get_data(as_text=True))   # the Chkobba stats card (bermilas…)
        self.assertIn('data-pref="turn_vibrate"', p.http.get("/settings").get_data(as_text=True))

    def test_a_reward_waiting_shows_on_the_hud(self):
        from tests.test_blocks import save
        from tests.test_profile import finish_a_game
        p = Player()
        self.assertNotIn('class="count-badge phud-reward-badge"', p.http.get("/").get_data(as_text=True))
        finish_a_game(p.guest_id)                                       # played, not saved: the Founder reward waits
        self.assertIn('class="count-badge phud-reward-badge"', p.http.get("/").get_data(as_text=True))
        save(p)
        self.assertNotIn('class="count-badge phud-reward-badge"', p.http.get("/").get_data(as_text=True))


class ResultsTests(WebTestCase):
    def test_a_game_moment_with_play_again_first_and_the_save_card_below(self):
        a, b, room_id, manager = self.room_1v1()
        manager.match_scores = [30, 0]
        self.play_out_round(manager)
        html = a.http.get(f"/play/{room_id}").get_data(as_text=True)
        self.assertIn('id="res-hero" data-outcome="win"', html)
        self.assertRegex(html, r'id="res-my" data-countup="\d+"')
        i_again, i_home = html.index('id="rematch-btn" class="btn-gold res-btn res-again'), html.index('res-btn res-home')
        i_save = html.index('id="mo-save"')
        self.assertLess(i_again, i_home)
        self.assertLess(i_home, i_save)                                  # the save card below the buttons
        self.assertIn("Play again", html)
        lost = b.http.get(f"/play/{room_id}").get_data(as_text=True)
        self.assertIn('data-outcome="lose"', lost)

    def test_the_2v2_pages_have_the_same_screen(self):
        p = Player()
        p.http.post("/team/start", data={"target_score": 11, "_csrf_token": p.csrf})
        html = p.http.get("/team").get_data(as_text=True)
        self.assertIn('id="res-hero" data-outcome="" data-xp="', html)
        self.assertIn('data-xp-in="0"', html)


class PhoneTopBarTests(WebTestCase):
    """The compact top bar of the mockup (already in place): avatar with level ring and XP bar
    to the profile, friends with its badge, sound, the connection dot; the language in Profile."""

    def test_home_top_bar_and_the_language_in_the_profile(self):
        p = Player()
        home = p.http.get("/").get_data(as_text=True)
        head = home[home.index('<header class="hud'):home.index("</header>")]
        for part in ('class="phud-me"', 'class="phud-ring"', 'class="phud-xp"', 'class="phud-level"',
                     'id="phud-friends"', 'id="phud-friends-count"', 'id="sound-btn"', 'id="conn-dot"'):
            self.assertIn(part, head, part)
        self.assertIn('id="set-lang"', p.http.get("/settings").get_data(as_text=True))
        css = open(os.path.join(STATIC, "css", "game-ui.css"), encoding="utf-8").read()
        self.assertIn(".has-phud :is(.hud-brand, .lang-wrap, .hud-btn, .hud-user-wrap) { display: none !important; }", css)
