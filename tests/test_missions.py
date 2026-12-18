"""Daily missions and the weekly chest (services/missions.py): the draw per
day and Tunis day boundary, progress from finished games, idempotent rewards,
the free change, the chest at 10, the resets, the Goals page and the tab dot."""
from __future__ import annotations

import itertools
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

from tests.admin_helpers import AdminTestCase
from tests.test_web import Player, WebTestCase, app  # noqa: F401  (sets up the test DB)
from models.db import get_connection
from services import accounts, daily, missions as M, weeks
from services.stats import add_feats, record_game, round_feats, summary

_n = itertools.count(1)
MON = date(2026, 12, 7)                       # a Monday


def at(y, mo, d, hh=12, mm=0):
    return datetime(y, mo, d, hh, mm, tzinfo=timezone.utc)


def play(gid, when, *, result="W", category="online", bot_level=None, abandoned=False, forfeit_win=False,
         chk=0, haya=0, kartas=0, dinaris=0, friends=False, uncounted=None):
    """One finished game of *gid*, recorded as the server does, ended at *when* (UTC)."""
    key = f"mt:{next(_n)}:{secrets.token_hex(3)}"
    record_game(gid, match_key=key, mode="solo" if category == "bot" else "1v1", category=category,
                opponents=["X"], opponent_bots=[category == "bot"], my_score=11, opp_score=5, result=result,
                abandoned=abandoned, forfeit_win=forfeit_win, bot_level=bot_level, friends=friends,
                feats={"chk": chk, "haya": haya, "karta": kartas, "dinari": dinaris}, uncounted=uncounted)
    conn = get_connection()
    try:
        conn.execute("UPDATE player_matches SET ended_at = ? WHERE match_key = ? AND guest_id = ?",
                     (weeks.iso(when), key, gid))
        conn.commit()
    finally:
        conn.close()


def force(gid, ids, day):
    """Give *gid* these three missions on *day* (the rows the Goals page writes)."""
    conn = get_connection()
    try:
        for slot, mid in enumerate(ids):
            conn.execute("INSERT INTO daily_missions (guest_id, day, slot, mission) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT (guest_id, day, slot) DO UPDATE SET mission = excluded.mission",
                         (gid, day.isoformat(), slot, mid))
        conn.commit()
    finally:
        conn.close()


def state_at(gid, t, **kw):
    with mock.patch.object(weeks, "now", return_value=t):
        return M.state(gid, **kw)


class DrawTests(WebTestCase):
    def test_three_missions_one_doable_against_the_computer(self):
        for i in range(60):
            ids = M.draw(f"player-{i}", MON + timedelta(days=i))
            self.assertEqual(len(set(ids)), 3)
            self.assertEqual(len({M.POOL[m][0] for m in ids}), 3, "never two of the same family")
            self.assertTrue(any(M.POOL[m][4] for m in ids))
            self.assertEqual(M.POOL[ids[0]][1], "easy")                    # the first is easy
            self.assertEqual(M.POOL[ids[2]][1], "medium")                  # the last is medium

    def test_same_player_and_day_always_the_same(self):
        self.assertEqual(M.draw("p1", MON), M.draw("p1", MON))
        self.assertEqual(M.draw("p1", MON), M.draw("p1", date(2026, 12, 7)))

    def test_days_and_players_differ(self):
        days = {tuple(M.draw("p1", MON + timedelta(days=i))) for i in range(30)}
        self.assertGreater(len(days), 10)
        players = {tuple(M.draw(f"p{i}", MON)) for i in range(30)}
        self.assertGreater(len(players), 10)

    def test_the_day_is_the_tunis_day(self):
        p = Player()
        # 22:30 UTC on the 7th is 23:30 on the 7th in Tunis; 23:30 UTC is 00:30 on the 8th.
        a = state_at(p.guest_id, at(2026, 12, 7, 22, 30))
        b = state_at(p.guest_id, at(2026, 12, 7, 23, 30))
        self.assertEqual((a["day"], b["day"]), ("2026-12-07", "2026-12-08"))
        self.assertEqual([x["id"] for x in a["missions"]], M.draw(p.guest_id, date(2026, 12, 7)))
        self.assertEqual([x["id"] for x in b["missions"]], M.draw(p.guest_id, date(2026, 12, 8)))
        self.assertEqual(b["resets_in"], 23 * 3600 + 30 * 60)              # midnight Tunis is 23:00 UTC

    def test_a_game_counts_for_the_tunis_day_it_ended_in(self):
        p = Player()
        play(p.guest_id, at(2026, 12, 7, 23, 30))                          # 00:30 on the 8th in Tunis
        conn = get_connection()
        try:
            self.assertEqual(M.measures(conn, p.guest_id, date(2026, 12, 7))["play"], 0)
            self.assertEqual(M.measures(conn, p.guest_id, date(2026, 12, 8))["play"], 1)
        finally:
            conn.close()


