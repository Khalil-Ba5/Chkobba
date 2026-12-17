"""Saved accounts, part 1: the account model (services/accounts.py).

Linking makes a guest a saved account (nothing else moves), unlinking keeps
at least one method, account deletion and the admin's reset remove what the
provider gave, and the provider photo is used only when chosen.
"""
from __future__ import annotations

import io
import re
import time

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from models.db import get_connection
from services import accounts, stats


def png(w=300, h=200, color=(200, 30, 30)) -> bytes:
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (w, h), color).save(out, "PNG")
    return out.getvalue()


def add_recovery_row(guest_id: str) -> None:
    conn = get_connection()
    try:
        conn.execute("INSERT INTO recovery_codes (guest_id, code_hash, code_enc, created_at) VALUES (?, ?, ?, ?)",
                     (guest_id, "h" + guest_id, "x", "2026-01-01T00:00:00+00:00"))
        conn.commit()
    finally:
        conn.close()


class LinkTests(WebTestCase):
    def test_first_link_saves_the_guest_and_nothing_moves(self):
        p = Player()
        stats.record_game(p.guest_id, match_key=f"{p.guest_id}-1", mode="solo", category="bot",
                          opponents=["Sidi Daoued"], my_score=11, opp_score=4, result="W")
        before = stats.summary(p.guest_id)
        self.assertFalse(accounts.is_saved(p.guest_id))
        self.assertEqual(accounts.link(p.guest_id, "google", "g-123", "khalil@example.com"), "linked")
        self.assertTrue(accounts.is_saved(p.guest_id))
        self.assertEqual(stats.summary(p.guest_id)["games"], before["games"])
        self.assertEqual(accounts.find("google", "g-123"), p.guest_id)
        self.assertEqual(accounts.link(p.guest_id, "google", "g-123", "new@example.com"), "already")
        self.assertEqual(accounts.methods(p.guest_id)[0]["email"], "new@example.com")

    def test_one_provider_account_belongs_to_one_guest(self):
        a, b = Player(), Player()
        accounts.link(a.guest_id, "facebook", "fb-1", None)
        self.assertEqual(accounts.link(b.guest_id, "facebook", "fb-1", None), "taken")
        self.assertEqual(accounts.link(a.guest_id, "facebook", "fb-2", None), "other_linked")

    def test_only_the_id_and_email_are_stored(self):
        from models.dbapi import table_columns
        conn = get_connection()
        try:
            cols = set(table_columns(conn, "account_links"))
        finally:
            conn.close()
        self.assertEqual(cols, {"id", "guest_id", "provider", "subject", "email", "created_at", "last_login_at"})

    def test_masked_email(self):
        self.assertEqual(accounts.mask_email("khalil@gmail.com"), "k•••@gmail.com")
        self.assertEqual(accounts.mask_email(None), "")


class UnlinkTests(WebTestCase):
    def test_the_last_method_stays(self):
        p = Player()
        accounts.link(p.guest_id, "google", "g-last", None)
        r = p.post("/api/account/unlink", method="google")
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "unlink_last_method"))
        add_recovery_row(p.guest_id)
        self.assertEqual(p.post("/api/account/unlink", method="google").status_code, 200)
        self.assertEqual(accounts.method_names(p.guest_id), ["recovery"])
        self.assertEqual(p.post("/api/account/unlink", method="facebook").get_json()["error"], "unlink_not_linked")

    def test_csrf_needed(self):
        p = Player()
        r = p.http.post("/api/account/unlink", json={"method": "google"})
        self.assertEqual(r.status_code, 403)


