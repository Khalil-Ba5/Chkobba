"""Summarise a t2prod.py run: python analyze.py run.json"""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import harness as H

d = json.load(open(sys.argv[1], encoding="utf-8"))
st = d["start_click"][0]
S, PM, ORG = d["sync"], d["pm"], d["origin"]
P = lambda xs, p: round(H.pct(xs, p)) if xs else None
def stats(xs):
    return {"n": len(xs), "p50": P(xs, 50), "p95": P(xs, 95), "max": round(max(xs)) if xs else None}

print("== run cpu=%dx moves=%d" % (d["cpu"], d["moves"]))
print("console:", d["console"])

# ── 4. Deal: Start -> deal starts -> ready -> playable ─────────────────────
deal0 = [next((o + t - st for t, n in p["ev"] if n == "dealItems"), None) for p, o in zip(PM, ORG)]
print("\n[deal] ms after the host pressed Start (start POST answered in %d ms)" % (d["start_click"][1] - st))
for i, s in enumerate(S):
    print("  window %d: page %d, deal anim starts %s, hand ready %s, playable %s" % (
        i, round(ORG[i] - st), round(deal0[i]) if deal0[i] is not None else None,
        s["ready"] and s["ready"] - st, s["playable"] and s["playable"] - st))
opener = min((s["playable"] for s in S if s["playable"]), default=None)
print("  first player can play after %s ms" % (opener and opener - st))

# ── 3. Sync between windows ───────────────────────────────────────────────
def marks(name):
    return [[o + t for t, n in p["ev"] if n == name] for p, o in zip(PM, ORG)]
def spread(name):
    ms = marks(name); k = min(len(m) for m in ms)
    return [max(m[i] for m in ms) - min(m[i] for m in ms) for i in range(k)], [len(m) for m in ms]
print("\n[sync] spread = latest window - earliest window, per occurrence (ms)")
for name, label in (("dealItems", "deal start"), ("move", "move animation start (each play)"),
                    ("chkobbaAnimation", "Chkobba start"), ("flyToPile:7aya", "7aya start"),
                    ("flyToPile", "capture start")):
    sp, counts = spread(name)
    print("  %-34s per-window counts %s  spread %s%s" % (label, counts, stats(sp),
          "  each: " + str([round(x) for x in sp]) if name in ("dealItems", "chkobbaAnimation", "flyToPile:7aya") else ""))

# Turn clock: each window's end time for the same turn key.
keys = {}
for w, s in enumerate(S):
    for t, key, rem, seq, paused in s["render"]:
        if key and rem is not None and not paused:
            keys.setdefault(key, {}).setdefault(w, []).append(t + rem * 1000)
server = {}
for w, s in enumerate(S):
    for t, name, seq, key, rem in s["recv"]:
        if key and rem is not None:
            server[key] = min(server.get(key, 1e18), t + rem * 1000)   # server deadline + one-way delay
sp_first, sp_last, off_first, off_last, restart = [], [], [], [], []
for key, per in keys.items():
    if len(per) < 4 or key not in server: continue
    firsts = [v[0] for v in per.values()]; lasts = [v[-1] for v in per.values()]
    sp_first.append(max(firsts) - min(firsts)); sp_last.append(max(lasts) - min(lasts))
    off_first += [f - server[key] for f in firsts]; off_last += [x - server[key] for x in lasts]
    restart += [v[-1] - v[0] for v in per.values()]
print("\n[timer] turns seen in all 4 windows: %d" % len(sp_first))
print("  spread of the clock end between windows (first start)  ", stats(sp_first))
print("  spread of the clock end between windows (final restart)", stats(sp_last))
print("  window clock end - server deadline (first start)       ", stats(off_first), "min", round(min(off_first)) if off_first else None)
print("  window clock end - server deadline (after last restart)", stats(off_last), "min", round(min(off_last)) if off_last else None)
print("  clock restarts within one turn moved the end by        ", stats(restart))

# Clock against the server, measured where the label shows 0 (real time).
zero = [(w, k, v) for w, s in enumerate(S) for k, v in (s.get("zero") or {}).items()]
if zero:
    errs = [real - dl for w, k, (real, dl, end) in zero if dl]
    print("  label shows 0 - server deadline (all windows, real time)", stats(errs), "min", round(min(errs)),
          "| within ±150 ms: %d/%d" % (sum(abs(e) <= 150 for e in errs), len(errs)),
          "| skews", [s.get("skew", 0) for s in S])

