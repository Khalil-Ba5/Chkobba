"""Save prompts, follow-up: the reward for saving (+100 XP and the "Founder"
frame, once per account, also after a merge), the results-screen card, the
loss reminder, the "not saved" dot, the button order and the numbers."""
from __future__ import annotations

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from tests.oauth_helpers import fake_google, sign_in
from models.db import get_connection
from services import accounts, stats


def game(gid, n, result="L", feats=None):
    stats.record_game(gid, match_key=f"{gid}-s{n}", mode="solo", category="bot", opponents=["Brahim"],
                      my_score=11 if result == "W" else 4, opp_score=4 if result == "W" else 11,
                      result=result, feats=feats)


def founder_rows(gid) -> int:
    conn = get_connection()
    try:
        return int(conn.execute("SELECT COUNT(*) FROM player_goals WHERE guest_id = ? AND goal = 'founder'",
                                (gid,)).fetchone()[0])
    finally:
        conn.close()


class RewardTests(WebTestCase):
    def test_first_save_with_a_code_gives_100_xp_and_the_frame_once(self):
        p = Player()
        game(p.guest_id, 1)
        before = stats.summary(p.guest_id)
        self.assertFalse(before["founder"])
        d = p.post("/api/account/recovery", action="create").get_json()
        self.assertTrue(d["ok"])
        self.assertTrue(d["reward"])
        after = stats.summary(p.guest_id)
        self.assertEqual(after["xp"], before["xp"] + stats.REWARD_XP)
        self.assertTrue(after["founder"])
        self.assertIn("founder", after["badges"])
        # A new code, then a second method: no second reward.
        d = p.post("/api/account/recovery", action="renew", confirm=True).get_json()
        self.assertFalse(d["reward"])
        self.assertEqual(accounts.link(p.guest_id, "google", "g-reward-1", None), "linked")
        self.assertEqual(stats.summary(p.guest_id)["xp"], after["xp"])
        self.assertEqual(founder_rows(p.guest_id), 1)

    def test_first_save_with_google_and_the_message_on_the_next_page(self):
        p = Player()
        with fake_google() as fg:
            r = sign_in(p, fg)
        self.assertEqual(r.headers["Location"], "/profile?account=linked#account")
        self.assertTrue(stats.summary(p.guest_id)["founder"])
        html = p.http.get("/profile").get_data(as_text=True)
        self.assertIn('id="acct-reward-new"', html)                  # the toast, once
        self.assertIn("has-frame-founder", html)                     # top bar and profile
        self.assertNotIn('id="acct-reward-new"', p.http.get("/profile").get_data(as_text=True))

    def test_not_again_after_a_merge(self):
        a, b = Player(), Player()
        accounts.link(a.guest_id, "google", "g-merge-a", None)
        accounts.link(b.guest_id, "facebook", "fb-merge-b", None)
        game(a.guest_id, 1, "W")
        game(b.guest_id, 2, "W")
        accounts.merge(b.guest_id, a.guest_id)                       # both had the reward: one stays
        self.assertEqual(founder_rows(a.guest_id), 1)
        self.assertEqual(founder_rows(b.guest_id), 0)
        st = stats.summary(a.guest_id)
        self.assertEqual(st["xp"], 2 * 10 + 2 * 20 + stats.GOAL_XP + stats.REWARD_XP)   # 2 wins, first win, reward once

    def test_a_guest_merged_into_a_saved_account_brings_no_reward(self):
        saved, guest = Player(), Player()
        accounts.link(saved.guest_id, "google", "g-merge-c", None)
        game(guest.guest_id, 1)
        xp = stats.summary(saved.guest_id)["xp"]
        accounts.merge(guest.guest_id, saved.guest_id)
        self.assertEqual(stats.summary(saved.guest_id)["xp"], xp + 10)  # the guest's game only
        self.assertEqual(founder_rows(saved.guest_id), 1)

    def test_levels_for_counts_the_reward(self):
        p = Player()
        accounts.link(p.guest_id, "google", "g-level", None)          # 100 XP, no game yet
        self.assertEqual(stats.levels_for([p.guest_id])[p.guest_id], stats.level(0, 0, 0, True)["level"])
        self.assertEqual(stats.level(0, 0, 0, True)["level"], 3)       # 100 XP is Level 3

    def test_migration_gives_it_to_accounts_saved_before(self):
        from models.migrations import _m0021_founder
        p = Player()
        accounts.link(p.guest_id, "google", "g-old", None)
        conn = get_connection()
        try:
            conn.execute("DELETE FROM player_goals WHERE guest_id = ? AND goal = 'founder'", (p.guest_id,))
            conn.commit()
            _m0021_founder(conn.cursor())
            _m0021_founder(conn.cursor())                              # twice: still one
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(founder_rows(p.guest_id), 1)
        guest = Player()
        self.assertEqual(founder_rows(guest.guest_id), 0)              # not saved: nothing

    def test_shown_in_the_save_prompts(self):
        p = Player()
        html = p.http.get("/profile").get_data(as_text=True)
        self.assertIn("Save your progress and get +100 XP and the Founder frame.", html)


