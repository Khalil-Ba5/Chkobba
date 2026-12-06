"""Unit tests for ui/static/js/server-clock.js (the turn countdown), run in
headless Chrome through tools/perf/harness.py. Skipped without Chrome."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "perf"))
SRC = open(os.path.join(ROOT, "ui", "static", "js", "server-clock.js"), encoding="utf-8").read()


def _chrome():
    import harness as H
    return H if os.path.exists(H.CHROME) else None


@unittest.skipUnless(_chrome(), "Chrome is not installed")
class ServerClockJsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.H = _chrome()
        cls.c = cls.H.browser(w=400, h=300)
        cls.c.js(SRC)

    @classmethod
    def tearDownClass(cls):
        cls.H.cleanup()

    def js(self, expr):
        return self.c.js("(function(C){ return %s; })(window.ChkClock)" % expr)

    def test_offset_from_one_round_trip(self):
        # Sent at 1000, answered at 1100: the server read 5050 halfway, at 1050.
        self.assertEqual(self.js("C.offsetFrom(1000, 5050, 1100)"), 4000)

    def test_shortest_round_trip_wins(self):
        samples = [{"rtt": 90, "offset": 120}, {"rtt": 12, "offset": -3000}, {"rtt": 40, "offset": 50}]
        self.assertEqual(self.js("C.pickOffset(%s)" % json.dumps(samples)), -3000)
        self.assertEqual(self.js("C.pickOffset([])"), 0)

    def test_seconds_left_use_the_server_deadline(self):
        # Deadline 10 000 (server); this device reads 2 000 and is 5 000 behind.
        self.assertEqual(self.js("C.leftAt(10000, 2000, 5000)"), 3)
        self.assertEqual(self.js("C.leftAt(10000, 9000, 5000)"), 0, "never below 0")

    def test_display_holds_at_total_and_rounds_up(self):
        d = self.js("C.display(15.2, 12)")
        self.assertEqual((d["secs"], d["frac"], d["urgent"]), (12, 1, False))
        self.assertEqual(self.js("C.display(11.2, 12).secs"), 12)
        self.assertEqual(self.js("C.display(0.01, 12).secs"), 1, "0 shows only at the deadline")
        d = self.js("C.display(0, 12)")
        self.assertEqual((d["secs"], d["urgent"]), (0, True))

    def test_deadline_is_absolute_and_ignores_when_it_arrives(self):
        turn = {"deadline_ms": 50000, "remaining": 13.4, "total": 12}
        self.assertEqual(self.js("C.deadlineFrom(%s, 1000, 0)" % json.dumps(turn)), 50000)
        self.assertEqual(self.js("C.deadlineFrom(%s, 9999, 777)" % json.dumps(turn)), 50000)
        # An older server: "remaining" anchored at receipt, in server time.
        self.assertEqual(self.js("C.deadlineFrom({remaining: 2.5, total: 12}, 1000, 400)"), 3900)

    def test_a_skewed_device_reaches_zero_at_the_server_deadline(self):
        """The device clock is 3 s ahead and the round trip is 80 ms. After the
        sync the countdown reaches 0 when the server's clock hits the deadline."""
        r = self.c.js("""(function(C){
            C._reset();
            var skew = 3000, rtt = 80, server0 = 1000000;            // server time at the sync
            // device time = server time + skew; the server answers halfway.
            C._take(server0 + skew - rtt / 2, server0, server0 + skew + rtt / 2);
            var deadline = server0 + 12000;
            var deviceAtDeadline = deadline + skew;
            var out = {offset: C.offset(),
                       at: C.leftAt(deadline, deviceAtDeadline, C.offset()),
                       before: C.leftAt(deadline, deviceAtDeadline - 150, C.offset()),
                       start: C.leftAt(deadline, server0 + skew, C.offset())};
            C._reset();
            return out;
        })(window.ChkClock)""")
        self.assertEqual(r["offset"], -3000)
        self.assertEqual(r["at"], 0)
        self.assertAlmostEqual(r["before"], 0.15, places=6)
        self.assertEqual(r["start"], 12)


if __name__ == "__main__":
    unittest.main()
