"""The weekly leaderboard (services/leaderboard.py): point rules, the
3-games-per-opponent cap, the 5-games minimum, the saved-account rule,
exclusions, the weekly reset and its badges, suspicious pairs."""
from __future__ import annotations

import itertools
import re
import secrets
from datetime import timedelta
from unittest import mock

from tests.admin_helpers import AdminTestCase, audit_rows
from tests.test_web import Player, WebTestCase, app  # noqa: F401  (sets up the test DB)
from models.db import get_connection
from services import accounts, leaderboard as LB, moderation, weeks
from services.stats import record_game, summary

_n = itertools.count(1)


def saved_player() -> Player:
    p = Player()
    accounts.link(p.guest_id, "google", "lb-" + secrets.token_hex(6), None)
    return p


def game(a: str, b: str, result_a: str = "W", *, ranked=True, forfeit_by=None, category="online",
         when=None, mode="1v1"):
    """One finished game between guests a and b, recorded for both as the server does."""
    key = f"lbt:{next(_n)}:{secrets.token_hex(3)}"
    flip = {"W": "L", "L": "W", "D": "D"}
    for me, opp, res in ((a, b, result_a), (b, a, flip[result_a])):
        left = forfeit_by == me
        if forfeit_by:
            res = "L" if left else "W"
        record_game(me, match_key=key, mode=mode, category=category, opponents=["X"], opponent_bots=[False],
                    my_score=11, opp_score=5, result=res, abandoned=left, forfeit_win=bool(forfeit_by) and not left,
                    ranked=ranked, opp_ids=[opp])
    if when is not None:
        conn = get_connection()
        try:
            conn.execute("UPDATE player_matches SET ended_at = ? WHERE match_key = ?", (weeks.iso(when), key))
            conn.commit()
        finally:
            conn.close()
    return key


def line(gid, week=None):
    return LB.me(LB.standings(week), gid)


class PointRuleTests(WebTestCase):
    def test_points(self):
        self.assertEqual([LB.points_for(r, False, False) for r in "WDL"], [3, 2, 1])
        self.assertEqual(LB.points_for("L", True, False), 0)      # left the game
        self.assertEqual(LB.points_for("W", False, True), 3)      # the other player left

    def test_win_draw_loss_and_forfeit(self):
        a, b = Player().guest_id, Player().guest_id
        game(a, b, "W")
        game(a, b, "D")
        self.assertEqual(line(a)["points"], 5)
        self.assertEqual(line(b)["points"], 3)
        c, d = Player().guest_id, Player().guest_id
        game(c, d, forfeit_by=c)
        self.assertEqual((line(c)["points"], line(d)["points"]), (0, 3))
        self.assertEqual(line(c)["games"], 1)

    def test_friends_and_computer_games_do_not_count(self):
        a, b = Player().guest_id, Player().guest_id
        game(a, b, ranked=False)                         # a friends table
        game(a, b, category="bot")                       # ranked asked, but against the computer
        self.assertEqual(line(a)["games"], 0)

    def test_which_tables_are_ranked(self):
        from ui.app import GameManager
        m = GameManager.__new__(GameManager)
        m.mode, m.room_id = "1v1", "r1"
        for source, ranked in (("matchmaking", True), ("lobby", True), ("friends", False), (None, False)):
            m._store = mock.Mock(get=mock.Mock(return_value={"source": source}))
            self.assertEqual(m._ranked(), ranked, source)
        m.mode = "solo"
        m._store = mock.Mock(get=mock.Mock(return_value={"source": "matchmaking"}))
        self.assertFalse(m._ranked())

    def test_2v2_online_only_with_people_opposite(self):
        from ui import team_online
        blob = {"room_id": "t", "kind": "online", "seats": [{}] * 4,
                "orig": [{"guest_id": f"g{i}", "name": f"P{i}", "is_bot": False} for i in range(4)]}
        g = mock.Mock(match_scores=[21, 10], started_at=None, match_feats=[{}] * 4)
        with mock.patch("services.stats.record_game") as rec:
            team_online._record(blob, g, 0, "g0", "W", 0)
            self.assertTrue(rec.call_args.kwargs["ranked"])
            self.assertEqual(rec.call_args.kwargs["opp_ids"], ["g1", "g3"])
            blob["kind"] = "friends"
            team_online._record(blob, g, 0, "g0", "W", 0)
            self.assertFalse(rec.call_args.kwargs["ranked"])
            blob["kind"] = "online"
            blob["orig"][1]["is_bot"] = True
            team_online._record(blob, g, 0, "g0", "W", 0)
            self.assertFalse(rec.call_args.kwargs["ranked"])