class ResultsCardTests(WebTestCase):
    """The card on the results screen: after a win or a Chkobba, same counters as the home card."""

    def ask(self, p):
        from unittest import mock
        from tests.oauth_helpers import GOOGLE_ENV
        with mock.patch.dict("os.environ", GOOGLE_ENV):
            return p.post("/api/account/results-prompt").get_json()

    def test_after_a_win_then_not_again_for_3_days_anywhere(self):
        from datetime import datetime, timedelta, timezone
        from services import account_prompts as AP
        p = Player()
        game(p.guest_id, 1, "W")
        d = self.ask(p)
        self.assertIn('id="acct-results"', d["html"])
        self.assertIn("You won!", d["html"])
        self.assertIn("+100 XP and the Founder frame", d["html"])
        self.assertIn('href="/profile?save=results#account"', d["html"])     # the recovery code
        self.assertIsNone(self.ask(p)["html"])                               # once every 3 days...
        now = datetime.now(timezone.utc)
        self.assertIsNone(AP.pick(p.guest_id, now + timedelta(days=2)))      # ...the home card too
        self.assertEqual(AP.pick(p.guest_id, now + timedelta(days=3, minutes=1)), "level2")  # a win is 80 XP

    def test_after_a_chkobba_in_a_loss(self):
        p = Player()
        game(p.guest_id, 1, "L", feats={"chk": 1, "haya": 0, "berm": 0})
        self.assertIn("Nice Chkobba!", self.ask(p)["html"])

    def test_never_after_a_loss_without_chkobba(self):
        p = Player()
        game(p.guest_id, 1, "W")
        game(p.guest_id, 2, "L")                                           # the latest game is a loss
        self.assertIsNone(self.ask(p)["html"])

    def test_not_for_an_old_game_a_saved_player_or_without_providers(self):
        from datetime import datetime, timedelta, timezone
        from services import account_prompts as AP
        p = Player()
        game(p.guest_id, 1, "W")
        self.assertIsNone(AP.pick_results(p.guest_id, datetime.now(timezone.utc) + timedelta(minutes=16)))
        self.assertIsNone(p.post("/api/account/results-prompt").get_json()["html"])   # no Google / Facebook
        q = Player()
        game(q.guest_id, 1, "W")
        accounts.link(q.guest_id, "google", "g-results", None)
        self.assertIsNone(self.ask(q)["html"])

    def test_home_card_shown_first_blocks_the_results_card(self):
        from services import account_prompts as AP
        p = Player()
        for n in range(3):
            game(p.guest_id, n)
        self.assertEqual(AP.pick(p.guest_id), "games3")                      # home card today
        game(p.guest_id, 9, "W")
        self.assertIsNone(self.ask(p)["html"])

    def test_not_now_counts_with_the_home_cards(self):
        from datetime import datetime, timedelta, timezone
        from services import account_prompts as AP
        before = AP.counts()["prompt_dismissed"].get("results", 0)
        p = Player()
        for _ in range(AP.MAX_DISMISSALS - 1):
            AP.dismiss(p.guest_id, "games3")
        game(p.guest_id, 1, "W")
        self.ask(p)
        p.post("/api/account/prompt", action="dismiss", moment="results")    # the third "Not now"
        self.assertIsNone(AP.pick(p.guest_id, datetime.now(timezone.utc) + timedelta(days=30)))
        self.assertEqual(AP.counts()["prompt_dismissed"].get("results", 0), before + 1)

    def test_the_game_pages_have_the_slot(self):
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent / "ui"
        for page, slot in (("play.html", 'id="mo-save"'), ("index.html", 'id="mo-save"'), ("team.html", 'id="tmo-save"'),
                           ("team_online.html", 'id="tmo-save"')):
            text = (root / "templates" / page).read_text(encoding="utf-8")
            self.assertIn(slot, text, page)
            self.assertIn("js/save-card.js", text, page)
        self.assertIn("ChkSaveCard.show(el('tmo-save'))", (root / "static/js/team-table.js").read_text(encoding="utf-8"))


