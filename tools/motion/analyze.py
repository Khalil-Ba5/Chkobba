"""Numbers from one lab trace (tracer.js): REPORT.md "Motion, final".

    metrics(trace) -> dict       per-run metrics
    problems(m)    -> [str]      what breaks the acceptance criteria
"""

FLIGHT = ("card-in-flight", "opp-reveal-card")


def pct(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(len(v) * p))] if v else 0


def metrics(d, mode="1v1"):
    anims = [a for a in d["anim"] if a["name"] in FLIGHT and a["tf"]]
    # animations that came with their transform layer twin (fly-layer) are not counted twice
    out = {"mode": mode, "flights": len(anims)}
    bad_dur, cut, late, rows = [], [], [], []
    for a in anims:
        if a["start"] is None:
            cut.append(("never started", a["name"], a["card"])); continue
        # Duration on the animation timeline (what the eye sees); an animation that finished by itself
        # ran its full time, so only a forced finish or a cancel can make it short.
        if a["end"] and a.get("tstart") is not None and a.get("tend") is not None and a["status"] == "cancelled":
            real = a["tend"] - a["tstart"] - a["delay"]
        elif a["end"] and a.get("forced"):
            real = float(str(a["forced"]).split("@")[1])
        elif a["end"]:
            real = a["dur"]
            if a.get("removed") is not None and a.get("tstart") is not None:       # taken off the page early
                shown = a["removed"] - a["tstart"] - a["delay"]
                if shown < a["dur"] - 20:
                    real = max(0, shown)
        else:
            real = None
        # windows on the animation timeline (the compositor's clock = what the eye sees)
        if a.get("tstart") is not None:
            ws = a["tstart"] + a["delay"]
            we = (a["tend"] if a["status"] == "cancelled" and a.get("tend") is not None else ws + a["dur"])
        else:
            ws, we = a["start"], a["end"] or a["start"]
        rows.append((ws, we, a["card"], a["dur"], real, a["status"]))
        if a["status"] == "cancelled" or (real is not None and real < a["dur"] * 0.9 - 2):
            cut.append(("cut", a["card"], round(a["dur"]), None if real is None else round(real)))
        elif real is not None and abs(real - a["dur"]) > max(0.10 * a["dur"], 24):
            bad_dur.append((a["card"], round(a["dur"]), round(real)))
        if a["start"] - a["made"] - a["delay"] > 50:
            late.append((a["card"], round(a["start"] - a["made"])))
    out.update(cut=cut, bad_duration=bad_dur, late=late)

    # overlaps between events. Flights that leave together (80 ms) are one group; a deal (cards
    # with no face yet, one after another) is one event. Two groups on the table at once = overlap.
    rows.sort(key=lambda r: (r[0], r[1], str(r[2:])))
    groups = []
    for r in rows:
        if groups and r[0] - groups[-1]["start"] < 80:
            groups[-1]["end"] = max(groups[-1]["end"], r[1]); groups[-1]["cards"].add(r[2])
        else:
            groups.append({"start": r[0], "end": r[1], "cards": {r[2]}})
    events = []
    for g in groups:
        for e in reversed(events[-6:]):
            deal_chain = (None in g["cards"]) and (None in e["cards"]) and g["start"] - e["end"] < 400
            if deal_chain:
                e["end"] = max(e["end"], g["end"]); e["cards"] |= g["cards"]; break
        else:
            events.append(dict(g))
    over = []
    for g, h in zip(events, events[1:]):
        if h["start"] < g["end"] - 60:
            over.append((sorted(c for c in g["cards"] if c)[:2], sorted(c for c in h["cards"] if c)[:2], round(g["end"] - h["start"])))
    out["overlaps"] = over
    out["events"] = len(events)

    # a card that appears on the table with no flight of that card just before
    def win(a):                  # the flight's window on the animation timeline (what the eye sees)
        if a.get("tstart") is not None:
            s = a["tstart"] + a["delay"]
            return s, s + a["dur"]
        return a["start"], (a["end"] or a["start"])
    deal = []                    # a deal = the face-down flights that follow each other (one chain)
    for s, e in sorted(win(a) for a in anims if a["start"] and not a["card"]):
        if deal and s - deal[-1][1] < 700:
            deal[-1] = (deal[-1][0], max(deal[-1][1], e))
        else:
            deal.append((s, e))
    nofly = []
    for t, zone, sign, card in d["moves"]:
        if sign != "+" or zone != "table":
            continue
        if any(s - 450 <= t <= e + 900 for s, e in deal):
            continue                                              # part of a deal
        if t - d["t0"] < 2500:
            continue                                              # the page's first draw
        if not any(a["card"] == card and a["start"] and win(a)[0] - 500 <= t <= win(a)[1] + 250 for a in anims):
            nofly.append((round(t - d["t0"]), card))
    out["no_flight"] = nofly

    # frames, long tasks (whole run and during flights)
    fr = [f for f in d["frames"] if f[1] < 1000]
    out["frame_p95"] = round(pct([f[1] for f in fr], 0.95), 1)
    infl = [f[1] for f in fr if any(s <= f[0] <= e for s, e, *_ in rows)]
    out["frame_p95_flight"] = round(pct(infl, 0.95), 1)
    out["frames"] = len(fr)
    lt = [l for l in d["long"]]
    reads = d.get("reads") or []
    out["layout_reads"] = len(reads)
    out["layout_reads_flight"] = len([x for x in reads if any(s <= x <= e for s, e, *_ in rows)])
    out["long_tasks"] = len(lt)
    out["long_tasks_flight"] = len([l for l in lt if any(s <= l[0] <= e for s, e, *_ in rows)])

    # turn indicator
    tr = d["turn"]
    # Between a played card and the next state snapshot the old turn is over and the new one is not
    # announced yet: nobody is on the clock then (not a missing bar). The length of that window is
    # reported on its own as turn_handover_ms.
    evs = [e for e in d.get("ev", []) if e.get("name") in ("card_played", "cards_captured", "state_snapshot")]
    handover = []
    for i, e in enumerate(evs):
        if e["name"] == "state_snapshot":
            continue
        end = next((x.get("handled") or x["arrived"] for x in evs[i + 1:] if x["name"] == "state_snapshot"), None)
        if end is not None:
            handover.append((e["arrived"], end + 150))
    out["turn_handover_ms"] = max([b - a - 150 for a, b in handover] or [0])
    worst, cur = 0, 0
    wrong = timed = missing = dots_only = 0
    by_key = {}
    for row in tr:
        t, who, ring, dots, host, has_turn, tmine = row[:7]
        key = row[9] if len(row) > 9 else ""
        if not has_turn or any(a <= t <= b for a, b in handover):
            cur = 0
            continue
        timed += 1
        by_key.setdefault(key, [0, 0])
        by_key[key][0] += 1
        if not ring:
            missing += 1; by_key[key][1] += 1
            cur += 100; worst = max(worst, cur)
            if dots:
                dots_only += 1
        else:
            cur = 0
            if (tmine == "me") != (host == "me"):
                wrong += 1
    turns_missing = [k for k, (n, m) in by_key.items() if n >= 8 and m / n > 0.25]
    out.update(timed_samples=timed, timer_missing=missing, timer_wrong_host=wrong, timer_dots_only=dots_only,
               timer_worst_gap_ms=worst, timed_turns=len(by_key), timed_turns_missing_bar=len(turns_missing))

    # my turn but nothing playable for a long time, with nothing moving
    stuck, run = 0, 0
    for row in tr:
        if row[1] == "me" and row[7] == 0 and row[8] == 0:
            run += 100; stuck = max(stuck, run)
        else:
            run = 0
    out["stuck_ms"] = stuck
    out["errors"] = d["errors"][:3]
    return out


def problems(m):
    p = []
    if m["cut"]: p.append("skipped or cut animations: %s" % m["cut"][:3])
    if m["bad_duration"]: p.append("duration off by >10%%: %s" % m["bad_duration"][:3])
    if m["overlaps"]: p.append("overlapping events: %s" % m["overlaps"][:3])
    if m["no_flight"]: p.append("cards that appeared without flying: %s" % m["no_flight"][:3])
    if m["timed_turns_missing_bar"]: p.append("timer bar missing in %d turns" % m["timed_turns_missing_bar"])
    if m["timer_wrong_host"]: p.append("timer on the wrong player (%d samples)" % m["timer_wrong_host"])
    if m["stuck_ms"] > 4000: p.append("my turn, nothing playable for %d ms" % m["stuck_ms"])
    return p