class ProgressTests(WebTestCase):
    def measures(self, gid, day=MON):
        conn = get_connection()
        try:
            return M.measures(conn, gid, day)
        finally:
            conn.close()

    def test_progress_comes_from_finished_games(self):
        p = Player()
        t = at(2026, 12, 7, 10)
        play(p.guest_id, t, chk=2, haya=1, kartas=1, dinaris=1)
        play(p.guest_id, t, result="L", friends=True)
        play(p.guest_id, t, category="bot", bot_level="hard", result="W")
        m = self.measures(p.guest_id)
        self.assertEqual(m["play"], 3)
        self.assertEqual((m["chkobba"], m["haya"], m["karta"], m["friends"]), (2, 1, 2, 1))
        self.assertEqual((m["online"], m["computer"], m["win"]), (1, 1, 2))

    def test_abandoned_games_do_not_count(self):
        p = Player()
        play(p.guest_id, at(2026, 12, 7, 10), result="L", abandoned=True, chk=3, haya=1)
        play(p.guest_id, at(2026, 12, 7, 10), category="bot", bot_level="hard", result="L", abandoned=True)
        m = self.measures(p.guest_id)
        self.assertEqual((m["play"], m["chkobba"], m["haya"]), (0, 0, 0))

    def test_a_win_because_the_opponent_left_does_not_count(self):
        p = Player()
        play(p.guest_id, at(2026, 12, 7, 10), forfeit_win=True)
        self.assertEqual(self.measures(p.guest_id)["win"], 0)

    def test_computer_wins_count_on_medium_and_hard_only(self):
        p = Player()
        t = at(2026, 12, 7, 10)
        play(p.guest_id, t, category="bot", bot_level="easy")
        self.assertEqual(self.measures(p.guest_id)["computer"], 0)
        self.assertEqual(self.measures(p.guest_id)["play"], 1)            # but it is a game played
        play(p.guest_id, t, category="bot", bot_level="medium")
        self.assertEqual(self.measures(p.guest_id)["computer"], 1)

    def test_a_bot_game_left_in_its_first_round_counts_for_nothing(self):
        p = Player()
        play(p.guest_id, at(2026, 12, 7, 10), category="bot", bot_level="hard", result="L", uncounted=True)
        self.assertEqual(self.measures(p.guest_id)["play"], 0)

    def test_progress_is_capped_at_the_target(self):
        self.assertEqual(M.progress("play3", {"play": 9}), 3)

    def test_round_feats_tell_karta_and_dinari(self):
        from engine.game_state import Card, Rank, Suit
        d = lambda r: Card(Suit.DENARI, r)                                   # noqa: E731
        c = lambda r: Card(Suit.CUPS, r)                                    # noqa: E731
        p0 = SimpleNamespace(player_id=0, chkobbas=0, captured_cards=[d(Rank.ACE), d(Rank.TWO), c(Rank.ACE), c(Rank.TWO), c(Rank.THREE)])
        p1 = SimpleNamespace(player_id=1, chkobbas=0, captured_cards=[d(Rank.THREE), c(Rank.FOUR)])
        f = round_feats(SimpleNamespace(players=[p0, p1]))
        self.assertEqual((f[0]["karta"], f[0]["dinari"], f[1]["karta"], f[1]["dinari"]), (1, 1, 0, 0))
        tie = round_feats(SimpleNamespace(players=[SimpleNamespace(player_id=0, chkobbas=0, captured_cards=[c(Rank.ACE)]),
                                                   SimpleNamespace(player_id=1, chkobbas=0, captured_cards=[c(Rank.TWO)])]))
        self.assertEqual((tie[0]["karta"], tie[1]["karta"]), (0, 0))        # a tie gives nobody the point
        total = add_feats(add_feats(None, f), f)
        self.assertEqual((total[0]["karta"], total[0]["dinari"]), (2, 2))


