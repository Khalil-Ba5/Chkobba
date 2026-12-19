"""js/table-queue.js in a real browser (Chromium and WebKit): moves run one after
another, in server order, never cut or overlapped; a duplicate is dropped; a
missing number is waited for and then asked for; a backlog is only shortened by
jumping to the state once. Skipped where the browsers are not installed."""
import os

import pytest

import sys  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from clean_process import RUN_HERE, run_in_clean_process  # noqa: E402


@pytest.fixture(autouse=True)
def _only_in_a_clean_process(request):
    if not RUN_HERE and request.node.name != "test_in_a_clean_process":
        pytest.skip("runs in its own process (eventlet is patched here)")


if not RUN_HERE:
    def test_in_a_clean_process():
        run_in_clean_process(__file__)

pw = pytest.importorskip("playwright.sync_api")
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
JS = os.path.join(ROOT, "ui", "static", "js")
CHROME = os.environ.get("CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe")

# Short waits so the tests are quick; the logic is the same.
BOOT = "window.ChkTableConst = {QUEUE_SETTLE_MS: 40, QUEUE_MAX_JOB_MS: 700, QUEUE_GAP_WAIT_MS: 400, FAST_FORWARD_MIN_JOBS: 3};"


def _launch(p, kind):
    try:
        if kind == "webkit":
            return p.webkit.launch()
        if not os.path.exists(CHROME):
            pytest.skip("Google Chrome is not installed")
        return p.chromium.launch(channel="chrome", headless=True)
    except Exception as e:      # browser binaries missing
        pytest.skip(f"{kind} is not available: {str(e)[:80]}")


@pytest.fixture(params=["chromium", "webkit"])
def page(request):
    with pw.sync_playwright() as p:
        br = _launch(p, request.param)
        pg = br.new_page()
        pg.set_content("<html><body></body></html>")
        pg.evaluate(BOOT)
        pg.add_script_tag(path=os.path.join(JS, "table-queue.js"))
        yield pg
        br.close()


def run(page, body):
    return page.evaluate("async () => { const T = window.ChkTable; const out = {}; " + body + " return out; }")


def test_jobs_run_one_after_another(page):
    r = run(page, """
      const log = [];
      const job = (n, ms) => ({label: n, run: () => { log.push(['start', n, performance.now()]);
          return new Promise(r => setTimeout(() => { log.push(['end', n, performance.now()]); r(); }, ms)); }});
      T.enqueue(job('a', 120)); T.enqueue(job('b', 80)); T.enqueue(job('c', 50));
      await new Promise(r => setTimeout(r, 1200));
      out.log = log;""")
    names = [(k, n) for k, n, _ in r["log"]]
    assert names == [("start", "a"), ("end", "a"), ("start", "b"), ("end", "b"), ("start", "c"), ("end", "c")]
    t = {(k, n): v for k, n, v in r["log"]}
    assert t[("start", "b")] >= t[("end", "a")] and t[("start", "c")] >= t[("end", "b")]


def test_a_move_waits_for_the_flight_before_it(page):
    r = run(page, """
      const s = T.stream({mySeat: () => false});
      const got = [];
      const fly = (ms) => { const e = document.createElement('div'); e.className = 'card-in-flight'; document.body.appendChild(e);
                            setTimeout(() => e.remove(), ms); };
      const t0 = performance.now();
      // move 1 (opponent): a flight of 300 ms; move 2 right behind it
      s.push('card_played', {seq: 1, seat: 1}, () => { got.push(['m1', performance.now() - t0]); fly(300); });
      s.push('state_snapshot', {seq: 2}, () => got.push(['m1s', performance.now() - t0]));
      s.push('card_played', {seq: 3, seat: 1}, () => got.push(['m2', performance.now() - t0]));
      s.push('state_snapshot', {seq: 4}, () => got.push(['m2s', performance.now() - t0]));
      await new Promise(r => setTimeout(r, 900));
      out.got = got;""")
    g = {k: v for k, v in r["got"]}
    assert [k for k, _ in r["got"]] == ["m1", "m1s", "m2", "m2s"]          # server order
    assert g["m1s"] - g["m1"] < 30                                         # one move: its messages together
    assert g["m2"] - g["m1"] >= 300                                        # the next move waits for the flight to end


def test_out_of_order_and_duplicates(page):
    r = run(page, """
      const s = T.stream({mySeat: () => false});
      const got = [];
      const push = (seq) => s.push('turn_changed', {seq}, () => got.push(seq));
      push(1); push(3); push(2); push(2); push(4);
      await new Promise(r => setTimeout(r, 400));
      out.got = got; out.dup = T.stats.duplicates;""")
    assert r["got"] == [1, 2, 3, 4]
    assert r["dup"] == 1


