"""The opening deal in one window at 390x844, as a player's first game.

usage: python deal1.py <cpu_rate> <runs> <out.json>

Each run is a fresh browser (empty cache, like a first visit): the lobby (it
creates the guest), the home page, then a practice game. On the game page,
frames and long tasks (tools/perf/monitor.js) during the opening deal: from
the deal's first call (animateDeal or dealItems) to the last of its flights. One window only,
so four browsers on one machine do not starve each other of CPU (t2prod.py's
four windows got 0-4 frames in the deal's first 1.6 s, before and after).
Reports per run: the worst frame of the deal proper (up to the bot's first
card reveal) and of the whole run of animations (with that reveal), frames
over 50 ms with the marks around them, long tasks, and long animation frames
split into script / style+layout+paint.
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prodlib
import harness as H

CPU = int(sys.argv[1]); RUNS = int(sys.argv[2]); OUTF = sys.argv[3]
BASE = prodlib.BASE
MON = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "monitor.js"), encoding="utf-8").read()


# Long animation frames split into script / style+layout / the rest (paint, GPU).
LOAF = r"""(function(){ window.__loaf = []; try { new PerformanceObserver(function(l){ l.getEntries().forEach(function(e){
  var sc = 0; (e.scripts || []).forEach(function(x){ sc += x.duration; });
  window.__loaf.push([e.startTime, e.duration, Math.round(sc),
    e.styleAndLayoutStart ? Math.round(e.startTime + e.duration - e.styleAndLayoutStart) : 0,
    e.renderStart ? Math.round(e.styleAndLayoutStart - e.renderStart) : 0]); }); })
  .observe({type: 'long-animation-frame', buffered: true}); } catch (e) {} })();"""


def wait(c, expr, cap=30):
    end = time.time() + cap
    while time.time() < end:
        c.pump(0.2)
        try:
            if c.js(expr, timeout=5): return True
        except Exception:
            pass
    return False


def deal_frames(pm):
    f, a = pm["f"], pm["a"]
    deals = [t for t, n in pm["ev"] if n in ("animateDeal", "dealItems")]
    if not deals: return None
    s = deals[0]
    # From the call (a late first frame counts) to when no animation has run
    # for 200 ms after the first one did.
    e, last = s, None
    for i in range(len(f)):
        if f[i] < s: continue
        if a[i] > 0: last = f[i]
        elif last is not None and f[i] - last > 200: break
        elif last is None and f[i] - s > 5000: break
        e = f[i]
    fr = [x for x in f if s <= x <= e]
    gaps = [b - x for x, b in zip(fr, fr[1:])]
    # The deal proper: up to the bot's first card reveal (its 3D flip follows
    # the deal when the bot plays first).
    rv = next((t for t, n in pm["ev"] if n == "opp_reveal" and t >= s), e)
    dg = [b - x for x, b in zip(fr, fr[1:]) if b <= rv]
    lt = [d for t, d in pm["lt"] if s <= t <= e]
    return {"start": round(s), "ms": round(e - s), "frames": len(fr), "worst": round(max(gaps)) if gaps else None,
            "deal_ms": round(rv - s), "deal_worst": round(max(dg)) if dg else None,
            "over50": sum(g > 50 for g in gaps), "long_tasks": len(lt), "lt_ms": round(sum(lt)),
            # Each frame over 50 ms: [ms after the deal's call, length], and the marks around it.
            "slow": [[round(fr[i] - s), round(g), sorted({n for t, n in pm["ev"] if fr[i] - 150 <= t <= fr[i] + g})] for i, g in enumerate(gaps) if g > 50],
            # Long frames: [ms after the call, length, script ms, style+layout+paint ms, rAF ms].
            "loaf": [[round(t - s), round(d), sc, sl, ra] for t, d, sc, sl, ra in pm.get("loaf2", []) if s - 50 <= t <= e][:6]}


def main():
    out = {"cpu": CPU, "runs": []}
    try:
        for r in range(RUNS):
            c = prodlib.browser(w=390, h=844, mobile=True)
            c.call("Page.addScriptToEvaluateOnNewDocument", source=MON)
            c.call("Page.addScriptToEvaluateOnNewDocument", source=LOAF)
            c.call("Page.navigate", url=BASE + "/lobby"); wait(c, "document.readyState==='complete'")
            c.call("Page.navigate", url=BASE + "/"); wait(c, "!!document.getElementById('solo-form')")
            c.call("Emulation.setCPUThrottlingRate", rate=CPU)
            c.js("document.getElementById('solo-form').submit(); 1")
            time.sleep(0.5)    # the practice game is served at / after the POST
            wait(c, "document.readyState==='complete' && !!document.getElementById('hand-cards')", 20)
            # The cut card comes first: keep it as soon as the button shows (the
            # quickest a player could), so the deal starts right after the load.
            wait(c, "(function(){var k=document.getElementById('cut-keep-btn');"
                    "if(k&&k.offsetParent){k.click();return 1;}"
                    "return document.querySelectorAll('#hand-cards .hand-card').length>0})()", 15)
            row = {"tap_ms": round(c.js("performance.now()"))}
            time.sleep(4.0 * max(1, CPU / 2))
            pm = json.loads(c.js("JSON.stringify(window.__pm)"))
            pm["loaf2"] = json.loads(c.js("JSON.stringify(window.__loaf||[])"))
            row.update(deal_frames(pm) or {"ev": [n for t, n in pm["ev"]][:12]})
            out["runs"].append(row)
            print("run", r, json.dumps(row), flush=True)
            H.subprocess.run(["taskkill", "/PID", str(c.proc.pid), "/T", "/F"], capture_output=True)
    finally:
        # Runs whose deal was caught whole (a run can miss the start of it).
        rows = [x for x in out["runs"] if x.get("worst") is not None and x.get("frames", 0) >= 60]
        if rows:
            ws = sorted(x["worst"] for x in rows)
            ds = sorted(x["deal_worst"] for x in rows if x.get("deal_worst") is not None)
            out["summary"] = {"n": len(rows), "worst_median": ws[len(ws) // 2], "worst_max": ws[-1],
                              "deal_worst_median": ds[len(ds) // 2] if ds else None, "deal_worst_max": ds[-1] if ds else None,
                              "over50_mean": round(sum(x["over50"] for x in rows) / len(rows), 1)}
            print("summary", json.dumps(out["summary"]))
        json.dump(out, open(OUTF, "w", encoding="utf-8"), indent=1)
        H.cleanup()


if __name__ == "__main__":
    main()
