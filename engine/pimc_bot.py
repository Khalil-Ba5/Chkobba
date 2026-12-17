"""Perfect-Information Monte Carlo (PIMC) bot for Tunisian Chkobba.

Idea
----
The opponent's hand and the deck order are hidden. PIMC handles this by
*determinizing*: sample a concrete world consistent with everything the bot can
see (its own hand, the table, both capture piles), then solve that world as if it
were perfect information. Averaging the result over many determinizations gives a
robust move choice without ever peeking at the real hidden cards.

Each determinized world is searched with depth-limited alpha-beta minimax. Leaves
are scored with an estimate of the final **round points** (cards majority, denari
majority, the 7 of denari, barmila on 7s/6s, and chkobbas) — i.e. the bot plans
toward the real objective, not a proxy. Terminal nodes use the exact
``round_points`` from the engine, so endgame play (where little is hidden) is
effectively solved.

Public API
----------
``get_pimc_move(state, difficulty="medium", ...) -> Move``
plugs in wherever ``get_heuristic_move`` is used (same signature shape).
"""
from __future__ import annotations

import itertools
import math
import random
from typing import Callable, Dict, List, Optional

from engine.game_state import GameState, Move, Card, Suit, Rank, full_deck
from engine.heuristic_bot import get_hidden_card_pool

_SEVEN = Rank.SEVEN
_SIX = Rank.SIX
_DENARI = Suit.DENARI
_SETTEBELLO = Card(Suit.DENARI, Rank.SEVEN)
_INF = float("inf")

# When the number of unseen cards is small enough that the count of possible
# opponent hands ≤ this, switch from random sampling to *exact* enumeration of
# every consistent opponent hand (no Monte-Carlo noise). Triggers in the last
# couple of hands; the final hand collapses to a single world, so it's also
# cheaper there than redundantly sampling it N times.
_EXACT_ENUM_LIMIT = 120

# Difficulty presets: determinizations, search depth (plies), and exploration
# noise (probability of not taking the top move — keeps weaker levels beatable).
DIFFICULTY = {
    "easy":   {"n": 6,  "depth": 2, "noise": 0.45},
    "medium": {"n": 22, "depth": 5, "noise": 0.08},
    "hard":   {"n": 40, "depth": 6, "noise": 0.00},
}


# ── Leaf evaluation: estimate of final round-point differential (seat − opp) ──
def _count_suit(cards: List[Card], suit: Suit) -> int:
    return sum(1 for c in cards if c.suit == suit)


def _count_rank(cards: List[Card], rank: Rank) -> int:
    return sum(1 for c in cards if c.rank == rank)


def _lead_signal(diff: int, undecided: int) -> float:
    """Map a current lead in a scoring category to roughly [-1, 1].

    If nothing is undecided the category is locked (±1 / 0). Otherwise confidence
    grows with the lead relative to how many cards in that category remain to be
    won — a 2-card lead means more when little is left to capture.
    """
    if undecided <= 0:
        return 1.0 if diff > 0 else (-1.0 if diff < 0 else 0.0)
    return math.tanh(diff / math.sqrt(undecided))


def _team_pools(state: GameState, seat: int):
    """(my_team_cards, opp_team_cards, my_team_chk, opp_team_chk).

    Teams are seat parity (seat % 2). In a 2-player game each "team" is just
    the individual player, so 1v1 behavior is unchanged.
    """
    mine, theirs = [], []
    chk_m = chk_o = 0
    my_team = seat % 2
    for p in state.players:
        if p.player_id % 2 == my_team:
            mine.extend(p.captured_cards); chk_m += p.chkobbas
        else:
            theirs.extend(p.captured_cards); chk_o += p.chkobbas
    return mine, theirs, chk_m, chk_o


def _leaf_eval(state: GameState, seat: int) -> float:
    """Approximate expected final round-point differential from a non-terminal leaf."""
    mc, oc, chk_m, chk_o = _team_pools(state, seat)
    s = 0.0

    # Chkobbas are already banked.
    s += chk_m - chk_o

    # 7 of denari (1 point, decisive once captured).
    if _SETTEBELLO in mc:
        s += 1.0
    elif _SETTEBELLO in oc:
        s -= 1.0

    # Most cards (40 total).
    s += 0.7 * _lead_signal(len(mc) - len(oc), 40 - len(mc) - len(oc))

    # Most denari (10 total).
    md, od = _count_suit(mc, _DENARI), _count_suit(oc, _DENARI)
    s += 0.7 * _lead_signal(md - od, 10 - md - od)

    # Barmila: 3+ sevens wins; else 3+ sixes; else 0.
    m7, o7 = _count_rank(mc, _SEVEN), _count_rank(oc, _SEVEN)
    if m7 >= 3:
        s += 1.0
    elif o7 >= 3:
        s -= 1.0
    else:
        s += 0.5 * _lead_signal(m7 - o7, 4 - m7 - o7)
        m6, o6 = _count_rank(mc, _SIX), _count_rank(oc, _SIX)
        s += 0.15 * _lead_signal(m6 - o6, 4 - m6 - o6)

    return s


