"""The computer's move search runs off the event loop (services/off_loop.py)."""
import os
import subprocess
import sys
import textwrap
import unittest
from unittest import mock

from services import off_loop

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Under eventlet: a green timer must keep waking while a CPU-heavy call runs.
PROBE = textwrap.dedent("""
    import eventlet; eventlet.monkey_patch()
    import sys, time
    sys.path.insert(0, %r)
    from services import off_loop

    def busy():
        t = time.perf_counter(); n = 0
        while time.perf_counter() - t < 0.4: n += 1
        return n

    def ticks(call):
        out = []
        def probe():
            for _ in range(200):
                eventlet.sleep(0.01); out.append(1)
        p = eventlet.spawn(probe); eventlet.sleep(0)
        assert call() > 0
        n = len(out); p.kill(); return n

    print(ticks(lambda: busy()), ticks(lambda: off_loop.run(busy)))
""") % ROOT


# Under eventlet: searches started together run one at a time.
SERIAL = textwrap.dedent("""
    import eventlet; eventlet.monkey_patch()
    import sys, time
    sys.path.insert(0, %r)
    from eventlet import patcher
    from services import off_loop
    real = patcher.original("threading")
    lock, now, most = real.Lock(), [0], [0]

    def busy():
        with lock:
            now[0] += 1; most[0] = max(most[0], now[0])
        t = time.perf_counter()
        while time.perf_counter() - t < 0.05: pass
        with lock: now[0] -= 1
        return 1

    gs = [eventlet.spawn(off_loop.run, busy) for _ in range(4)]
    print(sum(g.wait() for g in gs), most[0], sys.getswitchinterval())
""") % ROOT


class OffLoopTests(unittest.TestCase):
    def test_under_eventlet_searches_run_one_at_a_time(self):
        r = subprocess.run([sys.executable, "-c", SERIAL], capture_output=True, text=True, timeout=60, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        done, most, switch = r.stdout.split()
        self.assertEqual((int(done), int(most)), (4, 1))
        self.assertEqual(float(switch), off_loop.SWITCH_INTERVAL_S)

    def test_without_eventlet_the_call_is_made_directly(self):
        self.assertEqual(off_loop.run(lambda a, b=0: a + b, 2, b=3), 5)

    def test_errors_reach_the_caller(self):
        def boom():
            raise ValueError("no move")
        with self.assertRaises(ValueError):
            off_loop.run(boom)

    def test_under_eventlet_other_players_keep_being_served(self):
        r = subprocess.run([sys.executable, "-c", PROBE], capture_output=True, text=True, timeout=60, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        on_loop, off = map(int, r.stdout.split())
        self.assertEqual(on_loop, 0)        # the loop was stopped for the whole 0.4 s
        self.assertGreaterEqual(off, 5)     # it kept running (about 40 ticks)

    def test_the_search_gets_a_private_copy_of_the_game(self):
        from engine.game_state import create_initial_state
        from ui import app as appmod
        state = create_initial_state(seed=3)
        seen = []

        def fake_run(fn, st, **kw):
            seen.append(st)
            return fn(st, **kw)

        with mock.patch.object(appmod.off_loop, "run", side_effect=fake_run):
            move = appmod._choose_bot_move(state, "easy")
        self.assertIsNot(seen[0], state)
        self.assertIn(move, state.legal_moves())   # the copy's move plays on the real game


if __name__ == "__main__":
    unittest.main()
