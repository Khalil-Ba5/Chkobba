"""Pacing and smoothness against the computer, measured with the overlay's own
meter (js/perf.js): real against intended duration of every card animation,
the gap between my card landing and the computer's card starting, FPS and long
frames, optionally under CPU throttling. REPORT.md "Table and motion".

    python tools/perf/pacing.py OUTDIR [moves=12] [cpu=1] [games=1]
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import appshots as A  # noqa: E402
import harness as H  # noqa: E402


def one_game(c, base, moves, rows):
    taps = []
    if not rows:                    # later batches go on in the same game
        H.go(c, base, "/", 1.5)
        c.js("document.getElementById('solo-form').submit()"); time.sleep(4)
        A.keep_cut(c); time.sleep(5)
    c.js("window.ChkPerf && 1")
    done, t0 = 0, time.time()
    while done < moves and time.time() - t0 < 25 * moves:
        if c.js(A.TAP):
            time.sleep(0.4); c.js(A.PICK); done += 1
            taps.append(c.js("Math.round(performance.now())"))
            t = time.time()
            # wait for my turn to come back (the computer has answered and its animation ended)
            time.sleep(1.0)
            while time.time() - t < 12 and (not c.js("document.querySelectorAll('#hand-cards .hand-card.selectable').length")
                                            or c.js("window.ChkPerf.anims().some(function(a){return !a.status})")):
                time.sleep(0.2)
            time.sleep(0.5)
        time.sleep(0.3)
    dom = c.call("Memory.getDOMCounters")
    rows.append(dict(taps=taps, dom=dom, **c.js("(function(){var P=window.ChkPerf;return {summary:P.summary(),"
                     "anims:P.anims().map(function(a){return [a.name,Math.round(a.made),Math.round(a.started),Math.round(a.ended),"
                     "Math.round(a.intended),Math.round(a.real),a.status,Math.round(a.late),a.dropped]})}})()")))


def main():
    out = os.path.join(A.OUT, "pace.json")      # argv[1] is a folder (appshots reads it)
    moves = int(sys.argv[2]) if len(sys.argv) > 2 else 12
    cpu = float(sys.argv[3]) if len(sys.argv) > 3 else 1
    games = int(sys.argv[4]) if len(sys.argv) > 4 else 1
    port = H.free_port(); base = f"http://127.0.0.1:{port}"
    srv = H.Server(port, extra_env={"CHKOBBA_TEST_HOOKS": "1"}).start()
    try:
        c = A.player(base, 390, 844, "fr")
        c.call("Emulation.setCPUThrottlingRate", rate=cpu)
        H.go(c, base, "/?perf=1", 1.0)
        rows = []
        for g in range(games):
            one_game(c, base, moves, rows)
            c.js("window.__reset && 0; 1")
        json.dump({"cpu": cpu, "moves": moves, "games": rows}, open(out, "w"), indent=1)
        for i, g in enumerate(rows):       # the drift: each game's own numbers (the meter is cumulative, so the last frames)
            print("game", i + 1, "heap", g["summary"]["heap_mb"], "MB  nodes", g["dom"]["nodes"], "listeners", g["dom"]["jsEventListeners"],
                  "tap->answer", g["summary"]["tap_to_answer_ms"], flush=True)
        s = rows[-1]["summary"]
        print(json.dumps({k: s[k] for k in ("fps_avg", "fps_median", "dropped", "worst_frame_ms", "long_tasks",
                                            "tap_to_answer_ms", "animations", "anim_late", "anim_shortened", "anim_skipped", "by_kind")}), flush=True)
    except BaseException:
        import traceback; traceback.print_exc()
    finally:
        H.cleanup(); srv.stop(); os._exit(0)


main()