class DeletionTests(WebTestCase):
    def test_delete_my_account_removes_the_methods_and_photo(self):
        p = Player()
        accounts.link(p.guest_id, "google", "g-del", "x@example.com")
        add_recovery_row(p.guest_id)
        accounts.save_photo(p.guest_id, "google", accounts.make_webp(png()))
        from services import account_prompts
        account_prompts.dismiss(p.guest_id, "games3")                     # a player_prefs row
        self.assertEqual(p.post("/api/account/delete", confirm="DELETE").status_code, 200)
        self.assertEqual(account_prompts._prefs(p.guest_id), {})
        self.assertEqual(accounts.methods(p.guest_id), [])
        self.assertIsNone(accounts.photo(p.guest_id))
        self.assertIsNone(accounts.find("google", "g-del"))


class PhotoTests(WebTestCase):
    def test_resized_to_a_128_webp(self):
        from PIL import Image
        webp = accounts.make_webp(png(400, 250))
        im = Image.open(io.BytesIO(webp))
        self.assertEqual((im.format, im.size), ("WEBP", (128, 128)))
        self.assertIsNone(accounts.make_webp(b"not a picture"))

    def test_only_provider_hosts_over_https(self):
        ok = ("https://lh3.googleusercontent.com/a/x=s96-c", "https://scontent.xx.fbcdn.net/v/t1.jpg",
              "https://platform-lookaside.fbsbx.com/platform/profilepic/?asid=1")
        bad = ("http://lh3.googleusercontent.com/a", "https://evil.com/googleusercontent.com",
               "https://googleusercontent.com.evil.com/x", "https://127.0.0.1/x", "file:///etc/passwd")
        for u in ok:
            self.assertTrue(accounts.photo_host_ok(u), u)
        for u in bad:
            self.assertFalse(accounts.photo_host_ok(u), u)
        self.assertIsNone(accounts.fetch_photo("https://evil.com/a.jpg", http=lambda *a: (200, png())))

    def test_chosen_after_sign_in_then_reversible(self):
        p = Player()
        from models.guests import get_guest
        before = get_guest(p.guest_id)["avatar_key"]
        accounts.link(p.guest_id, "google", "g-photo", None)
        with p.http.session_transaction() as s:
            s["pending_photo"] = {"guest": p.guest_id, "provider": "google",
                                  "url": "https://lh3.googleusercontent.com/a/pic", "exp": time.time() + 60}
        html = p.http.get("/profile").get_data(as_text=True)
        self.assertIn('id="photo-choice"', html)
        self.assertIn('id="photo-keep" autofocus', html)                     # keeping is the default
        orig = accounts.fetch_photo
        accounts.fetch_photo = lambda url, http=None: png()
        try:
            d = p.post("/api/account/photo", choice="use").get_json()
        finally:
            accounts.fetch_photo = orig
        self.assertTrue(d["ok"])
        self.assertRegex(d["avatar_url"], r"^/avatar/p/[0-9a-f]{16}\.webp$")
        img = p.http.get(d["avatar_url"])
        self.assertEqual((img.status_code, img.mimetype), (200, "image/webp"))
        self.assertNotIn('id="photo-choice"', p.http.get("/profile").get_data(as_text=True))   # answered
        self.assertEqual(Player().http.get(d["avatar_url"]).status_code, 200)   # shown: everyone sees it
        photo_url = d["avatar_url"]
        d = p.post("/api/account/photo", choice="off").get_json()
        self.assertEqual(d["avatar_key"], before)                            # the picture chosen before
        # Turned off: the stored copy is deleted at once, for everyone, its owner too.
        self.assertIsNone(accounts.photo(p.guest_id))
        self.assertEqual(Player().http.get(photo_url).status_code, 404)
        self.assertEqual(p.http.get(photo_url).status_code, 404)
        conn = get_connection()
        try:
            self.assertIsNone(conn.execute("SELECT 1 FROM player_photos WHERE guest_id = ?", (p.guest_id,)).fetchone())
        finally:
            conn.close()
        r = p.post("/api/account/photo", choice="on")                       # nothing left to turn on
        self.assertEqual((r.status_code, r.get_json()["error"]), (404, "no_photo"))

    def test_keep_downloads_nothing(self):
        p = Player()
        with p.http.session_transaction() as s:
            s["pending_photo"] = {"guest": p.guest_id, "provider": "facebook",
                                  "url": "https://scontent.xx.fbcdn.net/p.jpg", "exp": time.time() + 60}
        called = []
        orig = accounts.fetch_photo
        accounts.fetch_photo = lambda url, http=None: called.append(url) or png()
        try:
            self.assertTrue(p.post("/api/account/photo", choice="keep").get_json()["ok"])
        finally:
            accounts.fetch_photo = orig
        self.assertEqual(called, [])
        self.assertIsNone(accounts.photo(p.guest_id))

    def test_unlink_and_admin_reset_delete_it(self):
        p = Player()
        accounts.link(p.guest_id, "facebook", "fb-photo", None)
        add_recovery_row(p.guest_id)
        accounts.save_photo(p.guest_id, "facebook", accounts.make_webp(png()))
        pid = accounts.photo(p.guest_id)["photo_id"]
        accounts.unlink(p.guest_id, "facebook")
        self.assertIsNone(accounts.photo(p.guest_id))
        self.assertEqual(p.http.get(f"/avatar/p/{pid}.webp").status_code, 404)
        from services import moderation
        accounts.save_photo(p.guest_id, "facebook", accounts.make_webp(png()))
        moderation.reset_name(p.guest_id, reason="test", admin="owner", ip=None)
        self.assertIsNone(accounts.photo(p.guest_id))

    def test_only_my_own_photo_can_be_chosen_in_the_name_popup(self):
        a, b = Player(), Player()
        key = accounts.save_photo(a.guest_id, "google", accounts.make_webp(png()))
        r = b.post("/api/profile/name", name="Bob", avatar_key=key)
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "invalid_avatar"))
        r = a.post("/api/profile/name", name="Alice", avatar_key=key)      # saving the name keeps it
        self.assertEqual(r.status_code, 200)
        self.assertEqual(accounts.photo(a.guest_id)["in_use"], True)

    def test_migration_0020_deletes_only_hidden_photos(self):
        # Before 2026-12-09 turning the photo off kept it, hidden: migration 0020 deletes those.
        from models.migrations import _m0020_hidden_photos
        shown, hidden, a_pic = Player(), Player(), Player()
        accounts.save_photo(shown.guest_id, "google", accounts.make_webp(png()))
        accounts.save_photo(hidden.guest_id, "facebook", accounts.make_webp(png()))
        accounts.save_photo(a_pic.guest_id, "google", accounts.make_webp(png()))
        conn = get_connection()
        try:
            # The old "off": the photo row stays, another picture is shown.
            conn.execute("UPDATE guests SET avatar_key = 'diamond' WHERE guest_id = ?", (hidden.guest_id,))
            conn.execute("UPDATE guests SET avatar_key = NULL WHERE guest_id = ?", (a_pic.guest_id,))
            conn.commit()
            cur = conn.cursor()
            _m0020_hidden_photos(cur)
            conn.commit()
        finally:
            conn.close()
        self.assertTrue(accounts.photo(shown.guest_id)["in_use"])          # still shown: kept
        self.assertIsNone(accounts.photo(hidden.guest_id))
        self.assertIsNone(accounts.photo(a_pic.guest_id))
        conn = get_connection()
        try:
            self.assertEqual(conn.execute("SELECT avatar_key FROM guests WHERE guest_id = ?",
                                          (hidden.guest_id,)).fetchone()["avatar_key"], "diamond")
        finally:
            conn.close()

    def test_another_picture_in_the_name_popup_deletes_the_photo(self):
        a = Player()
        key = accounts.save_photo(a.guest_id, "google", accounts.make_webp(png()))
        r = a.post("/api/profile/name", name="Alice", avatar_key="salma")
        self.assertEqual((r.status_code, r.get_json()["avatar_key"]), (200, "salma"))
        self.assertIsNone(accounts.photo(a.guest_id))
        r = a.post("/api/profile/name", name="Alice", avatar_key=key)      # gone: can't be chosen back
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "invalid_avatar"))


