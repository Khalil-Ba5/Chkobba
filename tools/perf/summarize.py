"""Summarize perf.py raw frame logs.  usage: python summarize.py <outdir> <label> [label2]"""
import glob, json, os, sys

FRAME = 1000 / 60
PRIO = [("chkobba", ("chkobbaAnimation", "chkobba_banner")), ("7aya", ("7aya", "flyToPile:7aya")),
        ("deal", ("animateDeal", "animateOpeningDeal", "dealItems", "flyFromDeckToEl", "drawCards")),
        ("opponent", ("opp_reveal",)),
        ("round_sweep", ("animateRoundEndSweep",)), ("capture", ("flyToPile",)), ("play", ("scatterAndFlip",))]
ORDER = ["deal", "play", "capture", "chkobba", "7aya", "opponent", "round_sweep"]


def windows(pm):
    f, a = pm["f"], pm["a"]
    runs, cur = [], None
    for i in range(1, len(f)):
        if a[i] > 0 or a[i - 1] > 0:
            if cur and f[i - 1] - cur[1] <= 60: cur[1] = f[i]
            else: cur = [f[i - 1], f[i]]; runs.append(cur)
    out = []
    for s, e in runs:
        tags = {n for t, n in pm["ev"] if s - 80 <= t <= e}
        if "rig" in tags: continue
        label = None
        for name, keys in PRIO:
            if tags & set(keys): label = name; break
        if label: out.append((label, s, e))
    return out


def stats(pm, wins):
    f = pm["f"]
    res = {}
    seen = set()
    for label, s, e in wins:
        first = label not in seen; seen.add(label)
        for key in (label, label + "*"):          # label* = without the first occurrence
            if key.endswith("*") and first: continue
            d = res.setdefault(key, {"n": 0, "ms": 0, "dts": [], "lt": 0, "lt_ms": 0})
            d["n"] += 1; d["ms"] += e - s
            d["dts"] += [f[i] - f[i - 1] for i in range(1, len(f)) if s < f[i] <= e]
            for t, dur in pm["lt"]:
                if t < e and t + dur > s: d["lt"] += 1; d["lt_ms"] += dur
    out = {}
    for k, d in res.items():
        dts = sorted(d["dts"])
        if not dts: continue
        dropped = sum(max(0, round(x / FRAME) - 1) for x in dts)
        exp = max(1, round(d["ms"] / FRAME))
        out[k] = {"n": d["n"], "fps": round(1000 * len(dts) / max(1, d["ms"]), 1),
                  "drop%": round(100 * dropped / exp, 1), "p95": round(dts[int(0.95 * (len(dts) - 1))], 1),
                  "worst": round(dts[-1]), "stalls": sum(1 for x in dts if x > 100),
                  "lt": d["lt"], "lt_ms": round(d["lt_ms"])}
    return out


def load(outdir, label):
    rows = {}
    for p in sorted(glob.glob(os.path.join(outdir, f"{label}_*.pm.json"))):
        name = os.path.basename(p)[len(label) + 1:-len(".pm.json")]   # solo_1920x1080_cpu1
        mode, size, cpu = name.split("_")
        pm = json.load(open(p))
        rows[(mode, size, cpu)] = stats(pm, windows(pm))
    return rows


def table(rows, steady=False):
    lines = []
    for (mode, size, cpu), st in sorted(rows.items()):
        for lab in ORDER:
            k = lab + ("*" if steady else "")
            if k not in st: continue
            d = st[k]
            lines.append(f"| {mode} | {size} | {cpu.replace('cpu', '')}x | {lab} | {d['n']} | {d['fps']} | {d['drop%']}% | "
                         f"{d['p95']} | {d['worst']} | {d['stalls']} | {d['lt']} ({d['lt_ms']} ms) |")
    head = "| mode | viewport | CPU | animation | n | fps | dropped | p95 frame ms | worst ms | frames >100 ms | long tasks |\n|---|---|---|---|---|---|---|---|---|---|---|"
    return head + "\n" + "\n".join(lines)


def totals(rows, steady=False):
    agg = {}
    for (mode, size, cpu), st in rows.items():
        for lab, d in st.items():
            if lab.endswith("*") != steady: continue
            k = (size, cpu)
            a = agg.setdefault(k, {"n": 0, "drop": [], "lt": 0, "stalls": 0, "fps": []})
            a["n"] += d["n"]; a["drop"].append(d["drop%"]); a["lt"] += d["lt"]; a["stalls"] += d["stalls"]; a["fps"].append(d["fps"])
    out = []
    for (size, cpu), a in sorted(agg.items()):
        out.append(f"| {size} | {cpu.replace('cpu', '')}x | {a['n']} | {round(sum(a['fps']) / len(a['fps']), 1)} | "
                   f"{round(sum(a['drop']) / len(a['drop']), 1)}% | {a['stalls']} | {a['lt']} |")
    return "| viewport | CPU | animations | mean fps | mean dropped | frames >100 ms | long tasks |\n|---|---|---|---|---|---|---|\n" + "\n".join(out)


if __name__ == "__main__":
    outdir, label = sys.argv[1], sys.argv[2]
    rows = load(outdir, label)
    print("## totals (all)\n" + totals(rows))
    print("\n## totals (first occurrence of each animation excluded)\n" + totals(rows, True))
    if os.environ.get("FULL"):
        print("\n## per animation\n" + table(rows))
        print("\n## per animation, steady\n" + table(rows, True))