class AntiFarmingTests(WebTestCase):
    def test_three_games_a_week_against_the_same_opponent(self):
        a, b, c = Player().guest_id, Player().guest_id, Player().guest_id
        for _ in range(5):
            game(a, b, "W")
        game(a, c, "W")
        t = line(a)
        self.assertEqual((t["games"], t["points"], t["capped"]), (4, 12, 2))

    def test_the_same_two_opponents_in_any_order(self):
        rows = [{"guest_id": "me", "result": "W", "abandoned": 0, "forfeit_win": 0, "opp_ids": o}
                for o in ('["x","y"]', '["y","x"]', '["x","y"]', '["y","x"]', '["x","z"]')]
        t = LB.tally(rows)["me"]
        self.assertEqual((t["games"], t["capped"]), (4, 1))

    def test_five_games_and_a_saved_account(self):
        p = saved_player()
        guest = Player()
        opps = [Player().guest_id for _ in range(5)]
        for o in opps[:4]:
            game(p.guest_id, o)
            game(guest.guest_id, o)
        t = line(p.guest_id)
        self.assertIsNone(t["rank"])
        self.assertEqual(t["need"], 1)
        game(p.guest_id, opps[4])
        game(guest.guest_id, opps[4])
        self.assertIsNotNone(line(p.guest_id)["rank"])
        self.assertIsNone(line(guest.guest_id)["rank"])     # five games, no saved account

    def test_test_banned_and_excluded_players_are_left_out(self):
        players = [saved_player() for _ in range(3)]
        for p in players:
            for _ in range(5):
                game(p.guest_id, Player().guest_id)
            self.assertIsNotNone(line(p.guest_id)["rank"])
        t, banned, ex = (p.guest_id for p in players)
        moderation.set_test(t, True, reason="qa", admin="owner", ip="")
        moderation.sanction(banned, "ban", category="cheating", reason="x", ends_at=None, admin="owner", ip="")
        self.assertTrue(LB.exclude(ex, admin="owner", reason="farming"))
        self.assertFalse(LB.exclude(ex, admin="owner", reason="again"))
        for gid in (t, banned, ex):
            self.assertIsNone(line(gid)["rank"])


class PageTests(WebTestCase):
    def test_guest_sees_the_save_line(self):
        p = Player()
        html = p.http.get("/leaderboard").get_data(as_text=True)
        self.assertIn("Save your progress to enter the leaderboard", html)
        self.assertIn('data-moment="leaderboard"', html)
        self.assertIn("data-lb-countdown", html)

    def test_desktop_menu_links_the_leaderboard(self):
        html = Player().http.get("/profile").get_data(as_text=True)
        self.assertIn('href="/leaderboard" class="hud-user-menu-item" id="hud-menu-leaderboard"', html)

    def test_ranked_player_is_highlighted(self):
        p = saved_player()
        for _ in range(5):
            game(p.guest_id, Player().guest_id)
        board = {"ranked": [{"guest_id": p.guest_id, "rank": 1, "points": 15, "games": 5, "wins": 5}],
                 "all": {}, "eligible": set(), "city": {}, "week": weeks.week_key()}
        with mock.patch.object(LB, "standings", return_value=board):
            html = p.http.get("/leaderboard").get_data(as_text=True)
        # first of one: on the podium (the rest of the list starts at place 4)
        self.assertIn('class="lb-seat lb-seat-1 is-me" aria-current="true"', html)
        self.assertNotIn("Save your progress to enter", html)

    def test_own_rank_shown_outside_the_top_50(self):
        p = saved_player()
        board = {"ranked": [{"guest_id": f"x{i}", "rank": i + 1, "points": 100, "games": 5, "wins": 5}
                            for i in range(60)] + [{"guest_id": p.guest_id, "rank": 61, "points": 1, "games": 5,
                                                    "wins": 0}],
                 "all": {}, "eligible": set(), "city": {}, "week": weeks.week_key()}
        with mock.patch.object(LB, "standings", return_value=board):
            html = p.http.get("/leaderboard").get_data(as_text=True)
        self.assertEqual(html.count('class="lb-row'), 48)             # places 4 to 50, and the player's own
        self.assertIn('class="lb-gap"', html)
        self.assertIn('<span class="lb-rank" dir="ltr">61</span>', html)

    def test_the_countdown(self):
        p = Player()
        with mock.patch.object(weeks, "now", return_value=weeks.week_bounds()[1] - timedelta(hours=2, minutes=5)):
            html = p.http.get("/leaderboard").get_data(as_text=True)
        self.assertIn('data-reset-s="7500"', html)
        self.assertIn("New leaderboard in 2h 5min", html)


