"""Home page v2 (branch home-v2).

Part 1: the rules banner after a finished game, XP numbers on the home level
bar, the first goals' XP reward (once) and the "Café regular" badge, forfeits
in recent games, and a 🤖 next to bots' names.
"""
from __future__ import annotations

import re
import unittest

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from services import stats


def _record(gid, key, result="W", **kw):
    kw.setdefault("mode", "solo")
    kw.setdefault("category", "bot")
    kw.setdefault("opponents", ["Sidi Daoued"])
    kw.setdefault("my_score", 11)
    kw.setdefault("opp_score", 5)
    return stats.record_game(gid, match_key=f"{gid}-{key}", result=result, **kw)


class RulesBannerTests(WebTestCase):
    def test_banner_hidden_once_a_game_is_finished(self):
        p = Player()
        self.assertIn('id="first-visit"', p.http.get("/").get_data(as_text=True))
        _record(p.guest_id, 1, "L")
        self.assertNotIn('id="first-visit"', p.http.get("/").get_data(as_text=True))

    def test_a_game_left_does_not_hide_it(self):
        p = Player()
        _record(p.guest_id, 1, "L", abandoned=True, my_score=3, opp_score=4)
        self.assertIn('id="first-visit"', p.http.get("/").get_data(as_text=True))


class GoalRewardTests(WebTestCase):
    def test_level_counts_goal_xp(self):
        self.assertEqual(stats.level(0, 0, 3)["xp"], 3 * stats.GOAL_XP)
        self.assertEqual(stats.level(2, 1, 1)["xp"], 10 * 2 + 20 + stats.GOAL_XP)

    def test_each_goal_rewards_once(self):
        p = Player()
        _record(p.guest_id, 1, "W", feats={"chk": 1})
        _record(p.guest_id, 2, "W", feats={"chk": 2})          # the same goals again
        st = stats.summary(p.guest_id)
        self.assertEqual(st["goals_done"], ["win", "chkobba"])
        self.assertEqual(st["xp"], 2 * 10 + 2 * 20 + 2 * stats.GOAL_XP)
        self.assertEqual(stats.levels_for([p.guest_id])[p.guest_id], st["level"])

    def test_rewards_shown_before_completion(self):
        p = Player()
        html = p.http.get("/").get_data(as_text=True)
        self.assertEqual(html.count('class="goal-reward"'), 3)
        self.assertIn("+50 XP", html)

    def test_all_three_goals_give_the_badge(self):
        p = Player()
        _record(p.guest_id, 1, "W", feats={"chk": 1})
        self.assertEqual(stats.summary(p.guest_id)["badges"], [])
        self.assertNotIn('data-badge="cafe_regular"', p.http.get("/profile").get_data(as_text=True))
        _record(p.guest_id, 2, "L", feats={"haya": 1})
        self.assertEqual(stats.summary(p.guest_id)["badges"], ["cafe_regular"])
        html = p.http.get("/profile").get_data(as_text=True)
        self.assertIn('data-badge="cafe_regular"', html)
        self.assertIn("Café regular", html)


class XpLineTests(WebTestCase):
    def test_home_shows_xp_numbers_like_the_profile(self):
        p = Player()
        _record(p.guest_id, 1, "W")                          # 30 XP + 50 (first win)
        st = stats.summary(p.guest_id)
        html = p.http.get("/").get_data(as_text=True)
        self.assertIn(f'{st["xp"]} / {st["next_xp"]} XP', html)
        prof = p.http.get("/profile").get_data(as_text=True)
        self.assertIn(f'{st["xp"]} / {st["next_xp"]} XP', prof)


class RecentGamesTests(WebTestCase):
    def _home(self, p, n=3):
        for i in range(n):                                     # past the first goals
            _record(p.guest_id, f"pad{i}", "L", opponents=["Brahim"])
        return p

    def test_forfeits_say_so_instead_of_a_score(self):
        p = Player()
        _record(p.guest_id, "pad", "L")
        _record(p.guest_id, "pad2", "L")
        _record(p.guest_id, "f1", "W", mode="1v1", category="online", opponents=["Mehdi"],
                opponent_bots=[False], my_score=0, opp_score=0, forfeit_win=True)
        _record(p.guest_id, "f2", "L", mode="1v1", category="online", opponents=["Ines"],
                opponent_bots=[False], my_score=3, opp_score=5, abandoned=True)
        html = p.http.get("/").get_data(as_text=True)
        self.assertIn("Won by forfeit", html)
        self.assertIn("Lost by forfeit", html)
        self.assertNotRegex(html, r'class="rg-score" dir="ltr">0–0<')

    def test_bot_names_get_a_robot(self):
        p = Player()
        _record(p.guest_id, 1, "L", opponents=["Sidi Daoued"], opponent_bots=[True])
        _record(p.guest_id, 2, "W", mode="1v1", category="online", opponents=["Yasmine"], opponent_bots=[False])
        _record(p.guest_id, 3, "W", mode="2v2", category="bot", opponents=["Salah", "Rania"],
                opponent_bots=[True, False])
        html = p.http.get("/").get_data(as_text=True)
        marks = re.findall(r'<bdi>([^<]+)</bdi>(<span class="bot-mark")?', html)
        self.assertEqual(dict((n, bool(m)) for n, m in marks),
                         {"Sidi Daoued": True, "Yasmine": False, "Salah": True, "Rania": False})
        prof = p.http.get("/profile").get_data(as_text=True)
        self.assertIn('<bdi>Salah</bdi><span class="bot-mark"', prof)

    def test_old_rows_infer_bots_from_the_mode(self):
        p = Player()
        _record(p.guest_id, 1, "L", opponents=["Sidi Daoued"])                     # vs bots 1v1
        _record(p.guest_id, 2, "W", mode="1v1", category="online", opponents=["Brahim"])
        _record(p.guest_id, 3, "W", mode="2v2", category="bot", opponents=["Salah", "Rania"])
        rows = {tuple(o["name"] for o in g["opps"]): [o["bot"] for o in g["opps"]] for g in stats.history(p.guest_id)}
        self.assertEqual(rows, {("Sidi Daoued",): [True], ("Brahim",): [False], ("Salah", "Rania"): [True, False]})

    def test_three_recent_games_and_see_all(self):
        p = Player()
        self._home(p, 5)
        html = p.http.get("/").get_data(as_text=True)
        panel = html[html.index('class="panel recent-panel"'):]
        panel = panel[:panel.index("</ul>")]
        self.assertEqual(panel.count("<li>"), 3)
        self.assertIn('#history" class="mode-link recent-all"', html)


