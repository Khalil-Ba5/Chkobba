"""The rules engine (engine/game_state.py) and the match target, one rule per test.

These tests describe the rules as the engine plays them today. They were
written to check the engine, not to change it: anything that looked doubtful
is listed in REPORT.md for a decision.
"""
from __future__ import annotations

import unittest
from unittest import mock

from engine.game_state import Card, GameState, Move, PlayerState, Rank, Suit, full_deck, tunisian_barmila_points

D, C, S, B = Suit.DENARI, Suit.CUPS, Suit.SWORDS, Suit.CLUBS


def k(rank: int, suit: Suit = B) -> Card:
    return Card(suit, Rank(rank))


def state(hands, table, deck=(), current=0, last_capturer=None) -> GameState:
    players = [PlayerState(player_id=i, hand=list(h)) for i, h in enumerate(hands)]
    return GameState(players=players, table_cards=list(table), deck=list(deck),
                     current_player=current, last_capturer=last_capturer)


def moves_for(st: GameState, card: Card) -> set[tuple]:
    return {tuple(sorted(map(str, m.captured_cards))) for m in st.legal_moves() if m.played_card == card}


def ended(piles: list[list[Card]], chkobbas=(0, 0)) -> GameState:
    """A finished round where seat i captured piles[i]."""
    st = state([[] for _ in piles], [])
    for p, pile, n in zip(st.players, piles, list(chkobbas) + [0] * (len(piles) - len(chkobbas))):
        p.captured_cards = list(pile)
        p.chkobbas = n
    return st


def rest(*taken: list[Card]) -> list[Card]:
    used = {c for pile in taken for c in pile}
    return [c for c in full_deck() if c not in used]


class CaptureTests(unittest.TestCase):
    def test_equal_value_card_has_priority_over_a_sum(self):
        seven = k(7, C)
        st = state([[seven], [k(1)]], [k(3), k(4), k(7, S)])
        self.assertEqual(moves_for(st, seven), {(str(k(7, S)),)}, "only the 7, never 3+4")

    def test_several_equal_cards_the_player_picks_one(self):
        five = k(5, C)
        st = state([[five], [k(1)]], [k(5, S), k(5, D), k(2), k(3)])
        self.assertEqual(moves_for(st, five), {(str(k(5, S)),), (str(k(5, D)),)})

    def test_sum_captures_every_combination(self):
        king = k(10, C)
        st = state([[king], [k(1)]], [k(1, S), k(2, S), k(3, S), k(4, S), k(6, S)])
        self.assertEqual(moves_for(st, king), {
            tuple(sorted(map(str, combo))) for combo in (
                [k(1, S), k(2, S), k(3, S), k(4, S)], [k(4, S), k(6, S)], [k(1, S), k(3, S), k(6, S)])})

    def test_face_cards_count_8_9_10(self):
        knight, jack = k(8, C), k(9, C)
        st = state([[knight, jack], [k(1)]], [k(5, S), k(3, S), k(4, S)])
        self.assertEqual(moves_for(st, knight), {tuple(sorted(map(str, [k(5, S), k(3, S)])))})
        self.assertEqual(moves_for(st, jack), {tuple(sorted(map(str, [k(5, S), k(4, S)])))})

    def test_capture_is_forced_for_the_card_played(self):
        three = k(3, C)
        st = state([[three, k(9, C)], [k(1)]], [k(3, S), k(2, S)])
        self.assertNotIn((), moves_for(st, three), "a 3 that can take cannot be laid down")
        with self.assertRaises(ValueError):
            st.apply_move(Move(three, ()))
        # The engine still lets the player lay down another card that takes nothing.
        self.assertEqual(moves_for(st, k(9, C)), {()})

    def test_no_capture_lays_the_card_on_the_table(self):
        st = state([[k(9, C)], [k(1)]], [k(2, S)])
        st.apply_move(Move(k(9, C), ()))
        self.assertIn(k(9, C), st.table_cards)


