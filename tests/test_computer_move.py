"""The computer's move has a hard time cap (services/computer_move.py)."""
import os
import subprocess
import sys
import textwrap
import time
import unittest
from unittest import mock

from engine.game_state import create_initial_state
from engine.pimc_bot import SearchStopped, get_pimc_move
from services import computer_move

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    from eventlet import patcher
    _real_sleep = patcher.original("time").sleep
except ImportError:
    _real_sleep = time.sleep


def _state_with_choices(seed=0):
    """A fresh deal where the computer (seat 1) has more than one legal move."""
    s = create_initial_state(seed=seed)
    s.apply_move(s.legal_moves()[0])
    s.deal_if_needed()
    assert s.current_player == 1 and len(s.legal_moves()) > 1
    return s


def _never_ending(state, *, difficulty, should_stop):
    """A search stuck in a loop: it only ever stops when asked to."""
    while True:
        _real_sleep(0.005)            # may run in a real thread (eventlet's tpool)
        if should_stop():
            raise SearchStopped()


# Under eventlet: the player's green thread is killed while the search runs;
# the search thread must then stop by itself, well before its 10 s cap.
ABANDONED = textwrap.dedent("""
    import eventlet; eventlet.monkey_patch()
    import sys, time
    sys.path.insert(0, %r)
    from eventlet import patcher
    from engine.game_state import create_initial_state
    from engine.pimc_bot import SearchStopped
    from services import computer_move
    real_time = patcher.original("time")
    beats, ended = [], []

    def stuck(state, *, difficulty, should_stop):
        try:
            while True:
                beats.append(1)
                real_time.sleep(0.005)          # a real sleep: this is a real thread
                if should_stop():
                    raise SearchStopped()
        finally:
            ended.append(real_time.monotonic())

    s = create_initial_state(seed=1)
    g = eventlet.spawn(computer_move.choose, s, "hard", search=stuck, max_s=10)
    eventlet.sleep(0.3)
    g.kill()
    t_kill = real_time.monotonic()
    for _ in range(100):
        if ended: break
        eventlet.sleep(0.02)
    n = len(beats); eventlet.sleep(0.3)
    print(bool(ended), round((ended[0] - t_kill) * 1000) if ended else -1, len(beats) - n)
""") % ROOT


class ComputerMoveCapTests(unittest.TestCase):
    def test_a_slow_search_is_stopped_and_a_simple_move_played(self):
        s = _state_with_choices()
        with mock.patch.object(computer_move.errors, "warn") as warn:
            t = time.monotonic()
            move = computer_move.choose(s, "hard", search=_never_ending, max_s=0.2)
            took = time.monotonic() - t
        self.assertIn(move, s.legal_moves())
        self.assertLess(took, 1.0)
        self.assertGreaterEqual(took, 0.2)
        warn.assert_called_once()
        ctx = warn.call_args[0][1]
        self.assertEqual(ctx["difficulty"], "hard")
        self.assertEqual(ctx["limit_ms"], 200)
        self.assertEqual(len(ctx["hands"]), 2)
        self.assertIn("table", ctx)

    def test_the_real_search_stops_when_asked(self):
        s = _state_with_choices()
        with self.assertRaises(SearchStopped):
            get_pimc_move(s, difficulty="hard", should_stop=lambda: True)

    def test_the_real_search_under_a_tiny_cap_still_answers_quickly(self):
        s = _state_with_choices(seed=4)
        with mock.patch.object(computer_move.errors, "warn"):
            t = time.monotonic()
            move = computer_move.choose(s, "hard", max_s=0.0001)
            self.assertLess(time.monotonic() - t, 1.0)
        self.assertIn(move, s.legal_moves())

    def test_a_normal_search_is_untouched(self):
        s = _state_with_choices(seed=2)
        with mock.patch.object(computer_move.errors, "warn") as warn:
            move = computer_move.choose(s, "easy")
        self.assertIn(move, s.legal_moves())
        warn.assert_not_called()

    def test_the_search_gets_a_private_copy_of_the_game(self):
        s = _state_with_choices(seed=3)
        seen = []

        def spy(state, *, difficulty, should_stop):
            seen.append(state)
            return get_pimc_move(state, difficulty=difficulty, should_stop=should_stop)

        move = computer_move.choose(s, "easy", search=spy)
        self.assertIsNot(seen[0], s)
        self.assertIn(move, s.legal_moves())      # the copy's move plays on the real game

    def test_the_cap_setting(self):
        for value, want in (("3.5", 3.5), ("0", computer_move.MIN_MAX_S), ("soon", computer_move.DEFAULT_MAX_S)):
            with mock.patch.dict(os.environ, {"CHKOBBA_COMPUTER_MAX_S": value}):
                self.assertEqual(computer_move.max_seconds(), want)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CHKOBBA_COMPUTER_MAX_S", None)
            self.assertEqual(computer_move.max_seconds(), 2.0)

    def test_an_abandoned_search_stops_by_itself(self):
        r = subprocess.run([sys.executable, "-c", ABANDONED], capture_output=True, text=True, timeout=60, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        ended, after_ms, beats_after = r.stdout.split()
        self.assertEqual(ended, "True")
        self.assertLess(int(after_ms), 500)         # stopped right after the player left
        self.assertEqual(int(beats_after), 0)       # and burns nothing any more

    def test_without_sentry_the_warning_is_skipped(self):
        from services import errors
        with mock.patch.object(errors, "enabled", return_value=False):
            self.assertFalse(errors.warn("x", {"a": 1}))


if __name__ == "__main__":
    unittest.main()