class RewardTests(WebTestCase):
    def setUp(self):
        super().setUp()
        self.p = Player()
        self.gid = self.p.guest_id
        self.t = at(2026, 12, 7, 10)

    def api(self, path, t=None, **body):
        with mock.patch.object(weeks, "now", return_value=t or self.t):
            return self.p.post(path, **body) if body else self.p.post(path)

    def claim(self, slot, t=None):
        with mock.patch.object(weeks, "now", return_value=t or self.t):
            return self.p.http.post("/api/missions/claim", json={"_csrf_token": self.p.csrf, "slot": slot}).get_json()

    def test_claim_is_once_and_adds_xp_once(self):
        force(self.gid, ["play3", "chkobba1", "win1"], MON)
        for _ in range(3):
            play(self.gid, at(2026, 12, 7, 9))
        before = summary(self.gid)["xp"]
        r = self.claim(0)
        self.assertEqual((r["ok"], r["already"], r["xp"]), (True, False, 15))
        again = self.claim(0)
        self.assertEqual((again["already"], again["xp"]), (True, 0))
        self.assertEqual(summary(self.gid)["xp"], before + 15)
        # the XP is the one the level reads: no second counter
        self.assertEqual(summary(self.gid)["daily_xp"], 15)

    def test_a_mission_not_reached_cannot_be_claimed(self):
        force(self.gid, ["play3", "chkobba1", "win1"], MON)
        play(self.gid, at(2026, 12, 7, 9))
        r = self.claim(0)
        self.assertEqual((r["ok"], r["error"]), (False, "not_done"))
        self.assertEqual(summary(self.gid)["daily_xp"], 0)

    def test_csrf_and_bad_slot(self):
        self.assertEqual(self.p.http.post("/api/missions/claim", json={"slot": 0}).status_code, 403)
        r = self.p.http.post("/api/missions/claim", json={"_csrf_token": self.p.csrf, "slot": 7})
        self.assertEqual(r.status_code, 400)

    def test_reward_moves_with_the_merge(self):
        force(self.gid, ["play3", "chkobba1", "win1"], MON)
        for _ in range(3):
            play(self.gid, at(2026, 12, 7, 9))
        self.claim(0)
        other = Player()
        accounts.merge(self.gid, other.guest_id)
        self.assertEqual(summary(other.guest_id)["daily_xp"], 15)
        self.assertEqual(summary(self.gid)["daily_xp"], 0)

    def test_a_late_game_still_counts_for_the_week_after_the_day_is_over(self):
        force(self.gid, ["play3", "chkobba1", "win1"], MON)
        for _ in range(3):
            play(self.gid, at(2026, 12, 7, 9), result="L")
        # Nobody opened the page that day; on Tuesday the Monday mission is settled once.
        s = state_at(self.gid, at(2026, 12, 8, 9), mark_seen=True)
        self.assertEqual(s["week"]["count"], 1)
        conn = get_connection()
        try:
            self.assertEqual(conn.execute("SELECT closed FROM daily_missions WHERE guest_id = ? AND day = ? AND slot = 1",
                                          (self.gid, "2026-12-07")).fetchone()[0], 1)
        finally:
            conn.close()


class ChangeTests(WebTestCase):
    def setUp(self):
        super().setUp()
        self.p = Player()
        self.gid = self.p.guest_id
        self.t = at(2026, 12, 7, 10)
        state_at(self.gid, self.t, mark_seen=True)                          # today's three are written

    def change(self, slot, t=None):
        with mock.patch.object(weeks, "now", return_value=t or self.t):
            return self.p.http.post("/api/missions/change", json={"_csrf_token": self.p.csrf, "slot": slot}).get_json()

    def ids(self, t=None):
        return [x["id"] for x in state_at(self.gid, t or self.t)["missions"]]

    def test_one_free_change_a_day(self):
        before = self.ids()
        r = self.change(1)
        self.assertTrue(r["ok"])
        after = self.ids()
        self.assertNotEqual(before[1], after[1])
        self.assertEqual((before[0], before[2]), (after[0], after[2]))
        self.assertEqual(M.POOL[before[1]][1], M.POOL[after[1]][1])        # same tier
        self.assertEqual(len({M.POOL[m][0] for m in after}), 3)
        self.assertTrue(any(M.POOL[m][4] for m in after))
        second = self.change(2)
        self.assertEqual((second["ok"], second["error"]), (False, "no_change_left"))
        self.assertEqual(self.ids(), after)
        s = state_at(self.gid, self.t)
        self.assertFalse(s["free_change"])
        self.assertFalse(any(x["can_change"] for x in s["missions"]))

    def test_the_change_comes_back_the_next_day(self):
        self.change(0)
        nxt = at(2026, 12, 8, 10)
        state_at(self.gid, nxt, mark_seen=True)
        self.assertTrue(state_at(self.gid, nxt)["free_change"])
        self.assertTrue(self.change(0, nxt)["ok"])

    def test_a_mission_already_reached_cannot_be_changed(self):
        force(self.gid, ["play3", "chkobba1", "win1"], MON)
        for _ in range(3):
            play(self.gid, at(2026, 12, 7, 9))
        r = self.change(0)
        self.assertEqual((r["ok"], r["error"]), (False, "mission_done"))
        self.assertTrue(self.change(1)["ok"])                               # the free change is still there

    def test_the_replacement_is_deterministic_and_never_a_duplicate_family(self):
        for i in range(40):
            ids = M.draw(f"q{i}", MON)
            for slot in range(3):
                new = M.replacement(f"q{i}", MON, ids, slot)
                self.assertIsNotNone(new)
                after = list(ids)
                after[slot] = new
                self.assertEqual(len({M.POOL[m][0] for m in after}), 3)
                self.assertTrue(any(M.POOL[m][4] for m in after))