def _round_diff(state: GameState, seat: int) -> float:
    # team_round_points reduces to round_points for 2 players (singleton teams).
    pts = state.team_round_points()
    t = seat % 2
    return float(pts[t] - pts[1 - t])


# ── Move ordering (cheap) — improves alpha-beta pruning ──────────────────────
def _order_key(state: GameState, m: Move) -> int:
    if not m.is_capture:
        return 0
    k = 1 + len(m.captured_cards)
    for c in (m.played_card, *m.captured_cards):
        if c == _SETTEBELLO:
            k += 10
        if c.rank == _SEVEN:
            k += 3
        if c.suit == _DENARI:
            k += 1
    if len(state.table_cards) == len(m.captured_cards):  # would be a chkobba
        k += 8
    return k


def _after(state: GameState, move: Move) -> GameState:
    """Successor state for a move already known to be legal."""
    child = state.clone()
    child.apply_move(move, validate=False)
    return child


# ── Depth-limited alpha-beta over a determinized (perfect-info) world ────────
def _search(state: GameState, seat: int, depth: int, alpha: float, beta: float) -> float:
    if state.is_round_over:
        return _round_diff(state, seat)
    if depth <= 0:
        return _leaf_eval(state, seat)

    moves = state.legal_moves()
    moves.sort(key=lambda m: _order_key(state, m), reverse=True)

    # Team minimax: teammates (same seat parity) maximize the team differential,
    # opponents minimize. For 2 players this is exactly current == seat.
    if state.current_player % 2 == seat % 2:
        best = -_INF
        for m in moves:
            v = _search(_after(state, m), seat, depth - 1, alpha, beta)
            if v > best:
                best = v
            if best > alpha:
                alpha = best
            if alpha >= beta:
                break
        return best

    best = _INF  # opponent minimizes
    for m in moves:
        v = _search(_after(state, m), seat, depth - 1, alpha, beta)
        if v < best:
            best = v
        if best < beta:
            beta = best
        if alpha >= beta:
            break
    return best


# ── Determinization: a concrete world consistent with what the bot sees ──────
def _hidden_pool(state: GameState, viewer: int) -> List[Card]:
    """Cards the viewer cannot see: everyone else's hands + the deck.

    N-player generalization of heuristic_bot.get_hidden_card_pool (which assumes
    exactly one opponent). Visible: own hand, the table, and ALL capture piles.
    """
    seen = set(state.players[viewer].hand)
    seen.update(state.table_cards)
    for p in state.players:
        seen.update(p.captured_cards)
    return [c for c in full_deck() if c not in seen]


def _build_world(state: GameState, bot_seat: int, opp_hand, deck) -> GameState:
    """Clone the state, then plant a concrete opponent hand + deck order.

    (2-player path.) The bot's own hand, the table, and the capture piles are
    left exactly as they really are — only the hidden cards are filled in.
    """
    world = state.clone()
    world.players[1 - bot_seat].hand = list(opp_hand)
    world.deck = list(deck)
    return world


def _determinize(state: GameState, bot_seat: int, rng: random.Random) -> GameState:
    """One randomly sampled world consistent with what the bot can see.

    Fills every other player's hand (their true sizes are public) from the
    hidden pool, and the rest becomes the deck in a random order.
    """
    pool = _hidden_pool(state, bot_seat)
    rng.shuffle(pool)
    world = state.clone()
    k = 0
    for p in world.players:
        if p.player_id == bot_seat:
            continue
        n = len(p.hand)
        p.hand = pool[k:k + n]
        k += n
    world.deck = pool[k:]
    return world


