"""Runs the lab over modes x scenarios in one browser and stores the metrics.

    venv/Scripts/python tools/motion/matrix.py OUT.json webkit|chromium [cpu=1] [moves=8] [modes=solo,online1v1,team_online] [scenarios=...]

CHK_APP_ROOT=<dir> serves another checkout (used for the "before" numbers).
"""
import json, os, sys, time, traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lab import Lab  # noqa: E402
import analyze  # noqa: E402

SCENARIOS = {
    "base": {},
    "lat150": dict(lat=150, jit=100),
    "lat300": dict(lat=300, jit=150),
    "burst": dict(lat=100, jit=40, burst=3, burstAfter=6000),
    "stall": dict(lat=100, stall=[9000, 3000]),
    "background": dict(lat=80, bg=[9000, 5000]),
}


def main():
    out = sys.argv[1]
    kind = sys.argv[2]
    cpu = float(sys.argv[3]) if len(sys.argv) > 3 else 1
    moves = int(sys.argv[4]) if len(sys.argv) > 4 else 8
    modes = (sys.argv[5] if len(sys.argv) > 5 else "solo,online1v1,team_online").split(",")
    scs = (sys.argv[6] if len(sys.argv) > 6 else ",".join(SCENARIOS)).split(",")
    res = {}
    with Lab(kind, cpu=cpu) as lab:
        for mode in modes:
            for sc in scs:
                key = f"{kind}{'' if cpu == 1 else '@%gx' % cpu}|{mode}|{sc}"
                try:
                    t0 = time.time()
                    d = getattr(lab, mode)(moves=moves, shape=SCENARIOS[sc])
                    if os.environ.get("MOTION_RAW"):          # keep the raw traces: the numbers can be recomputed
                        os.makedirs(os.environ["MOTION_RAW"], exist_ok=True)
                        json.dump(d, open(os.path.join(os.environ["MOTION_RAW"], key.replace("|", "_").replace("@", "") + ".json"), "w"), default=list)
                    m = analyze.metrics(d, mode)
                    m["played"] = d["played"]
                    m["problems"] = analyze.problems(m)
                    res[key] = m
                    print(key, "played", d["played"], "problems", len(m["problems"]), "%.0fs" % (time.time() - t0), flush=True)
                except Exception:
                    traceback.print_exc()
                    res[key] = {"error": traceback.format_exc()[-300:]}
                json.dump(res, open(out, "w"), indent=1, default=list)
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