class ChkobbaTests(unittest.TestCase):
    def test_clearing_the_table_is_a_chkobba(self):
        st = state([[k(5, C), k(1, C)], [k(2)]], [k(5, S)], deck=[k(3), k(4)])
        st.apply_move(Move(k(5, C), (k(5, S),)))
        self.assertEqual(st.players[0].chkobbas, 1)

    def test_clearing_with_the_last_card_of_a_deal_still_counts(self):
        st = state([[k(5, C)], []], [k(5, S)], deck=[k(1), k(2), k(3), k(4), k(6), k(7, C)])
        st.apply_move(Move(k(5, C), (k(5, S),)))
        self.assertEqual(st.players[0].chkobbas, 1, "only the last card of the ROUND is excluded")

    def test_no_chkobba_with_the_last_card_of_the_round(self):
        st = state([[k(5, C)], []], [k(5, S)])
        st.apply_move(Move(k(5, C), (k(5, S),)))
        self.assertEqual(st.players[0].chkobbas, 0)
        self.assertEqual(len(st.players[0].captured_cards), 2, "the capture itself stands")

    def test_2v2_last_card_of_the_round_is_not_a_chkobba_either(self):
        st = state([[], [], [], [k(4, C)]], [k(4, S)], current=3)
        st.apply_move(Move(k(4, C), (k(4, S),)))
        self.assertEqual(st.players[3].chkobbas, 0)


class SweepTests(unittest.TestCase):
    def test_table_left_at_the_end_goes_to_the_last_capturer(self):
        st = state([[k(9, C)], []], [k(1, S), k(2, S)], last_capturer=1)
        st.apply_move(Move(k(9, C), ()))
        self.assertTrue(st.is_round_over)
        self.assertEqual(st.table_cards, [])
        self.assertEqual(set(st.players[1].captured_cards), {k(1, S), k(2, S), k(9, C)})
        self.assertEqual(st.round_end_sweep[0], 1)

    def test_2v2_sweep_goes_to_the_last_capturing_seat(self):
        st = state([[], [], [], [k(9, C)]], [k(1, S)], current=3, last_capturer=2)
        st.apply_move(Move(k(9, C), ()))
        self.assertEqual(set(st.players[2].captured_cards), {k(1, S), k(9, C)})


class ScoringTests(unittest.TestCase):
    def test_karta_most_cards(self):
        a = [k(1, B), k(2, B), k(3, B)]
        b = [k(4, B)]
        self.assertEqual(ended([a, b]).round_points(), [1, 0])

    def test_dinari_most_denari(self):
        a = [k(1, D), k(2, D)]
        b = [k(3, D), k(4, B), k(5, B)]          # more cards, fewer denari
        self.assertEqual(ended([a, b]).round_points(), [1, 1])

    def test_7aya(self):
        a = [k(7, D)]
        b = [k(1, B)]
        # 1-1 cards (no point), denari 1-0, the 7aya; one seven is no bermila.
        self.assertEqual(ended([a, b]).round_points(), [2, 0])

    def test_chkobbas_add_one_point_each(self):
        self.assertEqual(ended([[], []], chkobbas=(2, 1)).round_points(), [2, 1])

    def test_bermila_three_or_four_sevens(self):
        sevens = [k(7, s) for s in (C, S, B)]
        self.assertEqual(tunisian_barmila_points(sevens, [k(7, D)]), (1, 0))
        self.assertEqual(tunisian_barmila_points([], [k(7, s) for s in (D, C, S, B)]), (0, 1))

    def test_bermila_two_two_is_decided_by_the_sixes(self):
        a = [k(7, C), k(7, S), k(6, C), k(6, S), k(6, B)]
        b = [k(7, D), k(7, B), k(6, D)]
        self.assertEqual(tunisian_barmila_points(a, b), (1, 0))
        self.assertEqual(tunisian_barmila_points(b, a), (0, 1))

    def test_bermila_two_two_and_two_two_nobody(self):
        a = [k(7, C), k(7, S), k(6, C), k(6, S)]
        b = [k(7, D), k(7, B), k(6, D), k(6, B)]
        self.assertEqual(tunisian_barmila_points(a, b), (0, 0))

    def test_a_tie_in_every_category_gives_no_point(self):
        """20-20 cards, 5-5 denari, 2-2 sevens, 2-2 sixes: only the 7aya scores."""
        a = [k(1, D), k(2, D), k(3, D), k(4, D), k(7, D), k(7, C), k(6, C), k(6, S)]
        b = [k(5, D), k(6, D), k(8, D), k(9, D), k(10, D), k(7, S), k(7, B), k(6, B)]
        others = rest(a, b)
        a, b = a + others[:12], b + others[12:]
        self.assertEqual((len(a), len(b)), (20, 20))
        self.assertEqual(ended([a, b]).round_points(), [1, 0])

    def test_one_side_takes_everything(self):
        self.assertEqual(ended([full_deck(), []]).round_points(), [4, 0])


