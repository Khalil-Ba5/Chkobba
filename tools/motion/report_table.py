"""Turns matrix.py / acceptance.py result files into the before/after table of REPORT.md.

    venv/Scripts/python tools/motion/report_table.py BEFORE.json[,MORE.json] AFTER.json[,MORE.json]

A result file is {"<browser>|<mode>|<scenario>": metrics, ...} (matrix.py). Several files are merged.
"""
import json
import sys


def load(spec):
    rows = {}
    for f in spec.split(","):
        rows.update(json.load(open(f)))
    return [v for v in rows.values() if "error" not in v]


def agg(rows):
    def n(key):
        return sum(len(r.get(key) or []) for r in rows)

    def s(key):
        return sum(r.get(key, 0) or 0 for r in rows)

    fp = sorted(r["frame_p95_flight"] for r in rows if r.get("frame_p95_flight"))
    return {
        "runs": len(rows),
        "soft locks (hand never opened)": sum(1 for r in rows if (r.get("stuck_ms") or 0) > 4000 or r.get("played", 8) < 8),
        "animations skipped or cut": n("cut"),
        "durations off by more than 10 %": n("bad_duration"),
        "two moves on the table at once": n("overlaps"),
        "cards that appeared without a flight": n("no_flight"),
        "timed turns": s("timed_turns"),
        "timed turns with no bar": s("timed_turns_missing_bar"),
        "clock on the wrong player (samples)": s("timer_wrong_host"),
        "dots with no bar (samples)": s("timer_dots_only"),
        "frame time p95 during flights, median / worst (ms)": "%.1f / %.1f" % (fp[len(fp) // 2], fp[-1]) if fp else "-",
        "long tasks (>50 ms) during flights": s("long_tasks_flight"),
        "layout reads during flights": s("layout_reads_flight"),
    }


def main():
    b, a = agg(load(sys.argv[1])), agg(load(sys.argv[2]))
    print("| | before | after |\n|---|---:|---:|")
    for k in b:
        print("| %s | %s | %s |" % (k, b[k], a[k]))


if __name__ == "__main__":
    main()
