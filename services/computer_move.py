"""The computer's move, with a hard time cap.

``choose`` runs the search (engine/pimc_bot.py) off the event loop
(services/off_loop.py) and stops it after ``CHKOBBA_COMPUTER_MAX_S`` seconds
(default 2), counted from when the move was asked for, so a search that
waited for another one also has less time. Past the cap:
- the search stops itself: it asks ``should_stop`` after each (world, move)
  it scores, and the deadline is checked there, in its own thread. So a
  search nobody waits for any more (the caller was killed) cannot go on
  burning the CPU: the caller's ``finally`` also raises the cancel flag;
- a simple legal move is played instead (the heuristic player for 1v1, the
  greedy one for 2v2, as on any search error);
- a Sentry warning is sent with the game state (cards only: no names, no ids).

Normal moves take far less: at 0.5 CPU, "hard" p95 178 ms, worst 357 ms
(REPORT.md, Part 5).
"""
from __future__ import annotations

import logging
import os
import time
from typing import Callable, Optional

from engine.heuristic_bot import get_heuristic_move
from engine.pimc_bot import SearchStopped, get_pimc_move
from engine.utils import card_to_str
from services import errors, off_loop

logger = logging.getLogger(__name__)

DEFAULT_MAX_S = 2.0
MIN_MAX_S = 0.05


def max_seconds() -> float:
    try:
        v = float(os.environ.get("CHKOBBA_COMPUTER_MAX_S", DEFAULT_MAX_S))
    except ValueError:
        v = DEFAULT_MAX_S
    return max(MIN_MAX_S, v)


class Stop:
    """The search's question "should I stop?": yes once cancelled or past the
    deadline. Read from the search thread, set from the caller's."""
    __slots__ = ("cancelled", "deadline", "asked")

    def __init__(self, deadline: float):
        self.cancelled = False
        self.deadline = deadline
        self.asked = 0

    def __call__(self) -> bool:
        self.asked += 1
        return self.cancelled or time.monotonic() >= self.deadline


def _state_context(state, difficulty: str, where: str, elapsed_s: float, limit_s: float) -> dict:
    cards = lambda cs: " ".join(card_to_str(c) for c in cs)  # noqa: E731
    return {
        "where": where, "difficulty": difficulty,
        "elapsed_ms": round(elapsed_s * 1000), "limit_ms": round(limit_s * 1000),
        "seat": state.current_player, "moves_played": len(state.move_history),
        "table": cards(state.table_cards), "deck_left": len(state.deck),
        "hands": [cards(p.hand) for p in state.players],
        "captured": [len(p.captured_cards) for p in state.players],
        "legal_moves": len(state.legal_moves()),
    }


def choose(state, difficulty: str, *, where: str = "1v1",
           fallback: Callable = get_heuristic_move,
           search: Callable = get_pimc_move, max_s: Optional[float] = None):
    """The computer's move for *state*; never takes much longer than the cap.
    Errors other than the cap reach the caller (which has its own fallback)."""
    limit = max_seconds() if max_s is None else max_s
    t0 = time.monotonic()
    stop = Stop(t0 + limit)
    try:
        return off_loop.run(search, state.clone(), difficulty=difficulty, should_stop=stop)
    except SearchStopped:
        elapsed = time.monotonic() - t0
        logger.warning("[computer] search stopped after %.2f s (cap %.2f s, %s, %s): simple move played",
                       elapsed, limit, where, difficulty)
        errors.warn("Computer search hit its time cap", _state_context(state, difficulty, where, elapsed, limit))
        return fallback(state)
    finally:
        stop.cancelled = True