class BotMarkTests(unittest.TestCase):
    def test_bot_tags_and_results_carry_the_robot(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        css = (root / "ui/static/style.css").read_text(encoding="utf-8")
        self.assertIn('.bot-tag::before { content: "🤖"', css)
        self.assertIn("shownName(1) + ' · ' + shownName(3)", (root / "ui/static/js/team-table.js").read_text(encoding="utf-8"))
        self.assertIn("~ ' 🤖'", (root / "ui/templates/index.html").read_text(encoding="utf-8"))


class MigrationTests(unittest.TestCase):
    def test_0018_is_registered(self):
        from models.migrations import MIGRATIONS
        self.assertIn(("0018_opponent_bots"), [m[0] for m in MIGRATIONS])


if __name__ == "__main__":
    unittest.main()


# ── Part 2: phones ──────────────────────────────────────────────────────────

class PhoneHomeTests(WebTestCase):
    def test_first_screen_parts(self):
        p = Player()
        html = p.http.get("/").get_data(as_text=True)
        for part in ('class="m-home"', 'id="m-play-btn"', 'id="m-size"', 'class="m-head"',
                     'data-sheet="friends"', 'data-sheet="bots"', 'id="sheet-friends"', 'id="sheet-practice"'):
            self.assertIn(part, html, part)
        self.assertEqual(html.count('class="play-card-icon-btn m-sheet-close"'), 2)
        self.assertEqual(html.count('class="online-pill js-online-pill'), 2)   # under Play and in the online card

    def test_reserved_slots_are_hidden(self):
        html = Player().http.get("/").get_data(as_text=True)
        self.assertRegex(html, r'class="m-slot m-daily" data-slot="daily-reward">\s*<a href="/goals#daily" class="daily-chip')
        self.assertRegex(html, r'class="m-slot m-weekly" data-slot="weekly-top" hidden')

    def test_play_starts_matchmaking_in_the_last_size(self):
        html = Player().http.get("/").get_data(as_text=True)
        self.assertIn("if(mPlayBtn) mPlayBtn.addEventListener('click', function(){ findGame(mPlayBtn); });", html)
        self.assertIn("if(name === 'online') wireSeg(mSize, 'data-size', 'online', apply);", html)

    def test_desktop_keeps_its_layout(self):
        from pathlib import Path
        css = (Path(__file__).resolve().parents[1] / "ui/static/css/ux.css").read_text(encoding="utf-8")
        self.assertIn(".m-home, .m-sheet-close, .m-sheet-handle { display: none; }", css)
        phone = css[css.index("@media (max-width: 820px) {\n    main.home { padding-top"):]
        self.assertIn("main.home .home-hero, main.home .stats-panel { display: none; }", phone)


class ContinueGameTests(WebTestCase):
    def test_no_card_without_a_running_game(self):
        self.assertNotIn('id="m-continue"', Player().http.get("/").get_data(as_text=True))

    def test_2v2_against_bots_in_progress(self):
        p = Player()
        p.http.post("/team/start", data={"target_score": 11, "_csrf_token": p.csrf})
        html = p.http.get("/").get_data(as_text=True)
        self.assertIn('<a class="m-continue" href="/team" id="m-continue">', html)
        self.assertIn("Continue your game", html)
        self.assertIn('<bdi>Salah</bdi><span class="bot-mark"', html)

    def test_online_1v1_in_progress(self):
        t = self
        a, b = Player(), Player()
        room_id = a.post("/api/rooms/invite").get_json()["room_id"]
        t.assertEqual(b.post(f"/api/rooms/{room_id}/join").status_code, 200)
        web.GameManager.create_mp(room_id, 11, app.game_store, 0)
        blob = app.game_store.get(room_id)
        blob["status"] = "active"
        app.game_store.set(room_id, blob)
        for p in (a, b):
            html = p.http.get("/").get_data(as_text=True)
            self.assertIn(f'href="/play/{room_id}" id="m-continue"', html)
        self.assertNotIn('id="m-continue"', Player().http.get("/").get_data(as_text=True))

    def test_a_finished_or_left_game_is_not_offered(self):
        from ui.app import _running_game
        a, b = Player(), Player()
        room_id = a.post("/api/rooms/invite").get_json()["room_id"]
        b.post(f"/api/rooms/{room_id}/join")
        web.GameManager.create_mp(room_id, 11, app.game_store, 0)
        blob = app.game_store.get(room_id)
        blob["status"] = "match_over"
        app.game_store.set(room_id, blob)
        self.assertIsNone(_running_game(a.guest_id))
        blob["status"] = "active"
        for pl in blob["players"]:
            if pl.get("guest_id") == a.guest_id:
                pl.update(guest_id="bot", is_bot=True)                # a left: a bot took the seat
        app.game_store.set(room_id, blob)
        self.assertIsNone(_running_game(a.guest_id))
