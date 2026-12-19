"""Recomputes a result file from the raw traces a run saved (MOTION_RAW=dir): after a change of analyze.py.

    venv/Scripts/python tools/motion/reanalyze.py RAWDIR OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze  # noqa: E402


def main():
    raw, out = sys.argv[1], sys.argv[2]
    res = {}
    for f in sorted(os.listdir(raw)):
        if not f.endswith(".json"):
            continue
        d = json.load(open(os.path.join(raw, f)))
        name = f[:-5]
        browser = name.split("_", 1)[0]
        rest = name[len(browser) + 1:]
        mode = next(m for m in ("team_online", "online1v1", "solo") if rest.startswith(m + "_"))
        sc = rest[len(mode) + 1:]
        m = analyze.metrics(d, mode)
        m["played"] = d.get("played", 0)
        m["problems"] = analyze.problems(m)
        res["%s|%s|%s" % (browser, mode, sc)] = m
    json.dump(res, open(out, "w"), indent=1, default=list)
    print(len(res), "runs ->", out)


if __name__ == "__main__":
    main()