class LossReminderTests(WebTestCase):
    """The home card's loss reminder: Level 3, 10 finished games, 3 days in a row."""

    def set_days(self, gid, days_ago):
        from datetime import datetime, timedelta, timezone
        conn = get_connection()
        try:
            ids = [r[0] for r in conn.execute("SELECT id FROM player_matches WHERE guest_id = ? ORDER BY id", (gid,))]
            for i, ago in zip(ids, days_ago):
                at = (datetime.now(timezone.utc) - timedelta(days=ago)).isoformat()
                conn.execute("UPDATE player_matches SET ended_at = ? WHERE id = ?", (at, i))
            conn.commit()
        finally:
            conn.close()

    def seen(self, gid):
        """Every home moment shown, 3 days apart, until none is left."""
        from datetime import datetime, timedelta, timezone
        from services import account_prompts as AP
        now, out = datetime.now(timezone.utc), []
        for k in range(12):
            m = AP.pick(gid, now + timedelta(days=3 * k, minutes=1))
            if m is None:
                break
            out.append(m)
        return out

    def test_ten_games(self):
        p = Player()
        for n in range(10):
            game(p.guest_id, n)
        self.assertEqual(self.seen(p.guest_id), ["games3", "level2", "reminder_level3", "reminder_games10"])

    def test_daily_streak(self):
        from datetime import datetime, timezone
        from services import account_prompts as AP
        p = Player()
        for n in range(3):
            game(p.guest_id, n)
        today = datetime.now(timezone.utc).date()
        self.set_days(p.guest_id, [2, 1, 0])
        self.assertEqual(AP.daily_streak(p.guest_id, today), 3)
        self.set_days(p.guest_id, [3, 2, 1])                                  # ends yesterday: still on
        self.assertEqual(AP.daily_streak(p.guest_id, today), 3)
        self.set_days(p.guest_id, [4, 2, 1])                                  # a gap
        self.assertEqual(AP.daily_streak(p.guest_id, today), 2)
        self.set_days(p.guest_id, [2, 1, 0])
        self.assertIn("reminder_streak3", AP.reached(p.guest_id))

    def test_home_card_text_with_the_number_of_games(self):
        from unittest import mock
        from tests.oauth_helpers import GOOGLE_ENV
        from services import account_prompts as AP
        p = Player()
        for n in range(10):
            game(p.guest_id, n)
        AP._set(p.guest_id, {AP._K_SHOWN: "games3,level2,reminder_level3"})   # the earlier moments were shown
        with mock.patch.dict("os.environ", GOOGLE_ENV):
            html = p.http.get("/").get_data(as_text=True)
        self.assertIn('data-moment="reminder_games10"', html)
        self.assertIn("Your 10 games are only saved in this browser.", html)
        self.assertIn("+100 XP and the Founder frame", html)

    def test_never_for_a_saved_player(self):
        p = Player()
        for n in range(10):
            game(p.guest_id, n)
        accounts.link(p.guest_id, "google", "g-reminder", None)
        self.assertEqual(self.seen(p.guest_id), [])


