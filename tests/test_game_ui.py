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
    def test_baloo_is_self_hosted_with_its_licence(self):
        css = open(os.path.join(STATIC, "css", "fonts.css"), encoding="utf-8").read()
        files = re.findall(r"url\('\.\./fonts/(baloo-bhaijaan-2-[a-z-]+-[0-9a-f]{6}\.woff2)'\)", css)
        self.assertEqual(len(files), 3)                               # arabic, latin-ext, latin
        for f in files:
            self.assertTrue(os.path.isfile(os.path.join(STATIC, "fonts", f)), f)
        self.assertNotIn("googleapis", css)
        self.assertIn("## Baloo Bhaijaan 2", open(os.path.join(STATIC, "fonts", "LICENSES.md"), encoding="utf-8").read())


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
        for q, word in (("en", "Fluent Emoji by Microsoft (MIT licence)"), ("fr", "Fluent Emoji de Microsoft"),
                        ("ar", "Fluent Emoji من Microsoft")):
            self.assertIn(word, c.get(f"/impressum?lang={q}").get_data(as_text=True), q)


class HomeIconTests(WebTestCase):
    def test_home_and_profile_use_the_3d_icons_with_versioned_urls(self):
        p = Player()
        html = p.http.get("/").get_data(as_text=True)
        for key in ("zap", "friends", "bots"):
            self.assertRegex(html, rf'src="/static/img/emoji/{key}\.webp\?v=[0-9a-f]+"')
        self.assertIn("window.CHK_EMOJI=", html)
        html = p.http.get("/profile").get_data(as_text=True)
        for key in ("games", "winrate", "streak", "medal", "chkobba", "haya"):
            self.assertIn(f"/static/img/emoji/{key}.webp?v=", html)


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
