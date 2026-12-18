"""Saved accounts, part 5: "I already have an account" (sheet, menu, profile,
first visit) and signing in with Google / Facebook: switch, or keep / merge."""
from __future__ import annotations

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from tests.oauth_helpers import fake_facebook, fake_google, fb_sign_in, sign_in
from tests.admin_helpers import audit_rows
from services import accounts, stats


def win(gid, key):
    stats.record_game(gid, match_key=f"{gid}-{key}", mode="solo", category="bot", opponents=["Brahim"],
                      my_score=11, opp_score=4, result="W")


class ProviderSignInTests(WebTestCase):
    def test_another_browser_switches_to_the_saved_account(self):
        owner, phone = Player(), Player()
        win(owner.guest_id, "o1")
        with fake_google() as fg:
            sign_in(owner, fg)                                     # saved with Google
            r = sign_in(phone, fg, intent="signin", next_path="/")
        self.assertEqual(r.headers["Location"], "/?account=signed_in")
        self.assertEqual(phone.current_guest(), owner.guest_id)
        self.assertEqual(audit_rows("account_signin", target_id=owner.guest_id)[0]["admin"], "player")
        with phone.http.session_transaction() as s:
            self.assertNotIn("pending_photo", s)                   # the photo is offered after linking only

    def test_progress_on_this_browser_asks_first(self):
        owner, laptop = Player(), Player()
        win(laptop.guest_id, "l1")
        with fake_google() as fg:
            sign_in(owner, fg)
            r = sign_in(laptop, fg, intent="signin", next_path="/")
        self.assertEqual(r.headers["Location"], "/?account=choose")
        self.assertEqual(laptop.current_guest(), laptop.guest_id)
        self.assertIn('id="merge-choice"', laptop.http.get("/").get_data(as_text=True))
        laptop.post("/api/account/choose", choice="merge")
        self.assertEqual(laptop.current_guest(), owner.guest_id)
        self.assertEqual(stats.summary(owner.guest_id)["games"], 1)

    def test_save_button_with_an_account_used_elsewhere_signs_in(self):
        owner, other = Player(), Player()
        with fake_facebook() as fb:
            fb_sign_in(owner, fb)
            r = fb_sign_in(other, fb, intent="link")
        self.assertEqual(r.headers["Location"], "/settings?account=signed_in#account")
        self.assertEqual(other.current_guest(), owner.guest_id)
        self.assertEqual(accounts.method_names(owner.guest_id), ["facebook"])

    def test_unknown_provider_account_saves_this_browser(self):
        p = Player()
        with fake_google() as fg:
            r = sign_in(p, fg, intent="signin", next_path="/")
        self.assertEqual(r.headers["Location"], "/?account=linked")
        self.assertEqual(accounts.find("google", fg.sub), p.guest_id)

    def test_same_account_again(self):
        p = Player()
        with fake_google() as fg:
            sign_in(p, fg)
            r = sign_in(p, fg, intent="signin", next_path="/")
        self.assertEqual(r.headers["Location"], "/?account=already")


class EntryPointTests(WebTestCase):
    def test_sheet_on_home_and_profile(self):
        p = Player()
        for page in ("/", "/profile"):
            html = p.http.get(page).get_data(as_text=True)
            self.assertIn('id="signin-sheet"', html, page)
            self.assertIn("Use a recovery code", html, page)
        with fake_google(), fake_facebook():
            html = p.http.get("/").get_data(as_text=True)
        sheet = html[html.index('id="signin-sheet"'):]
        sheet = sheet[:sheet.index("</dialog>")]
        self.assertIn('name="intent" value="signin"', sheet)
        self.assertIn("Continue with Google", sheet)
        self.assertIn("Continue with Facebook", sheet)

    def test_menu_item_for_guests_only(self):
        p = Player()
        self.assertIn('id="hud-menu-signin"', p.http.get("/lobby").get_data(as_text=True))
        p.post("/api/account/recovery", action="create")
        self.assertNotIn('id="hud-menu-signin"', p.http.get("/lobby").get_data(as_text=True))

    def test_first_visit_and_profile(self):
        p = Player()
        self.assertIn('class="fv-account js-open-signin"', p.http.get("/").get_data(as_text=True))
        self.assertIn('class="lobby-btn lobby-btn-ghost js-open-signin"', p.http.get("/settings").get_data(as_text=True))