class NicknameTests(WebTestCase):
    def test_first_name_only_and_filters_apply(self):
        from services.nicknames import with_first_name
        names = ["Djerba Dinari", "Sfax Karta", "Tunis Chkobba", "7aya 12"]
        self.assertEqual(with_first_name(names, "Khalil Barbouche")[:1], ["Khalil"])
        self.assertEqual(len(with_first_name(names, "Khalil Barbouche")), 4)
        self.assertEqual(with_first_name(names, "Karim"), names)                 # a bot's name
        self.assertEqual(with_first_name(names, "<b>"), names)
        self.assertEqual(with_first_name(names, ""), names)

    def test_suggestions_endpoint_uses_the_session_first_name(self):
        p = Player()
        with p.http.session_transaction() as s:
            s["provider_first_name"] = "Amel"
        html = p.http.get("/profile").get_data(as_text=True)
        self.assertIn("Amel", html)


class ProfileAccountTests(WebTestCase):
    def test_guest_then_saved(self):
        p = Player()
        html = p.http.get("/settings").get_data(as_text=True)
        self.assertIn("Not saved yet", html)
        accounts.link(p.guest_id, "google", "g-prof", "khalil@gmail.com")
        html = p.http.get("/settings").get_data(as_text=True)
        self.assertIn("Your progress is saved", html)
        self.assertIn("k•••@gmail.com", html)
        self.assertNotIn("khalil@gmail.com", html)
        self.assertRegex(html, r'class="lobby-btn lobby-btn-ghost js-unlink" data-method="google" disabled')


