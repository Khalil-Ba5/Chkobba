"""Profile stats "This week / All time" (services/stats.period_stats): the
week resets with the leaderboard (Monday 00:00, Africa/Tunis), from the same
game rows as the all-time totals (no second counter)."""
from __future__ import annotations

import re
import secrets
from datetime import timedelta
from unittest import mock

from tests.test_web import Player, WebTestCase, app  # noqa: F401  (sets up the test DB)
from models.db import get_connection
from services import weeks
from services.stats import period_stats, record_game


def play(gid, result="W", chk=0, haya=0, when=None, category="bot", left_early=False):
    key = "ps:" + secrets.token_hex(5)
    record_game(gid, match_key=key, mode="solo", category=category, opponents=["Sahbi"], opponent_bots=[True],
                my_score=0 if left_early else 11, opp_score=0 if left_early else 4, result=result,
                abandoned=left_early, feats={"chk": chk, "haya": haya})
    if when is not None:
        conn = get_connection()
        try:
            conn.execute("UPDATE player_matches SET ended_at = ? WHERE match_key = ?", (weeks.iso(when), key))
            conn.commit()
        finally:
            conn.close()


class PeriodStatsTests(WebTestCase):
    def test_week_and_all_time(self):
        gid = Player().guest_id
        last_week = weeks.week_bounds()[0] - timedelta(hours=2)
        for r in "WWW":
            play(gid, r, chk=1, when=last_week)
        play(gid, "W", chk=2, haya=1)
        play(gid, "L")
        play(gid, "W", chk=1)
        play(gid, "W", haya=2)
        play(gid, "L", left_early=True)                  # left before the end of round 1: not counted
        p = period_stats(gid)
        self.assertEqual(p["week"], {"games": 4, "wins": 3, "win_rate": 75, "best_streak": 2, "current_streak": 2, "chkobbas": 3, "haya": 3})
        self.assertEqual(p["all"], {"games": 7, "wins": 6, "win_rate": 86, "best_streak": 4, "current_streak": 2, "chkobbas": 6, "haya": 3})

    def test_week_resets_on_monday_tunis_time(self):
        gid = Player().guest_id
        play(gid, "W", chk=1)
        nxt = weeks.week_bounds()[1]
        with mock.patch.object(weeks, "now", return_value=nxt - timedelta(minutes=1)):
            self.assertEqual(period_stats(gid)["week"]["games"], 1)
        with mock.patch.object(weeks, "now", return_value=nxt + timedelta(minutes=1)):
            p = period_stats(gid)
        self.assertEqual(p["week"], {"games": 0, "wins": 0, "win_rate": 0, "best_streak": 0, "current_streak": 0, "chkobbas": 0, "haya": 0})
        self.assertEqual(p["all"]["games"], 1)

    def test_profile_switch(self):
        p = Player()
        play(p.guest_id, "W", chk=1)
        html = p.http.get("/profile").get_data(as_text=True)
        self.assertIn('data-period="week" aria-pressed="true"', html)
        self.assertIn('data-period="all" aria-pressed="false"', html)
        tiles = re.findall(r'<dd data-pkey="(\w+)" data-week="([^"]*)" data-all="([^"]*)"', html)
        self.assertEqual([t[0] for t in tiles], ["games", "wins", "win_rate", "best_streak", "chkobbas", "haya"])
        self.assertEqual(dict((k, (w, a)) for k, w, a in tiles)["win_rate"], ("100%", "100%"))