def _enumerate_worlds(state: GameState, bot_seat: int, rng: random.Random,
                      max_enum: int) -> Optional[List[GameState]]:
    """Every consistent opponent hand, each with a sampled deck order.

    Returns ``None`` (caller should sample instead) when the unseen pool is too
    large to enumerate. The opponent's *current* hand — the cards that drive its
    immediate replies — is covered exhaustively; the remaining hidden cards (the
    deck, which only matters for future deals) get one random order per hand.

    2-player only: with 3 hidden hands (2v2) enumeration is combinatorial, so
    team games always sample.
    """
    if len(state.players) != 2:
        return None
    pool = list(get_hidden_card_pool(state, viewer=bot_seat))
    hand_size = len(state.players[1 - bot_seat].hand)
    if hand_size == 0:
        rng.shuffle(pool)
        return [_build_world(state, bot_seat, [], pool)]
    if math.comb(len(pool), hand_size) > max_enum:
        return None
    worlds: List[GameState] = []
    pool_set = pool
    for opp_hand in itertools.combinations(pool_set, hand_size):
        rest = [c for c in pool_set if c not in opp_hand]
        rng.shuffle(rest)
        worlds.append(_build_world(state, bot_seat, opp_hand, rest))
    return worlds


class SearchStopped(Exception):
    """get_pimc_move gave up because ``should_stop()`` said so."""


def get_pimc_move(
    state: GameState,
    *,
    difficulty: str = "medium",
    n_determinizations: Optional[int] = None,
    depth: Optional[int] = None,
    exact_limit: Optional[int] = None,
    seed: Optional[int] = None,
    verbose: bool = False,
    should_stop: Optional[Callable[[], bool]] = None,
) -> Move:
    """Choose a move by averaging depth-limited search over sampled worlds.

    ``exact_limit`` overrides the exact-enumeration threshold (0 disables exact
    mode, forcing pure sampling — handy for A/B comparison).

    ``should_stop``, if given, is asked after each (world, move) search; when
    it answers True the search raises ``SearchStopped`` (the server's time
    cap, services/computer_move.py). It never changes a finished result.
    """
    moves = state.legal_moves()
    if not moves:
        raise ValueError("No legal moves available")
    if len(moves) == 1:
        return moves[0]

    cfg = DIFFICULTY.get(difficulty, DIFFICULTY["medium"])
    n = n_determinizations if n_determinizations is not None else cfg["n"]
    base_depth = depth if depth is not None else cfg["depth"]
    enum_limit = _EXACT_ENUM_LIMIT if exact_limit is None else exact_limit
    noise = cfg["noise"]
    bot = state.current_player
    rng = random.Random(seed)

    # Late game (little hidden) → deepen so the search reaches terminal and plays
    # the endgame essentially exactly; the tree is tiny there so it stays cheap.
    # 2v2 trees are bushier (4 hands), so deepen later and less aggressively.
    remaining = len(state.deck) + sum(len(p.hand) for p in state.players)
    if len(state.players) == 2:
        eff_depth = max(base_depth, 16) if remaining <= 10 else base_depth
    else:
        eff_depth = max(base_depth, 12) if remaining <= 8 else base_depth

    # Exact mode: enumerate every possible opponent hand when the unseen pool is
    # small enough; otherwise fall back to random determinization sampling.
    worlds = _enumerate_worlds(state, bot, rng, enum_limit) if enum_limit > 0 else None
    exact = worlds is not None
    if not exact:
        worlds = [_determinize(state, bot, rng) for _ in range(n)]

    totals: Dict[Move, float] = {m: 0.0 for m in moves}
    for world in worlds:
        for m in moves:
            totals[m] += _search(_after(world, m), bot, eff_depth - 1, -_INF, _INF)
            if should_stop is not None and should_stop():
                raise SearchStopped()

    denom = len(worlds)
    scored = sorted(((totals[m] / denom, m) for m in moves), key=lambda x: x[0], reverse=True)

    if verbose:
        print(f"  [{'EXACT ' + str(denom) + ' worlds' if exact else 'sampled ' + str(denom)}]")
        for val, m in scored:
            cap = (" +" + ",".join(str(c) for c in m.captured_cards)) if m.is_capture else " (table)"
            print(f"  {m.played_card}{cap}: {val:+.3f}")

    # Difficulty noise: occasionally pick the 2nd-best so weaker levels are beatable.
    if noise > 0 and len(scored) > 1 and rng.random() < noise:
        return scored[1][1]

    best_val = scored[0][0]
    tied = [m for v, m in scored if abs(v - best_val) < 1e-9]
    return rng.choice(tied) if len(tied) > 1 else scored[0][1]
