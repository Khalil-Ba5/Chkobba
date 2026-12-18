"""Home page UX (Part 2): footer on public pages, legal placeholders, the
"first goals" for new players, and the players-online pill in the online card."""
from __future__ import annotations

import os
import re
import unittest
from unittest import mock

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from engine.game_state import Card, GameState, PlayerState, Rank, Suit
from services import stats


def _record(gid, n, result="L", feats=None, abandoned=False, mode="solo", category="bot"):
    return stats.record_game(gid, match_key=f"k-{gid}-{n}", mode=mode, category=category,
                             opponents=["Bot"], my_score=5, opp_score=11, result=result,
                             abandoned=abandoned, feats=feats)


class FooterTests(WebTestCase):
    PAGES = ("/", "/lobby", "/profile", "/rules", "/impressum", "/privacy", "/terms")

    def test_every_public_page_has_the_footer(self):
        p = Player()
        for path in self.PAGES:
            r = p.http.get(path)
            self.assertEqual(r.status_code, 200, path)
            html = r.get_data(as_text=True)
            self.assertIn('class="site-footer"', html, path)
            for link in ("/impressum", "/privacy", "/terms", "mailto:", "data-footer-lang"):
                self.assertIn(link, html, (path, link))

    def test_legal_pages_have_their_texts(self):            # the texts: tests/test_legal.py
        p = Player()
        for kind in ("impressum", "privacy", "terms"):
            html = p.http.get(f"/{kind}").get_data(as_text=True)
            self.assertIn(f'id="legal-{kind}"', html, kind)
            self.assertNotIn("Content coming soon.", html, kind)

    def test_social_links_hidden_until_configured(self):
        p = Player()
        html = p.http.get("/rules").get_data(as_text=True)
        self.assertRegex(html, r'class="footer-social"[^>]*hidden')
        with mock.patch.dict(os.environ, {"SOCIAL_INSTAGRAM": "https://instagram.com/x"}):
            html = p.http.get("/rules").get_data(as_text=True)
        self.assertNotRegex(html, r'class="footer-social"[^>]*hidden')
        self.assertIn("https://instagram.com/x", html)

    def test_the_game_board_has_no_footer(self):
        p = Player()
        p.http.post("/start", data={"target_score": 11, "_csrf_token": p.csrf})
        html = p.http.get("/").get_data(as_text=True)
        self.assertNotIn('class="site-footer"', html)


class FirstGoalsTests(WebTestCase):
    def test_new_player_sees_goals_not_empty_stats(self):
        p = Player()
        html = p.http.get("/").get_data(as_text=True)
        self.assertIn('id="first-goals"', html)
        self.assertNotIn('class="stat-grid"', html)
        self.assertNotIn('class="panel recent-panel"', html)
        self.assertEqual(html.count('class="goal"'), 3)

    def test_goals_are_ticked_from_any_mode(self):
        p = Player()
        _record(p.guest_id, 1, "L", feats={"chk": 2, "haya": 0, "berm": 1})
        self.assertEqual(stats.goals(p.guest_id), {"win": False, "chkobba": True, "haya": False})
        _record(p.guest_id, 2, "W", feats={"chk": 0, "haya": 1, "berm": 0}, mode="1v1", category="online")
        self.assertEqual(stats.goals(p.guest_id), {"win": True, "chkobba": True, "haya": True})
        html = p.http.get("/").get_data(as_text=True)
        self.assertEqual(html.count("goal goal-done"), 3)

    def test_normal_stats_after_three_finished_games(self):
        p = Player()
        _record(p.guest_id, 1)
        _record(p.guest_id, 2)
        _record(p.guest_id, 3, abandoned=True)          # left: not a finished game
        self.assertIn('id="first-goals"', p.http.get("/").get_data(as_text=True))
        _record(p.guest_id, 4)
        html = p.http.get("/").get_data(as_text=True)
        self.assertNotIn('id="first-goals"', html)
        self.assertIn('class="stat-grid"', html)
        self.assertIn('class="panel recent-panel"', html)

    def test_feats_are_stored_with_the_match(self):
        p = Player()
        _record(p.guest_id, 1, "W", feats={"chk": 3, "haya": 2, "berm": 1})
        from models.db import get_connection
        conn = get_connection()
        try:
            r = conn.execute("SELECT chkobbas, haya, bermilas FROM player_matches WHERE guest_id = ?",
                             (p.guest_id,)).fetchone()
        finally:
            conn.close()
        self.assertEqual(tuple(r), (3, 2, 1))