class EveryCardIsTakenTests(unittest.TestCase):
    def test_every_round_ends_with_all_40_cards_taken(self):
        """Why a Bermila 2-1 split cannot happen (engine/game_state.py): some card is
        always taken, and the last capturer gets what is left on the table."""
        import random as _random
        from engine.game_state import create_initial_state, create_team_initial_state
        for seed in range(300):
            st = create_team_initial_state(seed=seed, opener=seed % 4) if seed % 2 else create_initial_state(seed=seed)
            rng = _random.Random(seed)
            while not st.is_round_over:
                st.apply_move(rng.choice(st.legal_moves()))
            taken = [c for p in st.players for c in p.captured_cards]
            self.assertEqual(len(taken), 40, f"seed {seed}")
            self.assertEqual(st.table_cards, [])
            self.assertEqual(sum(1 for c in taken if c.rank == Rank.SEVEN), 4)


class TeamScoringTests(unittest.TestCase):
    def test_partners_pool_their_cards(self):
        # Seats 0 and 2 are a team, 1 and 3 the other.
        piles = [[k(7, D), k(7, C)], [k(1, B), k(2, B)], [k(7, S), k(1, D)], [k(3, B)]]
        st = ended(piles, chkobbas=(1, 0, 1, 2))
        # team 0: 4 cards, 2 denari, 7aya, 3 sevens (bermila), 2 chkobbas
        # team 1: 3 cards, 0 denari, 2 chkobbas
        self.assertEqual(st.team_round_points(), [2 + 1 + 1 + 1 + 1, 2])

    def test_team_ties_give_no_point(self):
        piles = [[k(1, D)], [k(2, D)], [k(1, B)], [k(2, B)]]
        self.assertEqual(ended(piles).team_round_points(), [0, 0])


class MatchTargetTests(unittest.TestCase):
    def manager(self, scores, piles, target=11):
        import ui.app as web
        m = web.GameManager()
        m.mode = "1v1"
        m.target_score = target
        m.match_scores = list(scores)
        m.state = ended(piles)
        for name in ("_persist_match", "_record_stats_match_over", "save"):
            p = mock.patch.object(m, name, lambda *a, **kw: None)
            p.start()
            self.addCleanup(p.stop)
        m._finish_round()
        return m, web.GamePhase

    def test_reaching_the_target_ends_the_match(self):
        m, P = self.manager([9, 4], [[k(7, D), k(1, D)], []])      # +3 → 12
        self.assertEqual(m.phase, P.MATCH_OVER)
        self.assertEqual(m.match_winner, 0)

    def test_below_the_target_the_match_goes_on(self):
        m, P = self.manager([5, 4], [[k(7, D)], []])
        self.assertEqual(m.phase, P.ROUND_OVER)

    def test_both_over_the_target_the_higher_wins(self):
        # seat 0: karta (2 cards to 1) → 11; seat 1: dinari + 7aya → 12
        m, P = self.manager([10, 10], [[k(1, B), k(2, B)], [k(7, D)]])
        self.assertEqual(m.match_scores, [11, 12])
        self.assertEqual(m.phase, P.MATCH_OVER)
        self.assertEqual(m.match_winner, 1)

    def test_a_tie_at_the_target_plays_another_round(self):
        m, P = self.manager([10, 11], [[k(1, B), k(2, B)], [k(5, B)]])   # karta → 11-11
        self.assertEqual(m.match_scores, [11, 11])
        self.assertEqual(m.phase, P.ROUND_OVER, "11-11: one more round")
        self.assertIsNone(m.match_winner)

    def test_team_match_target(self):
        import ui.app as web
        g = web.TeamGame("rules-team")
        g.target = 11
        g.match_scores = [10, 3]
        g.state = ended([[k(1, B), k(2, B)], [], [], []])
        with mock.patch.object(g, "record_stats", lambda *a, **kw: None):
            g._finish_round()
        self.assertEqual(g.match_scores, [11, 3])
        self.assertTrue(g.match_over)
        self.assertEqual(g.match_winner, 0)
        g2 = web.TeamGame("rules-team2")
        g2.target, g2.match_scores = 11, [10, 11]
        g2.state = ended([[k(1, B), k(2, B)], [], [], []])
        with mock.patch.object(g2, "record_stats", lambda *a, **kw: None):
            g2._finish_round()
        self.assertFalse(g2.match_over, "11-11 in 2v2: one more round")


if __name__ == "__main__":
    unittest.main()
