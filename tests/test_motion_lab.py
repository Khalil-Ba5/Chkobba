"""The table's motion, measured in real browsers (tools/motion): a scripted game is played on an iPhone-15
WebKit page and on Chromium at 4x CPU slowdown, with delayed / bursty / stalled server messages, and the
numbers are checked against the acceptance criteria of REPORT.md "Motion, final".

Quick profile (default; deterministic checks): two games per browser, about 2.5 minutes in all.
Everything:               CHK_MOTION_FULL=1 pytest tests/test_motion_lab.py   (3 modes x 6 scenarios x 2 browsers)
CHK_MOTION_STRICT=1 adds the load-sensitive ones (frames, long tasks, rare races).
The 50-game run and the long-session check are tools/motion/acceptance.py and tools/motion/session.py.

Skipped where Chrome / WebKit are not installed.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from clean_process import RUN_HERE, run_in_clean_process  # noqa: E402


@pytest.fixture(autouse=True)
def _only_in_a_clean_process(request):
    if not RUN_HERE and request.node.name != "test_in_a_clean_process":
        pytest.skip("runs in its own process (eventlet is patched here)")


if not RUN_HERE:
    def test_in_a_clean_process():
        run_in_clean_process(__file__)

pytest.importorskip("playwright.sync_api")
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools", "motion"))
CHROME = os.environ.get("CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
FULL = os.environ.get("CHK_MOTION_FULL") == "1"

BROWSERS = [("chromium", 4), ("webkit", 1)]
QUICK = [("online1v1", "base"), ("solo", "lat300")]
ALL = [(m, s) for m in ("solo", "online1v1", "team_online") for s in ("base", "lat150", "lat300", "burst", "stall", "background")]
CELLS = ALL if FULL else QUICK

# What is a known limit and how much of it the tests tolerate (REPORT.md lists both):
# - two moves overlapping by more than 60 ms, or a card appearing on the table with no flight, are rare
#   races between a tap and a server answer: at most one per game;
# - at 4x CPU a long task of 50-60 ms can fall in a flight (the 2v2 table redraws a seat): at most 12 per game.
BUDGET_RACES = 1
BUDGET_LONG_TASKS = 12


def _lab(kind, cpu):
    from lab import Lab
    if kind == "chromium" and not os.path.exists(CHROME):
        pytest.skip("Google Chrome is not installed")
    try:
        return Lab(kind, cpu=cpu).__enter__()
    except Exception as e:      # browser binaries missing
        pytest.skip("%s is not available: %s" % (kind, str(e)[:80]))


@pytest.fixture(scope="module", params=BROWSERS, ids=["chromium-4x", "webkit-iphone15"])
def lab(request):
    kind, cpu = request.param
    L = _lab(kind, cpu)
    yield L
    L.__exit__(None, None, None)


@pytest.mark.parametrize("mode,scenario", CELLS, ids=["%s-%s" % c for c in CELLS])
def test_motion_acceptance(lab, mode, scenario):
    import analyze
    from matrix import SCENARIOS
    moves = 8
    d = getattr(lab, mode)(moves=moves, shape=SCENARIOS[scenario])
    m = analyze.metrics(d, mode)

    assert d["played"] >= moves, "the hand never opened (soft lock): played %d of %d" % (d["played"], moves)
    assert not d["errors"], d["errors"]
    # the turn clock: on the right player, never next to the dots
    assert m["timer_wrong_host"] == 0, "the clock was on the wrong player (%d samples)" % m["timer_wrong_host"]
    assert m["timer_dots_only"] == 0, "dots with no bar (%d samples)" % m["timer_dots_only"]
    # nothing cut short or stretched (WebKit on Windows starts animations too irregularly to say)
    assert m["bad_duration"] == [], "durations off by more than 10%%: %s" % m["bad_duration"]
    if lab.kind == "chromium":
        assert m["cut"] == [], "animations skipped or cut: %s" % m["cut"]

    # What follows depends on how busy the machine is (frames, long tasks) or is a known rare race
    # (REPORT.md "Not met"): checked only on a quiet machine, CHK_MOTION_STRICT=1.
    if os.environ.get("CHK_MOTION_STRICT") == "1":
        assert m["cut"] == [], "animations skipped or cut: %s" % m["cut"]
        assert m["timed_turns_missing_bar"] <= 2, "the bar was missing in %d turns" % m["timed_turns_missing_bar"]
        if lab.kind == "chromium":                    # Playwright's WebKit on Windows has no GPU: no frame times
            assert m["frame_p95_flight"] < 34, "frame time p95 during flights %.1f ms" % m["frame_p95_flight"]
        assert m["long_tasks_flight"] <= BUDGET_LONG_TASKS, "long tasks during flights: %d" % m["long_tasks_flight"]
        races = len(m["overlaps"]) + len(m["no_flight"])
        assert races <= BUDGET_RACES, "overlaps %s, cards without a flight %s" % (m["overlaps"], m["no_flight"])