def named(p: Player, name: str) -> Player:
    conn = get_connection()
    try:
        conn.execute("UPDATE guests SET display_name = ? WHERE guest_id = ?", (name, p.guest_id))
        conn.commit()
    finally:
        conn.close()
    return p


class PodiumTests(WebTestCase):
    """The leaderboard page: this week's top 3 on a podium, the rest below, the empty state, the rules sheet.
    The board is given to the page (the shared test database may hold other tests' games)."""

    def board(self, rows=(), mine=None):
        """rows: [(name, points)] best first -> a standings() answer with real guests behind the names."""
        ranked, everyone = [], {}
        for i, (name, points) in enumerate(rows):
            g = named(Player(), name).guest_id
            ranked.append({"guest_id": g, "rank": i + 1, "points": points, "games": 5, "wins": 3})
        if mine:
            everyone[mine[0]] = {"points": 3 * mine[1], "games": mine[1], "wins": mine[1], "capped": 0}
        return {"ranked": ranked, "all": everyone, "eligible": set(), "city": {}, "week": weeks.week_key()}

    def page(self, viewer, board, **headers):
        with mock.patch.object(LB, "standings", return_value=board), mock.patch.object(LB, "podium", return_value=[]):
            return viewer.http.get("/leaderboard", headers=headers).get_data(as_text=True)

    def test_top_three_on_the_podium_first_in_the_middle_with_a_crown(self):
        html = self.page(Player(), self.board([("PodiumA", 15), ("PodiumB", 13), ("PodiumC", 11), ("PodiumD", 9), ("PodiumE", 7)]))
        seats = re.findall(r'<li class="lb-seat lb-seat-(\d)[^"]*">(.*?)</li>', html, re.S)
        self.assertEqual([s[0] for s in seats], ["1", "2", "3"])
        self.assertEqual([("PodiumA" in s[1], "PodiumB" in s[1], "PodiumC" in s[1]) for s in seats],
                         [(True, False, False), (False, True, False), (False, False, True)])
        self.assertIn("lb-crown", seats[0][1])
        self.assertNotIn("lb-crown", seats[1][1] + seats[2][1])
        # the middle seat is the first (CSS order), and the pedestals are of three heights
        css = open("ui/static/css/ux.css", encoding="utf-8").read()
        self.assertIn(".lb-seat-1 { order: 2; }", css)
        self.assertIn(".lb-seat-1 .lb-pedestal { height: 68px;", css)
        # the list below holds places 4 and 5 only
        rest = html[html.index('class="lb-list"'):]
        self.assertEqual(re.findall(r'<span class="lb-rank" dir="ltr">(\d+)</span>', rest)[:2], ["4", "5"])
        self.assertIn("PodiumD", rest)
        self.assertNotIn("PodiumA", rest)

    def test_avatars_and_frames_on_the_podium(self):
        html = self.page(Player(), self.board([("PodiumA", 15)]))
        seat = re.search(r'<li class="lb-seat lb-seat-1[^"]*">(.*?)</li>', html, re.S).group(1)
        self.assertIn('class="av-frame', seat)
        self.assertIn('class="avatar-img"', seat)

    def test_the_players_own_seat_is_marked(self):
        me = saved_player()
        b = self.board([("PodiumA", 15)])
        b["ranked"].append({"guest_id": me.guest_id, "rank": 2, "points": 12, "games": 5, "wins": 4})
        html = self.page(me, b)
        self.assertIn('class="lb-seat lb-seat-2 is-me" aria-current="true"', html)

    def test_two_players_leave_the_third_seat_free(self):
        html = self.page(Player(), self.board([("PodiumA", 15), ("PodiumB", 13)]))
        self.assertEqual(html.count("lb-seat lb-seat-3 is-empty"), 1)
        self.assertEqual(html.count("lb-seat-free"), 1)
        self.assertNotIn('class="lb-list"', html)                   # nobody below the podium

    def test_empty_podium_and_the_players_own_progress(self):
        p = saved_player()
        html = self.page(p, self.board([], mine=(p.guest_id, 2)))
        self.assertEqual(html.count("is-empty"), 3)
        self.assertEqual(html.count("lb-seat-free"), 3)
        self.assertIn("2/5 games to enter", html)
        self.assertRegex(html, r'role="progressbar"[^>]*aria-valuenow="2"[^>]*aria-valuemax="5"')
        self.assertIn('style="width:40%"', html)
        # the badges there are to win this week
        self.assertIn("Champion of the week", html)
        self.assertIn("Top 10", html)

    def test_progress_in_french_and_arabic(self):
        p = saved_player()
        b = self.board([], mine=(p.guest_id, 2))
        self.assertIn("2/5 parties pour entrer", self.page(p, b, **{"Accept-Language": "fr"}))
        ar = self.page(p, b, **{"Accept-Language": "ar-TN"})
        self.assertIn("2/5", ar)
        self.assertIn("طروح باش تدخل", ar)

    def test_the_rules_are_in_a_sheet_not_a_paragraph(self):
        html = self.page(Player(), self.board())
        self.assertIn("data-lb-rules", html)
        sheet = re.search(r'<dialog id="lb-rules".*?</dialog>', html, re.S).group(0)
        self.assertIn("points, draw 2", sheet)
        self.assertEqual(html.count("points, draw 2"), 1)           # nowhere else on the page
        self.assertNotIn('class="goals-note"', html)

    def test_a_guest_still_sees_the_save_line_below_an_empty_podium(self):
        html = self.page(Player(), self.board())
        self.assertIn("Save your progress to enter the leaderboard", html)
        self.assertEqual(html.count("lb-seat-free"), 3)
        self.assertLess(html.index("lb-top3"), html.index("Save your progress to enter"))


