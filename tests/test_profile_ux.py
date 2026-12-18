"""Profile UX (Part 6): bot games left before the end of the first round are
"Abandoned" (shown, never counted), the migration that recomputes old records,
one summary with a toggle, Chkobba stats, the level line, history dates and
tags, settings, and the player deleting their own account."""
from __future__ import annotations

import re
import sqlite3
import unittest
from datetime import date

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from models import migrations
from services import stats


def _rec(gid, n, result="L", *, category="bot", mode="solo", abandoned=False, scores=(5, 11),
         feats=None, forfeit_win=False):
    return stats.record_game(gid, match_key=f"p-{gid}-{n}", mode=mode, category=category,
                             opponents=["Bot"], my_score=scores[0], opp_score=scores[1], result=result,
                             abandoned=abandoned, forfeit_win=forfeit_win, feats=feats)


def _profile(p, **q):
    qs = "?" + "&".join(f"{k}={v}" for k, v in q.items()) if q else ""
    return p.http.get("/profile" + qs).get_data(as_text=True)


class UncountedRuleTests(unittest.TestCase):
    def test_rule(self):
        self.assertTrue(stats.is_uncounted("bot", True, 0, 0))
        self.assertTrue(stats.is_uncounted("bot", True, None, None))
        self.assertFalse(stats.is_uncounted("bot", True, 0, 1))        # a round was played
        self.assertFalse(stats.is_uncounted("bot", False, 0, 0))
        self.assertFalse(stats.is_uncounted("online", True, 0, 0))     # online forfeits stay losses


class AbandonedEarlyTests(WebTestCase):
    def test_shown_in_history_but_never_counted(self):
        p = Player()
        _rec(p.guest_id, 1, "W", scores=(11, 4), feats={"chk": 2, "haya": 1, "berm": 1})
        _rec(p.guest_id, 2, "L", abandoned=True, scores=(0, 0), feats={"chk": 1, "haya": 0, "berm": 0})
        st = stats.summary(p.guest_id)
        self.assertEqual((st["games"], st["wins"], st["losses"], st["win_rate"]), (1, 1, 0, 100))
        self.assertEqual((st["current_streak"], st["best_streak"]), (1, 1))      # not broken by it
        self.assertEqual(stats.finished_games(p.guest_id), 1)
        self.assertEqual(stats.feats_summary(p.guest_id)["chkobbas"], 2)
        hist = stats.history(p.guest_id, include_hidden=True)
        self.assertEqual([h["uncounted"] for h in hist], [True, False])
        self.assertEqual(len(stats.history(p.guest_id)), 1)              # the empty one is not listed
        self.assertNotIn('class="res res-A"', _profile(p))

    def test_goals_not_ticked_by_an_abandoned_game(self):
        p = Player()
        _rec(p.guest_id, 1, "L", abandoned=True, scores=(0, 0), feats={"chk": 1, "haya": 1, "berm": 0})
        self.assertEqual(stats.goals(p.guest_id), {"win": False, "chkobba": False, "haya": False})

    def test_online_forfeit_stays_a_loss(self):
        p = Player()
        _rec(p.guest_id, 1, "L", category="online", mode="1v1", abandoned=True, scores=(0, 0))
        self.assertEqual(stats.summary(p.guest_id)["online"]["losses"], 1)

    def test_left_after_a_round_is_still_a_loss(self):
        p = Player()
        _rec(p.guest_id, 1, "L", abandoned=True, scores=(0, 2))
        self.assertEqual(stats.summary(p.guest_id)["bot"]["losses"], 1)


