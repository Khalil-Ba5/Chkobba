"""Sharing (daily loop, part 4): the Open Graph preview on the home page and on invite links,
the 1200x630 picture, and the invite message in each language."""
from __future__ import annotations

import io
import os
import re
from html import unescape
from unittest import mock

from tests.test_web import Player, WebTestCase, app  # noqa: F401  (sets up the test DB)

ENV = {"PUBLIC_BASE_URL": "https://chkobba.example", "RENDER_EXTERNAL_URL": ""}
NB = " "


def metas(html: str) -> dict:
    """{property or name: content} of the page's <meta> tags."""
    out = {}
    for tag in re.findall(r"<meta [^>]*>", html):
        key = re.search(r'(?:property|name)="([^"]+)"', tag)
        val = re.search(r'content="([^"]*)"', tag)
        if key and val:
            out[key.group(1)] = unescape(val.group(1))
    return out


class HomePreviewTests(WebTestCase):
    def get(self, path="/", **headers):
        with mock.patch.dict(os.environ, ENV):
            return app.test_client().get(path, headers=headers).get_data(as_text=True)

    def test_home_has_the_tags_with_absolute_https_urls(self):
        m = metas(self.get())
        for key in ("og:title", "og:description", "og:image", "og:url", "og:type", "og:site_name",
                    "twitter:card", "twitter:image", "og:image:width", "og:image:height"):
            self.assertIn(key, m, key)
        self.assertRegex(m["og:image"], r"^https://chkobba\.example/static/img/og/og-home\.jpg\?v=\w+$")
        self.assertEqual(m["og:image"], m["twitter:image"])
        self.assertEqual(m["og:url"], "https://chkobba.example/")
        self.assertEqual((m["og:image:width"], m["og:image:height"]), ("1200", "630"))
        self.assertEqual(m["twitter:card"], "summary_large_image")
        for key in ("og:image", "og:url"):
            self.assertFalse(m[key].startswith("http://"), key)

    def test_the_title_and_description_come_in_each_language(self):
        en = metas(self.get())
        fr = metas(self.get(**{"Accept-Language": "fr"}))
        ar = metas(self.get(**{"Accept-Language": "ar-TN"}))
        self.assertEqual(en["og:title"], "Chkobba: the Tunisian card game")
        self.assertEqual(fr["og:title"], f"Chkobba{NB}: le jeu de cartes tunisien")
        self.assertIn("لعبة الكارطة التونسية", ar["og:title"])
        self.assertIn("شكبّة", ar["og:title"])                       # the name as Arabic pages write it
        self.assertEqual((en["og:locale"], fr["og:locale"], ar["og:locale"]), ("en_US", "fr_FR", "ar_TN"))
        self.assertEqual(len({en["og:description"], fr["og:description"], ar["og:description"]}), 3)

    def test_the_name_comes_from_the_brand_config(self):
        from services import brand
        with mock.patch.object(brand, "APP_NAME", "Zrig"), mock.patch.object(brand, "LOCAL_NAMES", {}):
            self.assertEqual(metas(self.get())["og:title"], "Zrig: the Tunisian card game")
            self.assertEqual(metas(self.get())["og:site_name"], "Zrig")

    def test_the_picture_is_served_and_is_1200_by_630(self):
        from PIL import Image
        m = metas(self.get())
        path = m["og:image"].replace("https://chkobba.example", "")
        r = app.test_client().get(path)
        self.assertEqual((r.status_code, r.mimetype), (200, "image/jpeg"))
        self.assertLess(len(r.data), 300 * 1024)                    # light enough for WhatsApp
        self.assertEqual(Image.open(io.BytesIO(r.data)).size, (1200, 630))

    def test_no_tags_leak_a_player(self):
        p = Player()
        with mock.patch.dict(os.environ, ENV):
            html = p.http.get("/").get_data(as_text=True)
        head = html[:html.index("</head>")]
        self.assertNotIn(p.guest_id, "".join(re.findall(r'<meta (?:property|name)="(?:og|twitter):[^>]*>', head)))


class InvitePreviewTests(WebTestCase):
    def invite(self, lang_hint=None, **headers):
        with mock.patch.dict(os.environ, ENV):
            p = Player()
            body = p.http.post("/api/rooms/invite", json={"_csrf_token": p.csrf}).get_json()
            guest = app.test_client()                               # a crawler: no cookie
            path = f"/play/{body['room_id']}" + (f"?l={lang_hint}" if lang_hint else "")
            return body, guest.get(path, headers=headers).get_data(as_text=True)

    def test_an_invite_link_has_the_tags_with_https_urls(self):
        body, html = self.invite()
        m = metas(html)
        self.assertEqual(m["og:title"], "I challenge you at Chkobba 🌶️")
        self.assertEqual(m["og:url"], f"https://chkobba.example/play/{body['room_id']}")
        self.assertTrue(m["og:image"].startswith("https://chkobba.example/static/img/og/og-home.jpg"))
        self.assertEqual(m["twitter:card"], "summary_large_image")

    def test_a_language_hint_on_the_link_picks_the_preview_language(self):
        _b, html = self.invite("fr")                                # a crawler's Accept-Language is English
        self.assertEqual(metas(html)["og:title"], "Je te défie à la Chkobba 🌶️")
        self.assertEqual(metas(html)["og:locale"], "fr_FR")
        _b, html = self.invite("ar-TN")
        self.assertIn("نتحدّاك", metas(html)["og:title"])
        _b, html = self.invite("xx")                                # unknown: the usual language
        self.assertEqual(metas(html)["og:title"], "I challenge you at Chkobba 🌶️")

    def test_the_team_invite_page_has_the_tags_too(self):
        src = open("ui/templates/team_online.html", encoding="utf-8").read()
        self.assertIn("og_kind = 'invite'", src)
        self.assertIn("partials/og_meta.html", src)


class InviteTextTests(WebTestCase):
    def text(self, lang):
        from ui import i18n
        return i18n.translate(lang, "play.whatsapp_text", url="https://x.example/play/abc")

    def test_the_message_in_each_language(self):
        self.assertEqual(self.text("en"), "I challenge you at Chkobba 🌶️ — join my table: https://x.example/play/abc")
        self.assertEqual(self.text("fr"), f"Je te défie à la chkobba 🌶️ — rejoins ma table{NB}: https://x.example/play/abc")
        ar = self.text("ar-TN")
        self.assertIn("نتحدّاك في الشكبّة 🌶️", ar)
        self.assertIn("ادخل لطاولتي", ar)
        self.assertIn("https://x.example/play/abc", ar)

    def test_the_waiting_room_shares_with_a_language_hint(self):
        with mock.patch.dict(os.environ, ENV):
            p = Player()
            body = p.http.post("/api/rooms/invite", json={"_csrf_token": p.csrf}).get_json()
            p.post("/api/profile/locale", locale="fr")
            page = p.http.get(f"/play/{body['room_id']}").get_data(as_text=True)
        href = re.search(r'href="(https://wa\.me/\?text=[^"]+)"', page).group(1)
        from urllib.parse import unquote
        self.assertIn(f"/play/{body['room_id']}?l=fr", unquote(href))
        self.assertIn("Je te défie à la chkobba", unquote(href))
        # the copy button keeps the plain link
        self.assertIn(f'data-url="https://chkobba.example/play/{body["room_id"]}"', page)

    def test_the_share_sheet_message_adds_the_hint_in_script(self):
        js = open("ui/static/js/share.js", encoding="utf-8").read()
        self.assertIn("'?l=' + encodeURIComponent(lang)", js)
        self.assertIn("lang !== 'en'", js)