class ChestTests(WebTestCase):
    def setUp(self):
        super().setUp()
        self.p = Player()
        self.gid = self.p.guest_id

    def reached(self, n, start=MON):
        """*n* missions reached on consecutive days from *start* (three a day)."""
        conn = get_connection()
        try:
            left, d = n, start
            while left > 0:
                for slot in range(min(3, left)):
                    conn.execute("INSERT INTO daily_missions (guest_id, day, slot, mission, done_at, closed) "
                                 "VALUES (?, ?, ?, ?, ?, 1) ON CONFLICT DO NOTHING",
                                 (self.gid, d.isoformat(), slot, ["play3", "chkobba1", "win1"][slot], "x"))
                left -= 3
                d += timedelta(days=1)
            conn.commit()
        finally:
            conn.close()

    def open(self, t):
        with mock.patch.object(weeks, "now", return_value=t):
            return self.p.http.post("/api/missions/chest", json={"_csrf_token": self.p.csrf}).get_json()

    def test_nine_is_not_enough_ten_opens(self):
        sat = at(2026, 12, 12, 12)
        self.reached(9)
        self.assertFalse(state_at(self.gid, sat)["week"]["can_open"])
        r = self.open(sat)
        self.assertEqual((r["ok"], r["error"]), (False, "chest_locked"))
        self.reached(10)
        self.assertTrue(state_at(self.gid, sat)["week"]["can_open"])
        r = self.open(sat)
        self.assertEqual((r["ok"], r["already"], r["xp"]), (True, False, M.CHEST_XP))
        self.assertIn(r["item"], M.CHEST_ITEMS)

    def test_the_chest_opens_once_a_week_and_pays_once(self):
        self.reached(12)
        sat = at(2026, 12, 12, 12)
        before = summary(self.gid)["xp"]
        first = self.open(sat)
        second = self.open(sat)
        self.assertEqual((second["already"], second["xp"]), (True, 0))
        s = summary(self.gid)
        self.assertEqual(s["xp"], before + M.CHEST_XP)
        self.assertEqual([b for b in s["badges"] if b == first["item"]], [first["item"]])
        self.assertTrue(state_at(self.gid, sat)["week"]["opened"])

    def test_the_gift_is_a_card_back_or_a_frame_never_founder_or_mint(self):
        self.assertEqual(len(M.CHEST_ITEMS), len(set(M.CHEST_ITEMS)))
        for item in M.CHEST_ITEMS:
            self.assertTrue(item.startswith(("back_", "frame_")))
            self.assertNotIn(item, ("founder", daily.FRAME))
        self.assertNotIn("frame_mint", M.CHEST_ITEMS)

    def test_the_week_resets_on_monday_tunis(self):
        self.reached(10)
        sun = at(2026, 12, 13, 21, 0)                                      # Sunday 22:00 Tunis
        self.assertEqual(state_at(self.gid, sun)["week"]["count"], 10)
        mon = at(2026, 12, 13, 23, 30)                                     # Monday 00:30 Tunis
        s = state_at(self.gid, mon)
        self.assertEqual((s["week"]["key"], s["week"]["count"], s["week"]["can_open"]), ("2026-12-14", 0, False))

    def test_a_new_week_gives_a_new_chest(self):
        self.reached(10)
        self.open(at(2026, 12, 12, 12))
        self.reached(10, start=date(2026, 12, 14))
        r = self.open(at(2026, 12, 19, 12))
        self.assertEqual((r["ok"], r["already"], r["xp"]), (True, False, M.CHEST_XP))

    def test_missions_reached_today_count_before_they_are_claimed(self):
        self.reached(9)                                                    # Monday-Wednesday
        force(self.gid, ["play3", "chkobba1", "win1"], date(2026, 12, 10))
        play(self.gid, at(2026, 12, 10, 9), chk=1, result="L")        # play3 and chkobba1 reached, win1 not
        for _ in range(2):
            play(self.gid, at(2026, 12, 10, 9), result="L")
        s = state_at(self.gid, at(2026, 12, 10, 12))
        self.assertEqual(s["week"]["count"], 11)


