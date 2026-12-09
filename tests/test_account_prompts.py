"""Saved accounts, part 6: when and where to ask. The "save your progress"
card (moments, every 3 days, 3 "Not now"), the friend gate, in-app browsers
and our own numbers (shown / dismissed / linked, by moment)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest import mock

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from tests.admin_helpers import AdminTestCase
from tests.oauth_helpers import FB_ENV, GOOGLE_ENV, fake_google, sign_in
from services import account_prompts as AP, accounts, stats

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def game(gid, n, result="L", feats=None):
    stats.record_game(gid, match_key=f"{gid}-p{n}", mode="solo", category="bot", opponents=["Brahim"],
                      my_score=11 if result == "W" else 4, opp_score=4 if result == "W" else 11,
                      result=result, feats=feats)


def save(p):
    return p.post("/api/account/recovery", action="create")


def card(html):
    return 'id="acct-prompt"' in html


class PickTests(WebTestCase):
    def test_never_before_the_first_game(self):
        p = Player()
        self.assertIsNone(AP.pick(p.guest_id, T0))
        game(p.guest_id, 1)                               # one loss: no moment reached yet
        self.assertIsNone(AP.pick(p.guest_id, T0))

    def test_moments_once_every_three_days(self):
        p = Player()
        for n in range(3):
            game(p.guest_id, n)
        self.assertEqual(AP.pick(p.guest_id, T0), "games3")
        self.assertIsNone(AP.pick(p.guest_id, T0 + timedelta(hours=1)))       # not again so soon
        game(p.guest_id, 3, "W", feats={"chk": 1, "haya": 0, "berm": 0})       # level 2, first win, first Chkobba
        self.assertIsNone(AP.pick(p.guest_id, T0 + timedelta(days=2, hours=23)))
        seen = [AP.pick(p.guest_id, T0 + timedelta(days=3 * k)) for k in (1, 2, 3, 4, 5)]
        # Each moment once; 160 XP is Level 3: then the loss reminder.
        self.assertEqual(seen, ["level2", "first_win", "first_chkobba", "reminder_level3", None])

    def test_three_not_nows_end_it(self):
        p = Player()
        game(p.guest_id, 1, "W", feats={"chk": 1, "haya": 0, "berm": 0})
        self.assertEqual(AP.pick(p.guest_id, T0), "level2")
        for _ in range(AP.MAX_DISMISSALS):
            AP.dismiss(p.guest_id, "level2")
        self.assertIsNone(AP.pick(p.guest_id, T0 + timedelta(days=30)))

    def test_not_when_saved(self):
        p = Player()
        for n in range(3):
            game(p.guest_id, n)
        save(p)
        self.assertTrue(accounts.is_saved(p.guest_id))
        self.assertIsNone(AP.pick(p.guest_id, T0))


class InAppTests(WebTestCase):
    UAS = {
        "facebook": "Mozilla/5.0 (Linux; Android 14; SM-A546B) AppleWebKit/537.36 Chrome/131.0 Mobile "
                    "Safari/537.36 [FB_IAB/FB4A;FBAV/489.0.0.53.81;]",
        "messenger": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 "
                     "[FBAN/MessengerForiOS;FBAV/485.0.0;FBBV/650000000;FBDV/iPhone15,2]",
        "instagram": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 "
                     "Instagram 357.0.0.25.101 (iPhone15,2; iOS 18_1; fr_FR)",
        "whatsapp": "WhatsApp/2.24.25.78 A",
    }

    def test_detection(self):
        for name, ua in self.UAS.items():
            self.assertEqual(AP.in_app_browser(ua), name, ua)
        android_messenger = self.UAS["facebook"].replace("FB_IAB/FB4A", "FB_IAB/MESSENGER")
        self.assertEqual(AP.in_app_browser(android_messenger), "messenger")
        for ua in (None, "", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
                   "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 Version/18.1 "
                   "Mobile/15E148 Safari/604.1"):
            self.assertIsNone(AP.in_app_browser(ua))

    def test_google_disabled_inside_instagram(self):
        p = Player()
        with mock.patch.dict("os.environ", {**GOOGLE_ENV, **FB_ENV}):
            html = p.http.get("/profile", headers={"User-Agent": self.UAS["instagram"]}).get_data(as_text=True)
            plain = p.http.get("/profile").get_data(as_text=True)
        self.assertIn("acct-inapp-note", html)
        self.assertIn("js-open-browser", html)
        self.assertIn("js-copy-link", html)
        self.assertRegex(html, r'class="acct-provider acct-google" disabled')
        self.assertIn('action="/auth/facebook/start"', html)                   # Facebook still works
        self.assertIn('data-action="create"', html)                            # and the recovery code
        self.assertNotIn("acct-inapp-note", plain)
        self.assertIn('action="/auth/google/start"', plain)


class HomeCardTests(WebTestCase):
    def test_card_on_home_page(self):
        p = Player()
        with mock.patch.dict("os.environ", GOOGLE_ENV):
            self.assertFalse(card(p.http.get("/").get_data(as_text=True)))     # never before the first game
            for n in range(3):
                game(p.guest_id, n)
            html = p.http.get("/").get_data(as_text=True)
            self.assertTrue(card(html))
            self.assertIn('data-moment="games3"', html)
            self.assertFalse(card(p.http.get("/").get_data(as_text=True)))     # once, then 3 days of quiet

    def test_no_card_without_a_provider(self):
        p = Player()
        for n in range(3):
            game(p.guest_id, n)
        with mock.patch.dict("os.environ", {k: "" for k in (*GOOGLE_ENV, *FB_ENV)}):
            self.assertFalse(card(p.http.get("/").get_data(as_text=True)))

    def test_not_now_and_numbers(self):
        p = Player()
        game(p.guest_id, 1, "W")
        before = AP.counts()
        with mock.patch.dict("os.environ", FB_ENV):
            self.assertIn('data-moment="level2"', p.http.get("/").get_data(as_text=True))
        r = p.post("/api/account/prompt", action="dismiss", moment="level2").get_json()
        self.assertEqual(r["dismissed"], 1)
        self.assertEqual(p.http.post("/api/account/prompt", json={"action": "dismiss"}).status_code, 403)  # CSRF
        after = AP.counts()
        self.assertEqual(after["prompt_shown"].get("level2", 0), before["prompt_shown"].get("level2", 0) + 1)
        self.assertEqual(after["prompt_dismissed"].get("level2", 0),
                         before["prompt_dismissed"].get("level2", 0) + 1)

    def test_linked_counted_by_moment(self):
        before = AP.counts()["linked"]
        p = Player()
        with fake_google() as fg:
            sign_in(p, fg, next_path="/", moment="games3")
        save(Player())                                                         # no moment: Other
        q = Player()
        q.post("/api/account/recovery", action="create", moment="friend")
        r = Player()
        r.post("/api/account/recovery", action="create", moment="<script>")   # unknown: Other
        after = AP.counts()["linked"]
        self.assertEqual(after.get("games3", 0), before.get("games3", 0) + 1)
        self.assertEqual(after.get("friend", 0), before.get("friend", 0) + 1)
        self.assertEqual(after.get("other", 0), before.get("other", 0) + 2)
        self.assertNotIn("<script>", after)


class FriendGateTests(WebTestCase):
    def test_adding_a_friend_needs_a_saved_account(self):
        a, b = Player(), Player()
        r = a.post("/api/friends/add", guest_id=b.guest_id)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.get_json(), {"error": "account_required", "moment": "friend"})
        save(a)
        self.assertTrue(a.post("/api/friends/add", guest_id=b.guest_id).get_json()["ok"])
        req = b.http.get("/api/friends/requests").get_json()["requests"][0]["request_id"]
        r = b.post("/api/friends/respond", request_id=req, accept=True)
        self.assertEqual(r.status_code, 403)                                    # accepting adds a friend too
        self.assertEqual(r.get_json()["error"], "account_required")
        self.assertTrue(b.post("/api/friends/respond", request_id=req, accept=False).get_json()["ok"])  # declining is fine

    def test_save_dialog_on_friends_page(self):
        p = Player()
        html = p.http.get("/friends").get_data(as_text=True)
        self.assertIn('id="save-dialog"', html)
        self.assertIn('data-moment="friend"', html)
        save(p)
        self.assertNotIn('id="save-dialog"', p.http.get("/friends").get_data(as_text=True))


class AdminNumbersTests(AdminTestCase):
    def test_dashboard_panel(self):
        AP.record("prompt_shown", "games3")
        AP.record("linked", "profile")
        html = self.signed_in().get("/admin/").get_data(as_text=True)
        self.assertIn('id="account-saves"', html)
        self.assertIn("After 3 games", html)
        self.assertIn("Profile", html)


class NoProviderTests(WebTestCase):
    """Neither Google nor Facebook configured: the recovery code alone saves
    the progress, so friends (and later the leaderboard) are never blocked."""
    OFF = {k: "" for k in (*GOOGLE_ENV, *FB_ENV)}

    def test_a_recovery_code_alone_is_a_saved_account(self):
        with mock.patch.dict("os.environ", self.OFF):
            a, b = Player(), Player()
            self.assertEqual(a.post("/api/friends/add", guest_id=b.guest_id).status_code, 403)
            html = a.http.get("/friends").get_data(as_text=True)
            dialog = html[html.index('id="save-dialog"'):html.index("</dialog>", html.index('id="save-dialog"'))]
            self.assertNotIn("/auth/google/start", dialog)
            self.assertNotIn("/auth/facebook/start", dialog)
            self.assertNotIn("acct-or", dialog)                              # no "or" before a lone option
            self.assertRegex(dialog, r'lobby-btn-primary acct-recovery-btn js-recovery" id="save-with-code"')
            self.assertIn("A recovery code saves your progress too", dialog)
            self.assertEqual(a.post("/api/account/recovery", action="create", moment="friend").status_code, 200)
            self.assertTrue(accounts.is_saved(a.guest_id))
            self.assertNotIn('id="save-dialog"', a.http.get("/friends").get_data(as_text=True))
            self.assertTrue(a.post("/api/friends/add", guest_id=b.guest_id).get_json()["ok"])
            b.post("/api/account/recovery", action="create")
            req = b.http.get("/api/friends/requests").get_json()["requests"][0]["request_id"]
            self.assertTrue(b.post("/api/friends/respond", request_id=req, accept=True).get_json()["ok"])
            from ui.accounts import account_required
            with app.test_request_context():
                self.assertIsNone(account_required(a.guest_id, "leaderboard"))

    def test_with_providers_the_code_is_still_offered(self):
        with mock.patch.dict("os.environ", {**GOOGLE_ENV, **FB_ENV}):
            html = Player().http.get("/friends").get_data(as_text=True)
        dialog = html[html.index('id="save-dialog"'):html.index("</dialog>", html.index('id="save-dialog"'))]
        self.assertIn("/auth/google/start", dialog)
        self.assertIn('id="save-with-code"', dialog)
        self.assertIn("acct-or", dialog)