class MigrationTests(unittest.TestCase):
    """0015 on a database holding old records: early-abandoned bot losses
    become uncounted, the totals are rebuilt, no row is removed."""

    def test_recomputes_existing_records(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        migrations._m0001_player_stats(cur)
        for mid, fn in migrations.MIGRATIONS[1:]:
            if mid < "0015":
                try:
                    fn(cur)
                except sqlite3.OperationalError:
                    pass                                    # tables of other features (not needed here)
        rows = [("W", 0, 11, 3, "2026-01-01"), ("L", 1, 0, 0, "2026-01-02"), ("W", 0, 11, 2, "2026-01-03"),
                ("L", 1, 0, 0, "2026-01-04")]
        for i, (res, ab, my, opp, at) in enumerate(rows):
            cur.execute("INSERT INTO player_matches (guest_id, match_key, mode, category, opponents, my_score, "
                        "opp_score, result, abandoned, forfeit_win, duration_s, ended_at) "
                        "VALUES ('g1', ?, 'solo', 'bot', '[]', ?, ?, ?, ?, 0, 60, ?)", (f"k{i}", my, opp, res, ab, at))
        cur.execute("INSERT INTO player_matches (guest_id, match_key, mode, category, opponents, my_score, "
                    "opp_score, result, abandoned, forfeit_win, duration_s, ended_at) "
                    "VALUES ('g1', 'on', '1v1', 'online', '[]', 0, 0, 'L', 1, 0, 60, '2026-01-05')")
        cur.execute("INSERT INTO player_stats (guest_id, category, games, wins, losses, draws, current_streak, "
                    "best_streak, updated_at) VALUES ('g1', 'bot', 4, 2, 2, 0, 0, 1, 'x')")
        migrations._m0015_early_abandon(cur)
        self.assertEqual(cur.execute("SELECT COUNT(*) FROM player_matches").fetchone()[0], 5)   # nothing deleted
        self.assertEqual(cur.execute("SELECT COUNT(*) FROM player_matches WHERE uncounted = 1").fetchone()[0], 2)
        r = dict(cur.execute("SELECT * FROM player_stats WHERE guest_id = 'g1' AND category = 'bot'").fetchone())
        self.assertEqual((r["games"], r["wins"], r["losses"], r["current_streak"], r["best_streak"]), (2, 2, 0, 2, 2))
        self.assertEqual(cur.execute("SELECT uncounted FROM player_matches WHERE match_key = 'on'").fetchone()[0], 0)

    def test_registered(self):
        self.assertIn("0015_early_abandon", [m for m, _ in migrations.MIGRATIONS])


class ProfilePageTests(WebTestCase):
    def test_one_stats_card_week_and_all_time(self):
        """retention: the week / all-time tiles are the only stats card (the old
        all / online / vs-computer summary is gone); its current streak lives on
        in the best-streak tile."""
        p = Player()
        _rec(p.guest_id, 1, "W", scores=(11, 3))
        _rec(p.guest_id, 2, "W", category="online", mode="1v1")
        html = _profile(p)
        self.assertNotIn("wr-bar", html)
        self.assertNotIn("profile-split", html)
        self.assertNotIn("data-sum=", html)
        self.assertNotIn('id="profile-summary"', html)
        games = re.search(r'<dd data-pkey="games"([^>]*)>', html).group(1)
        self.assertIn('data-all="2"', games)
        self.assertIn('data-all="100%"', re.search(r'<dd data-pkey="win_rate"([^>]*)>', html).group(1))
        self.assertIn('data-show-period="all" data-current-streak="2" hidden>Current: 2</small>', html)
        # Chkobbas and 7aya: once, in the tiles (not again in the Chkobba stats card).
        feats = html.split('class="panel profile-feats"')[1].split("</section>")[0]
        self.assertNotIn("uic-chkobba", feats)
        self.assertNotIn("uic-haya", feats)

    def test_chkobba_stats(self):
        p = Player()
        _rec(p.guest_id, 1, "W", scores=(11, 3), feats={"chk": 3, "haya": 1, "berm": 1})
        _rec(p.guest_id, 2, "L", feats={"chk": 1, "haya": 1, "berm": 0})
        f = stats.feats_summary(p.guest_id)
        self.assertEqual((f["chkobbas"], f["haya"], f["bermilas"], f["most_chkobbas"]), (4, 2, 1, 3))
        self.assertRegex(f["member_since"], r"^\d{4}-\d{2}-\d{2}$")
        html = _profile(p)
        for s in ("Chkobba stats", "7ayas captured", "Bermilas won", "Most Chkobbas in one game", "Member since"):
            self.assertIn(s, html)

    def test_level_line_uses_the_real_thresholds(self):
        p = Player()
        _rec(p.guest_id, 1, "L")                            # 10 XP; level 2 needs 25
        self.assertIn("10 / 25 XP to Level 2", _profile(p))
        lv = stats.level(3, 2)                              # 70 XP: level 2 (25), level 3 needs 100
        self.assertEqual((lv["level"], lv["xp"], lv["next_xp"]), (2, 70, 100))

    def test_history_dates_and_tags(self):
        today = date(2026, 12, 7)
        self.assertEqual(stats.day_label("2026-12-07T09:00:00+00:00", today), "today")
        self.assertEqual(stats.day_label("2026-12-06T23:59:00+00:00", today), "yesterday")
        self.assertEqual(stats.day_label("2026-12-01T10:00:00+00:00", today), "")
        self.assertEqual(stats.day_label(None, today), "")
        p = Player()
        _rec(p.guest_id, 1, "L", abandoned=True, scores=(2, 5))
        _rec(p.guest_id, 2, "W", category="online", mode="1v1", forfeit_win=True)
        html = _profile(p)
        self.assertIn(">Today<", html)
        self.assertIn('class="tag tag-left">You left<', html)
        self.assertIn('class="tag tag-forfeit">Opponent left<', html)
        self.assertIn("history-cards", html)                # phones: one card per game (ux.css)

    def test_settings_and_account(self):
        p = Player()
        html = p.http.get("/settings").get_data(as_text=True)
        for s in ('id="set-music"', 'id="set-effects"', 'id="set-lang"', 'id="set-score-help"',
                  'id="acct-status"', "Not saved yet", 'id="delete-account-btn"', 'id="delete-dialog"'):
            self.assertIn(s, html)
        self.assertRegex(html, r'id="set-score-help" role="switch" checked')
        p.post("/api/prefs", key="score_help", value="off")
        self.assertNotRegex(p.http.get("/settings").get_data(as_text=True), r'id="set-score-help" role="switch" checked')
        # The profile links to it (the gear) and no longer has the settings or the account.
        prof = _profile(p)
        self.assertIn('id="pf-settings-btn" href="/settings"', prof)
        for s in ('id="set-music"', 'id="acct-status"', 'id="delete-dialog"'):
            self.assertNotIn(s, prof)

    def test_ar_tn_profile_is_rtl(self):
        p = Player()
        p.post("/api/profile/locale", locale="ar-TN")
        html = _profile(p)
        self.assertIn('dir="rtl"', html)
        self.assertIn("إحصائيات الشكبّة", html)


class DeleteAccountTests(WebTestCase):
    def test_needs_the_typed_word(self):
        p = Player()
        r = p.post("/api/account/delete", confirm="delete")
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "confirm_delete"))
        r = p.post("/api/account/delete")
        self.assertEqual(r.status_code, 400)

    def test_deletes_personal_data_and_keeps_anonymous_results(self):
        p = Player()
        gid = p.guest_id
        _rec(gid, 1, "W", scores=(11, 2))
        r = p.post("/api/account/delete", confirm="DELETE")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertTrue(r.get_json()["ok"])
        from models.db import get_connection
        conn = get_connection()
        try:
            g = conn.execute("SELECT display_name, deleted_at FROM guests WHERE guest_id = ?", (gid,)).fetchone()
            kept = conn.execute("SELECT COUNT(*) FROM player_matches WHERE guest_id = ?", (gid,)).fetchone()[0]
            audit = conn.execute("SELECT admin, ip FROM admin_audit WHERE action = 'delete_account' "
                                 "AND target_id = ?", (gid,)).fetchone()
        finally:
            conn.close()
        self.assertIsNotNone(g["deleted_at"])
        self.assertNotEqual(g["display_name"], "")
        self.assertEqual(kept, 1)                           # results kept, anonymous
        self.assertEqual((audit["admin"], audit["ip"]), ("self", None))
        # The browser starts again as a new player.
        p.http.get("/profile")
        with p.http.session_transaction() as s:
            self.assertNotEqual(s.get("guest_id"), gid)


