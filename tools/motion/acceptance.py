"""The acceptance run for the table motion: scripted games, one browser, one number per criterion.

    venv/Scripts/python tools/motion/acceptance.py OUT.json webkit|chromium [cpu=1] [games=50] [moves=8]

Each "game" is a scripted game of `moves` of my own moves (the opening deal and the next hands) in one
mode (1v1 against the computer, 1v1 online, 2v2 online) under one network scenario (no delay, 150 ms or
300 ms + jitter, bursts of 3 events, a 3 s stall, 5 s in the background). The mix is fixed, so two runs
play the same games. The result is the table of REPORT.md "Motion, final".
"""
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lab import Lab  # noqa: E402
import analyze  # noqa: E402
from matrix import SCENARIOS  # noqa: E402

MODES = ["solo", "online1v1", "team_online"]
SCEN = ["base", "lat150", "lat300", "burst", "stall", "background"]


def plan(n):
    """n games: every mode x scenario pair in turn (18 pairs), repeated, in a fixed order."""
    pairs = [(m, s) for m in MODES for s in SCEN]
    return [pairs[i % len(pairs)] for i in range(n)]


def summarise(rows, kind, cpu):
    def tot(key):
        return sum(len(r.get(key) or []) for r in rows)

    flights = sum(r.get("flights", 0) for r in rows)
    timed = sum(r.get("timed_turns", 0) for r in rows)
    fp = sorted(r["frame_p95_flight"] for r in rows if r.get("frame_p95_flight"))
    return {
        "browser": "%s%s" % (kind, "" if cpu == 1 else " @%gx CPU" % cpu),
        "games": len(rows),
        "games_played_all_moves": sum(1 for r in rows if r.get("played", 0) >= r.get("moves_asked", 0)),
        "flights": flights,
        "skipped_or_cut": tot("cut"),
        "duration_off_10pct": tot("bad_duration"),
        "overlapping_events": tot("overlaps"),
        "cards_without_flight": tot("no_flight"),
        "late_starts_over_50ms": tot("late"),
        "timed_turns": timed,
        "timed_turns_without_bar": sum(r.get("timed_turns_missing_bar", 0) for r in rows),
        "timer_on_wrong_player_samples": sum(r.get("timer_wrong_host", 0) for r in rows),
        "dots_with_no_bar_samples": sum(r.get("timer_dots_only", 0) for r in rows),
        "stuck_hands": sum(1 for r in rows if r.get("stuck_ms", 0) > 4000),
        "frame_p95_during_flights_ms": {"median": fp[len(fp) // 2] if fp else None, "worst": fp[-1] if fp else None},
        "long_tasks_during_flights": sum(r.get("long_tasks_flight", 0) for r in rows),
        "layout_reads_during_flights": sum(r.get("layout_reads_flight", 0) for r in rows),
        "page_errors": sum(len(r.get("errors") or []) for r in rows),
    }


WATCH = {"t0": None}


def watchdog(out, kind, cpu, moves, rows):
    """A game that takes more than 7 minutes means the browser hung (it never does by itself): note the
    game as failed and leave with code 3, the caller starts the run again where it stopped."""
    while True:
        time.sleep(5)
        t0 = WATCH.get("t0")
        if t0 and time.time() - t0 > 420:
            rows.append({"mode": WATCH["mode"], "scenario": WATCH["sc"], "error": "hung", "played": 0, "moves_asked": moves,
                         "problems": ["hung for 7 minutes"]})
            json.dump({"summary": summarise(rows, kind, cpu), "games": rows}, open(out, "w"), indent=1, default=list)
            print("game %d hung: restarting" % (WATCH["i"] + 1), flush=True)
            sys.stdout.flush()
            os._exit(3)


def main():
    out = sys.argv[1]
    kind = sys.argv[2]
    cpu = float(sys.argv[3]) if len(sys.argv) > 3 else 1
    games = int(sys.argv[4]) if len(sys.argv) > 4 else 50
    moves = int(sys.argv[5]) if len(sys.argv) > 5 else 8
    rows = []
    if os.path.exists(out):                       # resume: a run that was stopped goes on where it was
        try:
            rows = json.load(open(out))["games"]
        except Exception:
            rows = []
    threading.Thread(target=watchdog, args=(out, kind, cpu, moves, rows), daemon=True).start()
    with Lab(kind, cpu=cpu) as lab:
        for i, (mode, sc) in enumerate(plan(games)):
            if i < len(rows):
                continue
            t0 = time.time()
            state = {"i": i, "t0": t0, "mode": mode, "sc": sc}
            WATCH.update(state)
            try:
                d = getattr(lab, mode)(moves=moves, shape=SCENARIOS[sc])
                m = analyze.metrics(d, mode)
                m.update(played=d["played"], moves_asked=moves, mode=mode, scenario=sc)
                m["problems"] = analyze.problems(m)
            except Exception as e:  # a crashed game is a failed game, not a missing one
                m = {"mode": mode, "scenario": sc, "error": repr(e)[:200], "played": 0, "moves_asked": moves,
                     "problems": ["crashed: %r" % (e,)]}
            WATCH["t0"] = None
            box = {"m": m}
            m = box["m"]
            rows.append(m)
            print("game %2d/%d %-11s %-10s played %d  problems %d  %.0fs" % (i + 1, games, mode, sc, m.get("played", 0),
                                                                       len(m["problems"]), time.time() - t0), flush=True)
            json.dump({"summary": summarise(rows, kind, cpu), "games": rows}, open(out, "w"), indent=1, default=list)
    print(json.dumps(summarise(rows, kind, cpu), indent=1), flush=True)
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