class StatusTests(WebTestCase):
    """The dot on the top bar's avatar and "Not saved" on the profile."""

    def test_dot_after_a_finished_game_until_saved(self):
        p = Player()
        self.assertNotIn("has-unsaved-dot", p.http.get("/profile").get_data(as_text=True))   # no game yet
        game(p.guest_id, 1)
        html = p.http.get("/profile").get_data(as_text=True)
        self.assertIn("has-unsaved-dot", html)
        self.assertIn("· Progress not saved", html)                            # in the menu's label
        accounts.link(p.guest_id, "google", "g-dot", None)
        html = p.http.get("/profile").get_data(as_text=True)
        self.assertNotIn("has-unsaved-dot", html)
        self.assertIn("has-frame-founder", html)

    def test_profile_says_not_saved_with_the_button(self):
        p = Player()
        html = p.http.get("/profile").get_data(as_text=True)
        self.assertIn('id="pf-unsaved"', html)
        self.assertIn(">Not saved<", html)
        self.assertIn('class="lobby-btn lobby-btn-primary js-open-save" data-moment="profile"', html)
        self.assertIn('id="save-dialog"', html)                                # what the button opens
        p.post("/api/account/recovery", action="create")
        self.assertNotIn('id="pf-unsaved"', p.http.get("/profile").get_data(as_text=True))

    def test_in_french_and_arabic(self):
        p = Player()
        game(p.guest_id, 1)
        fr = p.http.get("/profile", headers={"Accept-Language": "fr"}).get_data(as_text=True)
        self.assertIn("Progression non sauvegardée", fr)
        p.http.set_cookie("chk_lang", "ar-TN")
        ar = p.http.get("/profile").get_data(as_text=True)
        self.assertIn("موش مسجّل", ar)


class ButtonOrderTests(WebTestCase):
    """Google, Facebook, then the recovery code; Facebook first inside its own apps."""
    FB_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 [FBAN/FBIOS;FBAV/440.0]"
    IG_UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Instagram 300.0.0.0 Android"
    MSG_UA = "Mozilla/5.0 (iPhone) AppleWebKit/605.1.15 [FBAN/MessengerForiOS;FBAV/440.0]"
    WA_UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 WhatsApp/2.24"
    PHONE_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile Safari/604.1"

    def test_the_rule(self):
        from services.account_prompts import button_order
        both = ["facebook", "google"]
        self.assertEqual(button_order(both, None), ["google", "facebook"])
        for app_name in ("facebook", "messenger", "instagram"):
            self.assertEqual(button_order(both, app_name), ["facebook", "google"], app_name)
        self.assertEqual(button_order(both, "whatsapp"), ["google", "facebook"])
        self.assertEqual(button_order(["google"], "facebook"), ["google"])

    def order_on_profile(self, ua):
        from unittest import mock
        from tests.oauth_helpers import FB_ENV, GOOGLE_ENV
        p = Player()
        with mock.patch.dict("os.environ", {**GOOGLE_ENV, **FB_ENV}):
            html = p.http.get("/profile", headers={"User-Agent": ua}).get_data(as_text=True)
        dialog = html.split('id="save-dialog"')[1].split("</dialog>")[0]
        return [dialog.find(x) for x in ('data-provider="google"', 'class="acct-provider acct-google"',
                                         'data-provider="facebook"', 'id="save-with-code"')]

    def test_everywhere_else_google_facebook_then_the_code(self):
        for ua in (self.PHONE_UA, self.WA_UA):
            g, g_off, fb, code = self.order_on_profile(ua)
            g = g if g >= 0 else g_off                                         # WhatsApp: Google greyed out
            self.assertTrue(0 <= g < fb < code, ua)

    def test_facebook_first_in_its_apps(self):
        for ua in (self.FB_UA, self.IG_UA, self.MSG_UA):
            g, g_off, fb, code = self.order_on_profile(ua)
            g = g if g >= 0 else g_off
            self.assertTrue(0 <= fb < g < code, ua)

    def test_home_card_has_the_code_last(self):
        from unittest import mock
        from tests.oauth_helpers import FB_ENV, GOOGLE_ENV
        p = Player()
        for n in range(3):
            game(p.guest_id, n)
        with mock.patch.dict("os.environ", {**GOOGLE_ENV, **FB_ENV}):
            html = p.http.get("/", headers={"User-Agent": self.PHONE_UA}).get_data(as_text=True)
        card = html.split('id="acct-prompt"')[1].split("</section>")[0]
        g, fb = card.find('data-provider="google"'), card.find('data-provider="facebook"')
        code = card.find('data-action="create"')
        self.assertTrue(0 <= g < fb < code)


from tests.admin_helpers import AdminTestCase  # noqa: E402