if __name__ == "__main__":
    unittest.main()


class SettingsPageTests(WebTestCase):
    """app-feel Part 1: Profile = who you are; Settings = how the app works;
    the full history on its own page."""

    def test_profile_has_the_last_five_games_and_see_all(self):
        p = Player()
        for n in range(7):
            _rec(p.guest_id, n, "W" if n % 2 else "L", scores=(11, n))
        html = _profile(p)
        body = html[html.index('id="history"'):html.index("</section>", html.index('id="history"'))]
        self.assertEqual(body.count("<tr"), 5 + 1)                      # five games and the header row
        self.assertIn('id="history-all" href="/history"', body)
        full = p.http.get("/history").get_data(as_text=True)
        self.assertEqual(full.count('class="res res-'), 7)
        self.assertIn('href="/history?filter=online"', full)            # the filter is kept there

    def test_no_see_all_without_games(self):
        self.assertNotIn('id="history-all"', _profile(Player()))

    def test_settings_has_everything_and_about(self):
        p = Player()
        html = p.http.get("/settings").get_data(as_text=True)
        for s in ('id="set-music"', 'id="set-music-volume"', 'id="set-effects"', 'id="set-effects-volume"', 'id="set-lang"', 'data-city-select', 'id="set-turn-vibrate"',
                  'id="set-turn-ticks"', 'id="set-score-help"', 'id="blocked-list"', 'id="acct-status"',
                  'id="acct-recovery"', "js-open-signin", 'id="delete-account-btn"', 'id="delete-dialog"',
                  'id="about"', 'href="/rules"', 'href="/impressum"', 'href="/privacy"',
                  'href="/terms"', 'href="mailto:', "data-feedback-open", 'id="app-version"',
                  'id="about-credits"', "SIL Open Font License", 'class="page-back" href="/profile"'):
            self.assertIn(s, html, s)
        self.assertIn('data-tab="profile" aria-current="page"', html)   # still the Profile tab

    def test_settings_in_french_and_arabic(self):
        p = Player()
        p.post("/api/profile/locale", locale="fr")
        html = p.http.get("/settings").get_data(as_text=True)
        self.assertIn("À propos", html)
        self.assertIn("Crédits open source", html)
        p.post("/api/profile/locale", locale="ar-TN")
        html = p.http.get("/settings").get_data(as_text=True)
        self.assertIn('dir="rtl"', html)
        self.assertIn("على شكبّة", html)

    def test_older_account_links_go_to_settings(self):
        p = Player()
        for q in ("signin=1", "account=linked", "save=results"):
            r = p.http.get("/profile?" + q)
            self.assertEqual(r.status_code, 302, q)
            self.assertEqual(r.headers["Location"], f"/settings?{q}#account", q)

    def test_desktop_menu_has_settings(self):
        html = Player().http.get("/").get_data(as_text=True)
        self.assertIn('href="/settings" class="hud-user-menu-item" id="hud-menu-settings"', html)