class AdminMethodsTests(WebTestCase):
    def test_admin_player_page_lists_the_methods(self):
        from tests.admin_helpers import AdminTestCase  # noqa: F401
        from services import admin_players
        p = Player()
        accounts.link(p.guest_id, "google", "g-adm", "z@example.com")
        prof = admin_players.profile(p.guest_id)
        self.assertEqual([m["method"] for m in prof["methods"]], ["google"])
        tpl = open("ui/templates/admin/player.html", encoding="utf-8").read()
        self.assertTrue(re.search(r'id="account-methods"', tpl))


class NoInitialsAvatarTests(WebTestCase):
    def test_no_initials_style_avatar_is_rendered(self):
        import io as _io
        from pathlib import Path
        from PIL import Image, ImageDraw, ImageFont
        from services import accounts
        from ui.app import app as flask_app
        # 1. No page or script draws a letter as a picture.
        ui = Path(__file__).resolve().parent.parent / "ui"
        bad = re.compile(r"\{\{[^}]*avatar_initial[^}]*\}\}(?![^<]*\|\s*tojson)|charAt\(0\)|"
                         r"(display_name|name)\[0\]\s*(\||\}\})")
        for f in [*ui.glob("templates/**/*.html"), *ui.glob("static/js/*.js")]:
            for line in f.read_text(encoding="utf-8").splitlines():
                if "tojson" not in line and "player_avatar(" not in line:
                    self.assertIsNone(bad.search(line), f"{f.name}: {line.strip()}")
        # 2. A provider's letter picture is swapped for a drawn one.
        im = Image.new("RGB", (128, 128), (81, 45, 168))
        d = ImageDraw.Draw(im)
        d.text((64, 64), "K", fill="white", anchor="mm", font=ImageFont.load_default(size=72))
        buf = _io.BytesIO()
        im.save(buf, "PNG")
        p = Player()
        key = accounts.save_photo(p.guest_id, "google", accounts.make_webp(buf.getvalue()))
        with flask_app.test_request_context():
            r = p.http.get(f"/avatar/p/{key.split(':')[1]}.webp")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/static/avatar/", r.headers["Location"])
