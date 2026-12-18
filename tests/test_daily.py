"""The daily reward (services/daily.py): one claim per Tunis day, the 7-day
XP cycle, the streak and its weekly grace day, idempotent claims."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from tests.test_web import Player, WebTestCase, app  # noqa: F401  (sets up the test DB)
from services import daily, weeks
from models.db import get_connection

D = date(2026, 12, 7)        # a Monday


def days(*offsets):
    return [D + timedelta(days=o) for o in offsets]


def at(y, m, d, hh=12, mm=0):
    """A UTC instant."""
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc)


class WalkTests(WebTestCase):
    def test_days_in_a_row(self):
        w = daily.walk(days(0, 1, 2, 3))
        self.assertEqual((w["streak"], w["best"]), (4, 4))

    def test_one_missed_day_a_week_is_forgiven(self):
        w = daily.walk(days(0, 1, 3, 4))           # Wednesday missed: the week's grace day
        self.assertEqual(w["streak"], 4)

    def test_second_missed_day_in_the_same_week_resets(self):
        w = daily.walk(days(0, 2, 4))              # Tuesday graced, Thursday missed too
        self.assertEqual((w["streak"], w["best"]), (1, 2))

    def test_grace_comes_back_next_week(self):
        w = daily.walk(days(0, 2, 3, 4, 5, 6, 7, 9))   # Tue (week 1) and Tue (week 2) missed
        self.assertEqual(w["streak"], 8)

    def test_two_missed_days_in_a_row_reset(self):
        w = daily.walk(days(0, 1, 2, 5))
        self.assertEqual((w["streak"], w["best"]), (1, 3))

    def test_cycle_restarts_after_day_7_and_xp_grows(self):
        self.assertEqual(daily.XP, (20, 30, 40, 50, 60, 80, 120))
        self.assertEqual([daily.cycle_day(n) for n in (1, 6, 7, 8, 14, 15)], [1, 6, 7, 1, 7, 1])

    def test_view_today(self):
        v = daily.view(days(0, 1), D + timedelta(days=2))
        self.assertTrue(v["can_claim"])
        self.assertEqual((v["streak"], v["day"], v["xp"]), (2, 3, 40))
        v = daily.view(days(0, 1, 2), D + timedelta(days=2))
        self.assertFalse(v["can_claim"])
        self.assertEqual((v["streak"], v["day"]), (3, 3))
        # A missed day with the grace available: the streak is still alive.
        v = daily.view(days(0, 1), D + timedelta(days=3))
        self.assertEqual((v["streak"], v["day"]), (2, 3))
        # Two missed days: back to day 1 (the best stays).
        v = daily.view(days(0, 1), D + timedelta(days=4))
        self.assertEqual((v["streak"], v["day"], v["best"]), (0, 1, 2))


class ClaimTests(WebTestCase):
    def claim_on(self, p, t):
        with mock.patch.object(weeks, "now", return_value=t):
            return p.post("/api/daily/claim").get_json()

    def test_one_claim_per_day_and_streak_across_days(self):
        p = Player()
        r = self.claim_on(p, at(2026, 12, 7, 9))
        self.assertTrue(r["ok"])
        self.assertEqual((r["already"], r["xp"], r["day"], r["streak"]), (False, 20, 1, 1))
        again = self.claim_on(p, at(2026, 12, 7, 20))
        self.assertTrue(again["already"])
        self.assertEqual(again["xp"], 0)
        r = self.claim_on(p, at(2026, 12, 8, 9))
        self.assertEqual((r["xp"], r["day"], r["streak"]), (30, 2, 2))
        conn = get_connection()
        try:
            n = conn.execute("SELECT COUNT(*), SUM(xp) FROM daily_claims WHERE guest_id = ?", (p.guest_id,)).fetchone()
        finally:
            conn.close()
        self.assertEqual((n[0], n[1]), (2, 50))

    def test_day_boundary_is_tunis_midnight(self):
        p = Player()
        # 23:30 UTC on the 7th is already 00:30 on the 8th in Tunis (UTC+1).
        self.claim_on(p, at(2026, 12, 7, 22, 30))   # 23:30 Tunis, the 7th
        r = self.claim_on(p, at(2026, 12, 7, 23, 30))
        self.assertFalse(r["already"])
        self.assertEqual(r["day"], 2)
        # Still the 8th in Tunis: no second claim.
        self.assertTrue(self.claim_on(p, at(2026, 12, 8, 22, 0))["already"])

    def test_device_clock_does_not_matter(self):
        p = Player()
        self.claim_on(p, at(2026, 12, 7, 9))
        # The request carries nothing about the day: whatever the phone says, the server decides.
        with mock.patch.object(weeks, "now", return_value=at(2026, 12, 7, 10)):
            r = p.http.post("/api/daily/claim", json={"_csrf_token": p.csrf, "day": "2026-12-25"},
                            headers={"Date": "Fri, 25 Dec 2026 10:00:00 GMT"}).get_json()
        self.assertTrue(r["already"])

    def test_csrf_required(self):
        p = Player()
        self.assertEqual(p.http.post("/api/daily/claim", json={}).status_code, 403)

    def test_day_7_unlocks_the_frame_and_the_cycle_restarts(self):
        p = Player()
        for i in range(7):
            r = self.claim_on(p, at(2026, 12, 7 + i, 9))
        self.assertEqual((r["day"], r["xp"], r["frame_new"]), (7, 120, True))
        r = self.claim_on(p, at(2026, 12, 14, 9))
        self.assertEqual((r["day"], r["xp"], r["streak"], r["frame_new"]), (1, 20, 8, False))
        from services.stats import summary
        self.assertIn(daily.FRAME, summary(p.guest_id)["badges"])
        self.assertNotIn("founder", summary(p.guest_id)["badges"])

    def test_xp_joins_the_level(self):
        from services.stats import summary
        p = Player()
        before = summary(p.guest_id)["xp"]
        self.claim_on(p, at(2026, 12, 7, 9))
        s = summary(p.guest_id)
        self.assertEqual(s["daily_xp"], 20)
        self.assertEqual(s["xp"], before + 20)

    def test_merge_joins_the_days(self):
        from services import accounts
        a, b = Player(), Player()
        self.claim_on(a, at(2026, 12, 7, 9))
        self.claim_on(b, at(2026, 12, 7, 10))
        self.claim_on(b, at(2026, 12, 8, 9))
        accounts.merge(a.guest_id, b.guest_id)
        with mock.patch.object(weeks, "now", return_value=at(2026, 12, 8, 12)):
            st = daily.state(b.guest_id)
            self.assertEqual(daily.state(a.guest_id)["best"], 0)
        self.assertEqual((st["streak"], st["claimed"]), (2, True))


class DailyUiTests(WebTestCase):
    def home(self, p):
        p.post("/api/first_visit/dismiss")
        return p.http.get("/").get_data(as_text=True)

    def test_chip_popup_and_goals_card(self):
        p = Player()
        p.post("/api/profile/name", name="Daily")
        html = self.home(p)
        self.assertRegex(html, r'data-slot="daily-reward">\s*<a href="/goals#daily" class="daily-chip is-ready')
        self.assertIn('id="daily-pop"', html)
        self.assertIn("data-daily-claim", html)
        goals = p.http.get("/goals").get_data(as_text=True)
        self.assertIn('id="daily"', goals)
        self.assertEqual(len(re.findall(r'class="daily-step', goals)), 7)
        p.post("/api/daily/claim")
        html = self.home(p)
        self.assertNotIn('id="daily-pop"', html)
        self.assertNotRegex(html, r'class="daily-chip is-ready')

    def test_no_popup_on_the_first_visit_screen(self):
        c = app.test_client()
        html = c.get("/").get_data(as_text=True)
        self.assertIn('id="first-visit"', html)
        self.assertNotIn('id="daily-pop"', html)

    def test_profile_shows_streaks(self):
        p = Player()
        html = p.http.get("/profile").get_data(as_text=True)
        self.assertIn("uic-streak", html)


class GiftTrackTests(WebTestCase):
    """The track on the Goals page: ticks, today's glow, dimmed days to come, day 7 with the mint frame."""

    def claim_days(self, p, n):
        for i in range(n):
            with mock.patch.object(weeks, "now", return_value=at(2026, 12, 7 + i, 9)):
                p.post("/api/daily/claim")

    def goals(self, p, day):
        with mock.patch.object(weeks, "now", return_value=at(2026, 12, day, 10)):
            return p.http.get("/goals").get_data(as_text=True)

    def test_claimed_days_today_and_days_to_come(self):
        p = Player()
        self.claim_days(p, 3)                                   # Dec 7, 8, 9 claimed
        html = self.goals(p, 10)                                # Dec 10: day 4 to claim
        track = re.search(r'<ol class="daily-track".*?</ol>', html, re.S).group(0)
        steps = re.findall(r'<li class="daily-step([^"]*)" data-n="(\d)"', track)
        self.assertEqual([(n, "is-done" in c, "is-next" in c) for c, n in steps],
                         [("1", True, False), ("2", True, False), ("3", True, False), ("4", False, True),
                          ("5", False, False), ("6", False, False), ("7", False, False)])
        self.assertEqual(track.count('class="daily-tick"'), 7)  # a tick in every tile; CSS shows it on claimed days only

    def test_day_seven_is_a_bigger_tile_with_the_mint_frame_preview(self):
        html = self.goals(Player(), 7)
        tile = re.search(r'<li class="daily-step daily-step-7[^"]*" data-n="7">(.*?)</li>', html, re.S).group(1)
        self.assertIn('class="daily-frame"', tile)
        self.assertIn('class="avatar-img"', tile)
        self.assertIn("Mint frame", tile)
        self.assertIn("+120", tile)
        css = open("ui/static/css/ux.css", encoding="utf-8").read()
        self.assertIn(".daily-step-7 { grid-column: 1 / -1;", css)           # wider than the six others
        self.assertIn("#6fe3b8", css)                                       # the mint ring

    def test_day_seven_done_is_ticked(self):
        p = Player()
        self.claim_days(p, 7)
        html = self.goals(p, 13)                                # Dec 13: day 7 was claimed today
        tile = re.search(r'<li class="daily-step daily-step-7([^"]*)" data-n="7">', html).group(1)
        self.assertIn("is-done", tile)

    def test_today_glows_only_when_motion_is_allowed_and_days_to_come_are_dimmed(self):
        css = open("ui/static/css/ux.css", encoding="utf-8").read()
        glow = css.index("@keyframes daily-glow")
        media = css.rindex("@media (prefers-reduced-motion: no-preference)", 0, glow)
        self.assertLess(css.index(".daily-step.is-next::after { animation:", media), glow)
        # no animation on today's tile outside that media query
        outside = css[:media] + css[css.index("}", glow) + 1:]
        self.assertNotIn("daily-glow", outside.replace("@keyframes daily-glow", ""))
        self.assertIn(".daily-step:not(.is-done):not(.is-next) { opacity: .5; }", css)
        # the glow is an opacity change, nothing heavier
        self.assertRegex(css[glow:glow + 80], r"@keyframes daily-glow \{ 50% \{ opacity: 1; \} \}")

    def test_every_claim_uses_the_full_screen_reward_moment(self):
        root = "ui/static/js/"
        daily_js = open(root + "daily.js", encoding="utf-8").read()
        missions_js = open(root + "missions.js", encoding="utf-8").read()
        self.assertIn("ChkReward.show", daily_js)
        self.assertEqual(missions_js.count("ChkReward.show"), 2)            # a mission and the chest
        self.assertNotIn("setTimeout(close, 1800)", daily_js)               # the inline "claimed" toast is gone
