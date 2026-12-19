"""A long session on one page: does anything drift?

    venv/Scripts/python tools/motion/session.py OUT.json webkit|chromium [cpu=1] [moves=120]

One online 1v1 game is played in ONE page for `moves` of my own moves (about 20 hands). Every 10 moves
the script notes the frame times since the last note and, in Chromium, the JavaScript heap after a
garbage collection. "No drift": the frame time of the last third is within 10 % of the first third (+1 ms),
and the heap of the last third within 25 % of the first (+2 MB).
"""
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lab import Lab  # noqa: E402


def p95(v):
    v = sorted(v)
    return v[min(len(v) - 1, int(len(v) * 0.95))] if v else 0


def main():
    out, kind = sys.argv[1], sys.argv[2]
    cpu = float(sys.argv[3]) if len(sys.argv) > 3 else 1
    moves = int(sys.argv[4]) if len(sys.argv) > 4 else 120
    notes = []
    with Lab(kind, cpu=cpu) as lab:
        a = lab.player("Amira")
        b = lab.player("Sami", trace=False)
        cdp = a.context.new_cdp_session(a) if kind != "webkit" else None
        room = json.loads(lab.post(a, "/api/rooms/invite", {"target_score": 31}))["room_id"]
        a.goto(f"{lab.base}/play/{room}")
        lab.post(b, f"/api/rooms/{room}/join")
        b.goto(f"{lab.base}/play/{room}")
        time.sleep(4)
        done, t0, last_f, last_note = 0, time.time(), 0, 0
        while done < moves and time.time() - t0 < 60 + moves * 9:
            done += lab.step(a)
            lab.step(b)
            time.sleep(0.3)
            if done - last_note >= 10:
                last_note = done
                tr = lab.trace(a)
                fr = [f[1] for f in tr["frames"][last_f:] if f[1] < 1000]
                last_f = len(tr["frames"])
                heap = None
                if cdp:
                    cdp.send("HeapProfiler.collectGarbage")
                    heap = cdp.send("Runtime.getHeapUsage")["usedSize"] / 1e6
                notes.append({"moves": done, "frame_p95": round(p95(fr), 1), "frame_median": round(statistics.median(fr), 1) if fr else 0,
                              "heap_mb": None if heap is None else round(heap, 2)})
                print(notes[-1], flush=True)
        time.sleep(2)
    third = max(1, len(notes) // 3)
    first, last = notes[:third], notes[-third:]
    res = {"browser": "%s%s" % (kind, "" if cpu == 1 else " @%gx CPU" % cpu), "moves": done, "notes": notes}
    if len(notes) >= 3:
        f1 = statistics.mean(n["frame_p95"] for n in first)
        f2 = statistics.mean(n["frame_p95"] for n in last)
        res.update(frame_p95_first=round(f1, 1), frame_p95_last=round(f2, 1), frame_ok=f2 <= f1 * 1.10 + 1)
        if first[0]["heap_mb"] is not None:
            h1 = statistics.mean(n["heap_mb"] for n in first)
            h2 = statistics.mean(n["heap_mb"] for n in last)
            res.update(heap_first=round(h1, 2), heap_last=round(h2, 2), heap_ok=h2 <= h1 * 1.25 + 2)
    json.dump(res, open(out, "w"), indent=1)
    print(json.dumps({k: v for k, v in res.items() if k != "notes"}), flush=True)
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