class MetricsTests(AdminTestCase):
    """Admin → "Saving progress": shown / Not now / saved per moment, the new ones included."""

    def test_new_moments_are_counted_end_to_end(self):
        from unittest import mock
        from tests.oauth_helpers import GOOGLE_ENV
        from services import account_prompts as AP
        def snap():
            c = AP.counts()
            return {(e, m): c[e].get(m, 0) for e in AP.EVENTS for m in ("results", "reminder_games10")}
        before = snap()
        rows_before = {r["moment"]: r for r in AP.table()}
        p = Player()
        game(p.guest_id, 1, "W")
        with mock.patch.dict("os.environ", GOOGLE_ENV):
            self.assertTrue(p.post("/api/account/results-prompt").get_json()["html"])     # shown
        p.post("/api/account/prompt", action="dismiss", moment="results")                 # Not now
        q = Player()
        q.post("/api/account/recovery", action="create", moment="reminder_games10")        # saved from the reminder
        q2 = Player()
        q2.post("/api/account/recovery", action="create", moment="results")                # saved from the results card
        after = snap()
        delta = {k: after[k] - before[k] for k in after}
        self.assertEqual((delta[("prompt_shown", "results")], delta[("prompt_dismissed", "results")],
                          delta[("linked", "results")]), (1, 1, 1))
        self.assertEqual(delta[("linked", "reminder_games10")], 1)
        rows = {r["moment"]: r for r in AP.table()}
        res, rem = "Results screen (win or Chkobba)", "Loss reminder: 10 games"
        self.assertEqual(rows[res]["linked"] - rows_before[res]["linked"], 1)
        self.assertEqual(rows[rem]["linked"] - rows_before[rem]["linked"], 1)
        self.assertIn("Loss reminder: 3-day streak", rows)                                 # listed at 0 too

    def test_dashboard_panel_lists_every_card_moment(self):
        html = self.signed_in().get("/admin/").get_data(as_text=True)
        panel = html.split('id="account-saves"')[1].split("</section>")[0]
        for label in ("After 3 games", "Level 2", "First win", "First Chkobba", "Results screen (win or Chkobba)",
                      "Loss reminder: Level 3", "Loss reminder: 10 games", "Loss reminder: 3-day streak", "Total"):
            self.assertIn(label, panel)

    def test_google_save_from_the_results_card_counts_there(self):
        from services import account_prompts as AP
        before = AP.counts()["linked"].get("results", 0)
        p = Player()
        with fake_google() as fg:
            sign_in(p, fg, moment="results")
        self.assertEqual(AP.counts()["linked"].get("results", 0), before + 1)


class BenefitsTests(WebTestCase):
    """small-fixes-2: every save prompt lists the three true benefits (no weekly leaderboard: it does not exist yet) above its buttons, then the +100 XP line."""
    BENEFITS = ("Play on your phone and your computer", "Find your friends", "Never lose your progress")

    def check(self, part, first_button):
        self.assertEqual(part.count("<li><svg"), 3)
        self.assertNotIn("weekly", part.lower())
        last = -1
        for text in self.BENEFITS + ("+100 XP and the Founder frame",):
            at = part.find(text)
            self.assertGreater(at, last, text)
            last = at
        self.assertLess(last, part.find(first_button))                  # above the buttons

    def test_the_sheet_the_home_card_and_the_results_card(self):
        from unittest import mock
        from tests.oauth_helpers import GOOGLE_ENV
        p = Player()
        for n in range(3):
            game(p.guest_id, n)
        with mock.patch.dict("os.environ", GOOGLE_ENV):
            html = p.http.get("/profile").get_data(as_text=True)
            self.check(html.split('id="save-dialog"')[1].split("</dialog>")[0], 'data-provider="google"')
            html = p.http.get("/").get_data(as_text=True)
            self.check(html.split('id="acct-prompt"')[1].split("</section>")[0], 'data-provider="google"')
        q = Player()                                                    # p's home card counts as shown today
        game(q.guest_id, 1, "W")
        self.check(ResultsCardTests.ask(self, q)["html"], 'data-provider="google"')

    def test_french_and_derja(self):
        p = Player()
        p.post("/api/profile/locale", locale="fr")
        html = p.http.get("/profile").get_data(as_text=True)
        self.assertIn("Ne perds jamais ta progression", html)
        self.assertNotIn("Entre au classement de la semaine", html)   # the benefit line: with the tab (retention part 5)
        p.post("/api/profile/locale", locale="ar-TN")
        self.assertIn("عمرك ما تضيّع التقدّم متاعك", p.http.get("/profile").get_data(as_text=True))