def _state(cap0, cap1, chk=(0, 0), n=2):
    players = [PlayerState(player_id=i) for i in range(n)]
    players[0].captured_cards = list(cap0)
    players[1].captured_cards = list(cap1)
    players[0].chkobbas, players[1].chkobbas = chk
    return GameState(players=players, table_cards=[], deck=[], current_player=0)


class RoundFeatsTests(unittest.TestCase):
    SEVEN_D = Card(Suit.DENARI, Rank.SEVEN)

    def test_one_v_one(self):
        sevens = [Card(s, Rank.SEVEN) for s in (Suit.CUPS, Suit.SWORDS)]
        st = _state([self.SEVEN_D, *sevens], [], chk=(1, 2))
        f = stats.round_feats(st)
        # (the Karta and the Dinari of the round: the daily missions read them)
        self.assertEqual(f[0], {"chk": 1, "haya": 1, "berm": 1, "karta": 1, "dinari": 1})
        self.assertEqual(f[1], {"chk": 2, "haya": 0, "berm": 0, "karta": 0, "dinari": 0})

    def test_totals_add_up_over_rounds(self):
        t = stats.add_feats(None, [{"chk": 1, "haya": 1, "berm": 0}, {"chk": 0, "haya": 0, "berm": 1}])
        t = stats.add_feats(t, [{"chk": 2, "haya": 0, "berm": 1}, {"chk": 1, "haya": 1, "berm": 0}])
        self.assertEqual(t, [{"chk": 3, "haya": 1, "berm": 1, "karta": 0, "dinari": 0},
                             {"chk": 1, "haya": 1, "berm": 1, "karta": 0, "dinari": 0}])

    def test_two_v_two_bermila_is_for_both_partners(self):
        players = [PlayerState(player_id=i) for i in range(4)]
        players[2].captured_cards = [Card(s, Rank.SEVEN) for s in (Suit.CUPS, Suit.SWORDS, Suit.CLUBS)]
        players[1].captured_cards = [self.SEVEN_D]
        st = GameState(players=players, table_cards=[], deck=[], current_player=0)
        f = stats.round_feats(st, team=True)
        self.assertEqual([x["berm"] for x in f], [1, 0, 1, 0])
        self.assertEqual([x["haya"] for x in f], [0, 1, 0, 0])


class OnlinePillTests(WebTestCase):
    def test_pill_sits_between_the_toggle_and_find_a_game(self):
        html = Player().http.get("/").get_data(as_text=True)
        card = re.search(r'data-card="online">(.*?)</article>', html, re.S).group(1)
        toggle, pill, find = (card.index(s) for s in ('play-card-toggle', 'id="online-pill"', 'id="find-game-btn"'))
        self.assertLess(toggle, pill)
        self.assertLess(pill, find)
        hero = re.search(r'<section class="home-hero">(.*?)</section>', html, re.S).group(1)
        self.assertNotIn("online-pill", hero)


if __name__ == "__main__":
    unittest.main()


class GameFeatsTests(WebTestCase):
    """The game classes add each round's feats up and keep them across a save."""

    def test_solo_and_1v1_session(self):
        gm = web.GameManager()
        gm.start_game(11)
        gm.state = _state([RoundFeatsTests.SEVEN_D], [], chk=(2, 0))
        gm._finish_round()
        self.assertEqual(gm.match_feats[0]["chk"], 2)
        self.assertEqual(gm.match_feats[0]["haya"], 1)
        again = web.GameManager()
        again._restore_from_game_data(gm._build_game_data())
        self.assertEqual(again._feats(0), {"chk": 2, "haya": 1, "berm": 0, "karta": 1, "dinari": 1})

    def test_team_game_keeps_feats_in_its_blob(self):
        g = web.TeamGame("feats-room")
        g.state = GameState(players=[PlayerState(player_id=i) for i in range(4)], table_cards=[], deck=[])
        g.state.players[2].chkobbas = 1
        g._finish_round()
        back = web.TeamGame.from_blob("feats-room", g._blob())
        self.assertEqual(back.match_feats[2]["chk"], 1)