# ── On-screen check of each deal ──────────────────────────────────────────
print("\n[deal on screen]")
for snap in d["snaps"]:
    ws = [w for w in snap["windows"] if w]
    issues = []
    if len({tuple(w["table"]) for w in ws}) != 1: issues.append("table differs")
    if len({w["v_deck"] for w in ws}) != 1 or any(w["deck_dom"] != w["v_deck"] for w in ws): issues.append("deck differs")
    seat_counts = {}
    for w in ws:
        if len(w["hand"]) != w["v_hand"]: issues.append(f"w{w['abs']} hand {len(w['hand'])}≠{w['v_hand']}")
        seat_counts.setdefault(w["abs"], set()).add(len(w["hand"]))
        for r, n in w["backs"].items():
            if n != w["v_counts"].get(r): issues.append(f"w{w['abs']} seat+{r} shows {n}≠{w['v_counts'].get(r)}")
            seat_counts.setdefault((w["abs"] + int(r)) % 4, set()).add(w["v_counts"].get(r))
        for k in ("clipped", "covered", "stray"):
            if w[k]: issues.append(f"w{w['abs']} {k} {w[k]}")
        if w["table_overlaps"]: issues.append(f"w{w['abs']} table overlaps {w['table_overlaps']}")
        if w["hand_overlaps_half"]: issues.append(f"w{w['abs']} hand overlaps {w['hand_overlaps_half']}")
        if w["busy"]: issues.append(f"w{w['abs']} busy")
    if any(len(v) != 1 for v in seat_counts.values()): issues.append(f"seat counts disagree {seat_counts}")
    print("  %-28s table %s deck %s hands %s -> %s" % (snap["when"], ws[0]["table"], ws[0]["v_deck"],
          [len(w["hand"]) for w in ws], "; ".join(issues) or "OK"))

# ── 5. Frames and long tasks per animation, all 4 windows together ───────
PRIO = [("chkobba", ("chkobbaAnimation", "chkobba_banner")), ("7aya", ("7aya", "flyToPile:7aya")),
        ("deal", ("animateDeal", "animateOpeningDeal", "dealItems", "flyFromDeckToEl", "drawCards")),
        ("capture", ("flyToPile",)), ("play", ("move", "opp_reveal", "scatterAndFlip"))]
FRAME = 1000 / 60
agg = {}
for pm in PM:
    f, a = pm["f"], pm["a"]
    runs, cur = [], None
    for i in range(1, len(f)):
        if a[i] > 0 or a[i - 1] > 0:
            if cur and f[i - 1] - cur[1] <= 60: cur[1] = f[i]
            else: cur = [f[i - 1], f[i]]; runs.append(cur)
    for s, e in runs:
        tags = {n for t, n in pm["ev"] if s - 80 <= t <= e}
        label = next((nm for nm, ks in PRIO if tags & set(ks)), "other")
        x = agg.setdefault(label, {"n": 0, "ms": 0.0, "frames": 0, "dropped": 0, "worst": 0.0, "lt": 0, "lt_ms": 0.0, "gt100": 0})
        x["n"] += 1; x["ms"] += e - s
        for i in range(1, len(f)):
            if s < f[i] <= e:
                dt = f[i] - f[i - 1]; x["frames"] += 1; x["dropped"] += max(0, round(dt / FRAME) - 1)
                x["worst"] = max(x["worst"], dt); x["gt100"] += dt > 100
        for t, dur in pm["lt"]:
            if t < e and t + dur > s: x["lt"] += 1; x["lt_ms"] += dur
print("\n[frames] 4 windows together, 390x844, cpu %dx" % d["cpu"])
print("  %-8s %4s %7s %6s %8s %8s %6s %s" % ("anim", "n", "fps", "drop%", "worst ms", ">100ms", "LT", "LT ms/s"))
for k in ("deal", "play", "capture", "chkobba", "7aya", "other"):
    x = agg.get(k)
    if not x: print("  %-8s (did not happen)" % k); continue
    exp = x["ms"] / FRAME
    print("  %-8s %4d %7.1f %6.1f %8.0f %8d %6d %7.0f" % (k, x["n"], 1000 * x["frames"] / x["ms"], 100 * x["dropped"] / max(1, exp),
          x["worst"], x["gt100"], x["lt"], 1000 * x["lt_ms"] / x["ms"]))

# The opening deal runs right after the page (re)loads; later deals do not.
split = {}
for pm in PM:
    f, a = pm["f"], pm["a"]
    deals = [t for t, n in pm["ev"] if n == "dealItems"]
    runs, cur = [], None
    for i in range(1, len(f)):
        if a[i] > 0 or a[i - 1] > 0:
            if cur and f[i - 1] - cur[1] <= 60: cur[1] = f[i]
            else: cur = [f[i - 1], f[i]]; runs.append(cur)
    for s, e in runs:
        k = next((j for j, t in enumerate(deals) if s - 80 <= t <= e), None)
        if k is None: continue
        x = split.setdefault("opening deal" if k == 0 else "later deals", [0, 0.0, 0, 0, 0.0, 0, 0.0])
        x[0] += 1; x[1] += e - s
        for i in range(1, len(f)):
            if s < f[i] <= e:
                dt = f[i] - f[i - 1]; x[2] += 1; x[3] += max(0, round(dt / FRAME) - 1); x[4] = max(x[4], dt)
        for t, dur in pm["lt"]:
            if t < e and t + dur > s: x[5] += 1; x[6] += dur
for k, x in split.items():
    print("  %-13s n=%d fps %.1f drop %.1f%% worst %.0f ms, long tasks %d (%.0f ms/s)" % (
        k, x[0], 1000 * x[2] / x[1], 100 * x[3] / (x[1] / FRAME), x[4], x[5], 1000 * x[6] / x[1]))