class PageTests(AdminTestCase):
    def test_the_goals_page_shows_three_missions_in_each_language(self):
        p = Player()
        for lang, word in (("en", "Today’s missions"), ("fr", "Les missions du jour"), ("ar-TN", "مهمّات اليوم")):
            html = app.test_client().get("/goals", headers={"Accept-Language": lang}).get_data(as_text=True)
            self.assertIn(word, html)
        html = p.http.get("/goals").get_data(as_text=True)
        self.assertEqual(len(re.findall(r'data-mission="', html)), 3)
        self.assertIn('id="chest"', html)
        # order: missions, chest, daily reward, first goals
        pos = [html.index(x) for x in ('id="missions"', 'id="chest"', 'id="daily"', 'id="first-goals"')]
        self.assertEqual(pos, sorted(pos))
        self.assertIn("js/missions.js", html)

    def test_first_goals_are_hidden_once_all_three_are_done(self):
        p = Player()
        conn = get_connection()
        try:
            for g in ("win", "chkobba", "haya"):
                conn.execute("INSERT INTO player_goals (guest_id, goal, achieved_at) VALUES (?, ?, ?)", (p.guest_id, g, "x"))
            conn.commit()
        finally:
            conn.close()
        html = p.http.get("/goals").get_data(as_text=True)
        self.assertNotIn('id="first-goals"', html)

    def test_the_tab_dot_lights_for_a_reached_mission_until_it_is_seen(self):
        p = Player()
        p.post("/api/first_visit/dismiss")
        p.post("/api/daily/claim")                                         # the daily reward no longer lights it
        bar = lambda: re.search(r'<nav class="tabbar".*?</nav>', p.http.get("/").get_data(as_text=True), re.S).group(0)  # noqa: E731
        self.assertIn('<i class="tab-dot" hidden>', bar())
        today = weeks.local_day()
        p.http.get("/goals")                                               # today's rows are written
        force(p.guest_id, ["play3", "chkobba1", "win1"], today)
        for _ in range(3):
            play(p.guest_id, weeks.now())
        self.assertIn('<i class="tab-dot">', bar())
        p.http.get("/goals")                                               # seen
        self.assertIn('<i class="tab-dot" hidden>', bar())
        # still claimable, once
        r = p.http.post("/api/missions/claim", json={"_csrf_token": p.csrf, "slot": 0}).get_json()
        self.assertTrue(r["ok"])

    def test_the_tab_dot_lights_for_a_chest_that_can_be_opened(self):
        p = Player()
        p.post("/api/first_visit/dismiss")
        sat = at(2026, 12, 12, 12)
        with mock.patch.object(weeks, "now", return_value=sat):
            p.post("/api/daily/claim")
            bar = lambda: re.search(r'<nav class="tabbar".*?</nav>', p.http.get("/").get_data(as_text=True), re.S).group(0)  # noqa: E731
            self.assertIn('<i class="tab-dot" hidden>', bar())
            conn = get_connection()
            try:
                for d in range(4):                                         # Monday to Thursday: 12 reached
                    for slot, mid in enumerate(("play3", "chkobba1", "win1")):
                        conn.execute("INSERT INTO daily_missions (guest_id, day, slot, mission, done_at, seen_at, closed) "
                                     "VALUES (?, ?, ?, ?, 'x', 'x', 1)", (p.guest_id, (MON + timedelta(days=d)).isoformat(), slot, mid))
                conn.commit()
            finally:
                conn.close()
            self.assertIn('<i class="tab-dot">', bar())
            r = p.http.post("/api/missions/chest", json={"_csrf_token": p.csrf}).get_json()
            self.assertTrue(r["ok"])
            self.assertIn('<i class="tab-dot" hidden>', bar())

    def test_admin_counts_per_day(self):
        p = Player()
        today = weeks.local_day()
        force(p.guest_id, ["play3", "chkobba1", "win1"], today)
        conn = get_connection()
        try:
            conn.execute("UPDATE daily_missions SET done_at = 'x', claimed_at = 'x' WHERE guest_id = ? AND slot = 0", (p.guest_id,))
            conn.commit()
        finally:
            conn.close()
        rows = M.per_day(14)
        mine = [r for r in rows if r["day"] == today.isoformat()][0]
        self.assertGreaterEqual(mine["given"], 3)
        self.assertGreaterEqual(mine["done"], 1)
        html = self.signed_in().get("/admin/missions").get_data(as_text=True)
        self.assertIn(today.isoformat(), html)
        self.assertIn("Missions", html)
