"""Ops part 3: player metrics on the admin dashboard (our own tables only,
test accounts left out), the daily active chart and the return-rate table."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from tests.admin_helpers import AdminTestCase, Player, unittest
from models.db import get_connection
from services import admin_stats, sessions
from services.stats import record_game


def _sql(q, args=()):
    conn = get_connection()
    try:
        conn.execute(q, args)
        conn.commit()
    finally:
        conn.close()


def _day(n):
    return (datetime.now(timezone.utc) - timedelta(days=n)).strftime("%Y-%m-%d")


def _player(created_days_ago, active_days_ago=(), test=False):
    p = Player()
    _sql("UPDATE guests SET created_at = ?, is_test = ? WHERE guest_id = ?",
         (_day(created_days_ago) + "T10:00:00+00:00", int(test), p.guest_id))
    _sql("DELETE FROM player_activity WHERE guest_id = ?", (p.guest_id,))
    for d in active_days_ago:
        _sql("INSERT INTO player_activity (day, guest_id) VALUES (?, ?) ON CONFLICT DO NOTHING", (_day(d), p.guest_id))
    return p


class RetentionTests(unittest.TestCase):
    def test_day_1_and_day_7(self):
        new = {"2026-11-01": ["a", "b", "c", "d"], "2026-11-29": ["e"], "2026-12-06": ["f"]}
        active = {"a": {"2026-11-01", "2026-11-02"}, "b": {"2026-11-01", "2026-11-12"},
                  "c": {"2026-11-02", "2026-11-08"}, "e": {"2026-11-30"}}
        r = {x["day"]: x for x in admin_stats.retention(new, active, "2026-12-07")}
        self.assertEqual((r["2026-11-01"]["d1"], r["2026-11-01"]["d1_pct"]), (2, 50))
        self.assertEqual((r["2026-11-01"]["d7"], r["2026-11-01"]["d7_pct"]), (2, 50))   # b (day 11), c (day 7)
        self.assertEqual((r["2026-11-29"]["d1"], r["2026-11-29"]["d7"]), (1, 0))
        self.assertIsNone(r["2026-12-06"]["d7"])                                     # not yet
        self.assertEqual(r["2026-12-06"]["d1"], 0)


class SessionTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        sessions.reset()
        _sql("DELETE FROM player_sessions")

    def stored(self, gid):
        conn = get_connection()
        try:
            return conn.execute("SELECT sessions, seconds FROM player_sessions WHERE guest_id = ?", (gid,)).fetchone()
        finally:
            conn.close()

    def test_page_changes_continue_one_session(self):
        p = Player()
        t = datetime.now(timezone.utc).replace(hour=12).timestamp()
        sessions.connected(p.guest_id, t)
        sessions.disconnected(p.guest_id, t + 100)
        sessions.connected(p.guest_id, t + 160)           # next page within 5 min
        sessions.connected(p.guest_id, t + 170)           # a second tab
        sessions.disconnected(p.guest_id, t + 400)
        sessions.disconnected(p.guest_id, t + 600)
        self.assertIsNone(self.stored(p.guest_id))        # may still resume
        sessions.flush(t + 600 + sessions.GAP_S + 1)
        self.assertEqual(tuple(self.stored(p.guest_id)), (1, 600))

    def test_a_long_break_starts_a_new_session(self):
        p = Player()
        t = datetime.now(timezone.utc).replace(hour=12).timestamp()
        sessions.connected(p.guest_id, t)
        sessions.disconnected(p.guest_id, t + 300)
        sessions.connected(p.guest_id, t + 2000)
        sessions.disconnected(p.guest_id, t + 2120)
        sessions.flush(t + 9000)
        self.assertEqual(tuple(self.stored(p.guest_id)), (2, 420))


class MetricsTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        for t in ("player_activity", "player_sessions"):
            _sql(f"DELETE FROM {t}")
        _sql("UPDATE guests SET is_test = 1")             # earlier tests' players are left out

    def test_numbers_without_test_accounts(self):
        a = _player(10, active_days_ago=(10, 9, 2))
        b = _player(10, active_days_ago=(10,))
        t = _player(10, active_days_ago=(10, 9, 1), test=True)
        for i, (p, mode, cat) in enumerate(((a, "1v1", "online"), (a, "solo", "bot"), (b, "solo", "bot"),
                                            (t, "2v2", "online"))):
            record_game(p.guest_id, match_key=f"m-{i}", mode=mode, category=cat, opponents=["x"],
                        my_score=11, opp_score=2, result="W")
        _sql("INSERT INTO player_sessions (day, guest_id, sessions, seconds) VALUES (?, ?, 2, 1200)", (_day(0), a.guest_id))
        _sql("INSERT INTO player_sessions (day, guest_id, sessions, seconds) VALUES (?, ?, 1, 9999)", (_day(0), t.guest_id))
        m = admin_stats.metrics()
        days = {r["day"]: r for r in m["days"]}
        self.assertEqual(len(m["days"]), 30)
        self.assertEqual(days[_day(10)]["dau"], 2)
        self.assertEqual(days[_day(10)]["new"], 2)
        self.assertEqual(days[_day(1)]["dau"], 0)                          # only the test account
        today = days[_day(0)]
        self.assertEqual((today["games"], today["players"], today["games_per_player"]), (3, 2, 1.5))
        self.assertEqual(today["avg_session_min"], 10.0)
        cohort = next(r for r in m["retention"] if r["day"] == _day(10))
        self.assertEqual((cohort["new"], cohort["d1"], cohort["d7"]), (2, 1, 1))
        modes = {k: (n, pct) for k, n, pct in m["by_mode"]}
        self.assertEqual(modes["Online 1v1"], (1, 33))
        self.assertEqual(modes["Vs bots 1v1"], (2, 67))
        self.assertEqual(modes["Online 2v2"], (0, 0))
        bars = m["chart"]["bars"]
        self.assertEqual(len(bars), 30)
        self.assertEqual(sum(1 for b in bars if b["peak"]), 1)

    def test_dashboard_shows_chart_and_tables(self):
        _player(3, active_days_ago=(3, 2))
        html = self.signed_in().get("/admin/").get_data(as_text=True)
        for s in ("Players, last 30 days", 'class="adm-chart"', "Return rate by signup day", "Games by mode",
                  "Day by day", "average session", "games per player per day"):
            self.assertIn(s, html)
        self.assertIn(f"<title>{_day(3)}: 1 player</title>", html)