class PhoneFooterTests(WebTestCase):
    """app-feel Part 2: no website footer on the app's pages on phones (CSS,
    css/ux.css [data-app-page]); the legal pages and the first-visit screen
    keep theirs, and the sign-in sheet keeps the legal links."""

    def test_app_pages_mark_the_footer(self):
        p = Player()
        p.post("/api/first_visit/dismiss")
        for path in ("/", "/leaderboard", "/goals", "/profile", "/settings", "/history", "/lobby", "/friends"):
            html = p.http.get(path).get_data(as_text=True)
            self.assertIn('<footer class="site-footer" data-app-page>', html, path)
        for path in ("/privacy", "/terms", "/impressum", "/rules"):
            html = p.http.get(path).get_data(as_text=True)
            self.assertIn('<footer class="site-footer">', html, path)
            self.assertNotIn("data-app-page", html, path)
        css = open("ui/static/css/ux.css", encoding="utf-8").read()
        self.assertIn("@media (max-width: 820px) {\n    .site-footer[data-app-page] { display: none; }", css)

    def test_legal_links_without_signing_in(self):
        home = Player().http.get("/").get_data(as_text=True)               # the first visit
        self.assertIn('id="first-visit"', home)
        self.assertIn('<footer class="site-footer">', home)                 # kept on phones here
        footer = home.split('<footer class="site-footer">')[1]
        sheet = home[home.index('id="signin-sheet"'):]
        for kind in ("impressum", "privacy", "terms"):
            self.assertIn(f'href="/{kind}"', footer, kind)
            self.assertIn(f'href="/{kind}"', sheet[:6000], kind)