class WeeklyResetTests(WebTestCase):
    WEEK = "2020-01-06"                                   # a Monday long ago

    def test_week_bounds_are_tunis_mondays(self):
        start, end = weeks.week_bounds("2026-12-14")
        self.assertEqual(weeks.iso(start), "2026-12-13T23:00:00+00:00")     # Monday 00:00 in Tunis
        self.assertEqual((end - start).days, 7)
        # Sunday 23:30 Tunis is still last week; Monday 00:30 is the new one.
        from datetime import datetime, timezone
        with mock.patch.object(weeks, "now", return_value=datetime(2026, 12, 13, 22, 30, tzinfo=timezone.utc)):
            self.assertEqual(weeks.week_key(), "2026-12-07")
        with mock.patch.object(weeks, "now", return_value=datetime(2026, 12, 13, 23, 30, tzinfo=timezone.utc)):
            self.assertEqual(weeks.week_key(), "2026-12-14")

    def test_last_weeks_games_do_not_count_this_week(self):
        p = saved_player()
        when = weeks.week_bounds()[0] - timedelta(hours=1)
        for _ in range(5):
            game(p.guest_id, Player().guest_id, when=when)
        self.assertEqual(line(p.guest_id)["games"], 0)
        self.assertEqual(line(p.guest_id, weeks.previous_week())["games"], 5)

    def test_close_week_awards_once_and_badges(self):
        start, _end = weeks.week_bounds(self.WEEK)
        players = [saved_player() for _ in range(12)]
        for i, p in enumerate(players):
            for _ in range(5 + 11 - i):                    # more wins for the first: distinct points
                game(p.guest_id, Player().guest_id, "W", when=start + timedelta(hours=i + 1))
        self.assertTrue(LB.close_week(self.WEEK))
        self.assertFalse(LB.close_week(self.WEEK))          # once
        self.assertFalse(LB.close_week(weeks.week_key()))   # never the running week
        pod = LB.podium(self.WEEK)
        self.assertEqual([r["guest_id"] for r in pod], [p.guest_id for p in players[:3]])
        first, tenth, eleventh = summary(players[0].guest_id), summary(players[9].guest_id), summary(players[10].guest_id)
        self.assertIn(LB.CHAMPION, first["badges"])
        self.assertIn(LB.TOP10, first["badges"])
        self.assertIn(LB.TOP10, tenth["badges"])
        self.assertNotIn(LB.CHAMPION, tenth["badges"])
        self.assertNotIn(LB.TOP10, eleventh["badges"])
        html = players[0].http.get("/profile").get_data(as_text=True)
        self.assertIn('data-badge="week_champion"', html)
        self.assertIn("Champion of the week", html)

    def test_concurrent_first_visitors_close_the_week_once(self):
        """Eight visitors after the reset at the same moment: the week is closed
        and each badge stored exactly once (one transaction claims the week's
        row; the others wait for it, find the row and stop).

        Postgres (production) runs them as the server does: eventlet green
        threads, pg8000's socket waits yield. SQLite (local only) runs them on
        real threads: its lock wait is in C and would hold a green thread's hub."""
        from eventlet import patcher
        from models import dbapi
        th = __import__("threading") if dbapi.is_postgres() else patcher.original("threading")
        sleep = __import__("time").sleep if dbapi.is_postgres() else patcher.original("time").sleep
        clock = patcher.original("time").monotonic
        week = "2020-02-03"
        start, _end = weeks.week_bounds(week)
        players = [saved_player() for _ in range(3)]
        for i, p in enumerate(players):
            for _ in range(5 + 3 - i):
                game(p.guest_id, Player().guest_id, "W", when=start + timedelta(hours=1))
        real = LB.standings
        calls = []

        def slow(*a, **kw):                      # keep the window open: all visitors pass the first check
            calls.append(1)
            sleep(0.3)
            return real(*a, **kw)

        gate = th.Barrier(8)
        results = []

        def visit():
            gate.wait()
            results.append(LB.close_week(week))

        t0 = clock()
        with mock.patch.object(LB, "standings", side_effect=slow), \
                self.assertNoLogs(LB.logger, level="ERROR"):   # no visitor failed ("database is locked"…)
            threads = [th.Thread(target=visit) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(60)
        self.assertEqual(len(results), 8)
        self.assertLess(clock() - t0, 10)                    # the others waited for the close, not a timeout
        self.assertEqual(results.count(True), 1)
        self.assertEqual(len(calls), 1)                      # the awards were worked out once
        conn = get_connection()
        try:
            closed = conn.execute("SELECT COUNT(*) FROM leaderboard_weeks WHERE week = ?", (week,)).fetchone()[0]
            awards = conn.execute("SELECT guest_id, rank FROM weekly_awards WHERE week = ? ORDER BY rank",
                                  (week,)).fetchall()
        finally:
            conn.close()
        self.assertEqual(closed, 1)
        self.assertEqual([(a[0], a[1]) for a in awards], [(p.guest_id, i + 1) for i, p in enumerate(players)])
        self.assertEqual(summary(players[0].guest_id)["awards"], {"champion": 1, "top10": 1})
        self.assertFalse(LB.close_week(week))                # and never again

    def test_reset_happens_at_the_first_read(self):
        with mock.patch.object(LB, "close_week") as close:
            Player().http.get("/leaderboard")
        close.assert_called_once_with()


class SuspiciousPairTests(WebTestCase):
    def test_one_sided_pair_is_flagged(self):
        a, b = Player().guest_id, Player().guest_id
        for _ in range(7):
            game(a, b, "W")
        c, d = Player().guest_id, Player().guest_id
        for i in range(7):
            game(c, d, "W" if i % 2 else "L")
        pairs = {(p["a"], p["b"]): p for p in LB.suspicious_pairs()}
        hit = pairs.get(tuple(sorted((a, b))))
        self.assertIsNotNone(hit)
        self.assertEqual((hit["games"], hit["winner"], hit["share"]), (7, a, 100))
        self.assertNotIn(tuple(sorted((c, d))), pairs)


class AdminLeaderboardTests(AdminTestCase):
    def test_ranking_pairs_and_exclude(self):
        p = saved_player()
        for _ in range(5):
            game(p.guest_id, Player().guest_id)
        admin = self.signed_in()
        page = admin.get("/admin/leaderboard").get_data(as_text=True)
        self.assertIn("Weekly leaderboard", page)
        self.assertIn("Suspicious pairs", page)
        self.assertIn(p.guest_id, page)
        r = admin.post("/admin/leaderboard/exclude", {"guest_id": p.guest_id, "reason": "farming"})
        self.assertEqual(r.status_code, 302)
        self.assertIsNone(line(p.guest_id)["rank"])
        self.assertTrue(audit_rows("leaderboard.exclude", target_id=p.guest_id))
        self.assertIn(p.guest_id, admin.get("/admin/leaderboard").get_data(as_text=True))