def test_a_missing_number_is_waited_for_then_asked(page):
    r = run(page, """
      let gaps = [];
      const s = T.stream({mySeat: () => false, onGap: (a, b) => gaps.push([a, b])});
      const got = [];
      s.push('turn_changed', {seq: 1}, () => got.push(1));
      s.push('turn_changed', {seq: 3}, () => got.push(3));      // 2 never comes
      await new Promise(r => setTimeout(r, 250));
      out.early = got.slice();
      await new Promise(r => setTimeout(r, 800));
      out.got = got; out.gaps = gaps;""")
    assert r["early"] == [1]
    assert r["got"] == [1, 3] and r["gaps"] == [[1, 3]]


def test_clock_and_chat_do_not_wait(page):
    r = run(page, """
      const s = T.stream({mySeat: () => false});
      const got = [];
      const e = document.createElement('div'); e.className = 'card-in-flight'; document.body.appendChild(e);
      s.push('card_played', {seq: 1, seat: 1}, () => got.push('move'));
      s.push('state_snapshot', {seq: 2}, () => got.push('snap'));
      s.push('card_played', {seq: 3, seat: 1}, () => got.push('move2'));
      s.push('state_snapshot', {seq: 4}, () => got.push('snap2'));
      s.push('turn_timer', {turn: {key: 'k'}}, () => got.push('timer'));
      await new Promise(r => setTimeout(r, 100));
      out.during = got.slice();
      e.remove();
      await new Promise(r => setTimeout(r, 300));
      out.after = got;""")
    assert r["during"] == ["move", "snap", "timer"]          # the clock is shown at once, the second move waits
    assert r["after"] == ["move", "snap", "timer", "move2", "snap2"]


def test_my_own_move_is_not_held_by_a_dwell(page):
    r = run(page, """
      const s = T.stream({mySeat: (d) => d.seat === 0});
      const got = [], t0 = performance.now();
      s.push('card_played', {seq: 1, seat: 0}, () => got.push(['mine', performance.now() - t0]));
      s.push('state_snapshot', {seq: 2}, () => got.push(['snap', performance.now() - t0]));
      s.push('card_played', {seq: 3, seat: 1}, () => got.push(['theirs', performance.now() - t0]));
      s.push('state_snapshot', {seq: 4}, () => got.push(['snap2', performance.now() - t0]));
      await new Promise(r => setTimeout(r, 300));
      out.got = got;""")
    assert [k for k, _ in r["got"]] == ["mine", "snap", "theirs", "snap2"]
    assert r["got"][2][1] < 120                              # nothing was flying: theirs started right away


def test_fast_forward_is_the_only_shortcut(page):
    r = run(page, """
      const got = [];
      T.enqueue({label: 'busy', run: () => new Promise(r => setTimeout(r, 150))});
      for (let i = 1; i <= 6; i++) T.enqueue({label: 'j' + i, run: (job) => { got.push([i, !!job.jump]); }});
      const did = T.fastForward('visible');                 // 6 waiting, more than 3: jump
      await new Promise(r => setTimeout(r, 500));
      out.got = got; out.did = did; out.stats = {dropped: T.stats.dropped, ff: T.stats.fastForward};""")
    assert r["did"] is True
    assert r["got"] == [[6, True]]                           # only the last, as a jump
    assert r["stats"]["dropped"] == 5 and r["stats"]["ff"] == 1


def test_a_few_waiting_moves_are_all_shown(page):
    r = run(page, """
      const got = [];
      T.enqueue({label: 'busy', run: () => new Promise(r => setTimeout(r, 100))});
      for (let i = 1; i <= 3; i++) T.enqueue({label: 'j' + i, run: (job) => { got.push([i, !!job.jump]); }});
      const did = T.fastForward('visible');                 // 3 waiting: not more than 3, nothing is dropped
      await new Promise(r => setTimeout(r, 500));
      out.got = got; out.did = did;""")
    assert r["did"] is False
    assert r["got"] == [[1, False], [2, False], [3, False]]


def test_a_job_that_never_settles_is_released_and_counted(page):
    r = run(page, """
      T.busyProbe(() => true);                               // the engine claims to be busy forever
      const got = [];
      T.enqueue({label: 'a', run: () => { got.push('a'); }});
      T.enqueue({label: 'b', run: () => { got.push('b'); }});
      await new Promise(r => setTimeout(r, 1700));
      out.got = got; out.wd = T.stats.watchdog;""")
    assert r["got"] == ["a", "b"] and r["wd"] >= 1
