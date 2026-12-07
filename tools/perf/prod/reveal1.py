"""The bot's card reveal (3D flip) in one window at 390x844.

usage: python reveal1.py <cpu_rate> <reveals> <out.json> [shot.png]

A fresh browser plays a practice game (tools/perf/perf.py's STEP: keep the
cut card, play a matching card or the first one) until the bot has revealed
<reveals> cards. For each reveal (the 'opp_reveal' mark of
tools/perf/monitor.js): the worst frame from the mark to the end of the flip
and its settle (600 ms), frames over 50 ms, and long animation frames split
into script / style+layout+paint.

BENCH=1: no game either; the reveals of BENCH_CARDS, one a second, on the
game page.

With shot.png: no game is played. A 7♦ and a K♥ are revealed on the game
page (ChkAnim.revealCard), each held at the midpoint of its flip (the
transition paused at half its duration), and saved as shot_7D.png /
shot_KH.png.
"""
import base64, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prodlib
import harness as H
from deal1 import LOAF, wait

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from perf import STEP, trace_start, trace_end  # noqa: E402

CPU = int(sys.argv[1]); N = int(sys.argv[2]); OUTF = sys.argv[3]
SHOT = sys.argv[4] if len(sys.argv) > 4 else None
BASE = prodlib.BASE
MON = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "monitor.js"), encoding="utf-8").read()
WINDOW_MS = 600

# A reveal of its own (not the game's, which the game replaces with a moving
# copy once the flip ends), held at the midpoint of its flip: the transition
# paused at half its duration.
HOLD = r"""(function(card){
  var z = document.createElement('div');
  z.style.cssText = 'position:fixed;left:0;top:0;width:100vw;height:100vh;z-index:2000;pointer-events:none;background:#14382a;';
  document.body.appendChild(z);
  var back = document.querySelector('#bot-cards .card-back') || document.querySelector('.card-back');
  var ar = back ? back.getBoundingClientRect() : {left: 150, top: 120, width: 50, height: 75};
  ar = {left: 120, top: 330, width: ar.width, height: ar.height};
  var r = ChkAnim.revealCard(z, ar, card, {x: 195, y: 360});
  return new Promise(function(done){
    (function look(){
      var inner = r.querySelector('.opp-reveal-inner');
      var an = r.classList.contains('flipping') && inner.getAnimations().filter(function(a){ return a.transitionProperty === 'transform'; })[0];
      if (!an) return requestAnimationFrame(look);
      var d = an.effect.getComputedTiming().duration;
      an.pause(); an.currentTime = d / 2;
      requestAnimationFrame(function(){ requestAnimationFrame(function(){
        var b = r.getBoundingClientRect(); done({x: b.left, y: b.top, w: b.width, h: b.height, d: d});
      }); });
    })();
  });
})(%s)"""


# BENCH=1: reveals of these cards in the bot's hand zone (.opp-zone), as the game does.
BENCH_CARDS = ["7♦", "K♥", "3♣", "Q♠", "A♥", "J♦", "5♠", "K♣", "2♦", "Q♥"]
BENCH = r"""(function(cards){
  // Where the game turns the bot's card: its hand zone, inside the 3D table.
  var z = document.querySelector('.opp-zone');
  var back = document.querySelector('#bot-cards .card-back');
  var b = back ? back.getBoundingClientRect() : {left: 150, top: 120, width: 44, height: 66};
  var ar = {left: b.left, top: b.top, width: b.width, height: b.height};
  cards.forEach(function(card, i){
    setTimeout(function(){
      window.__pm.mark('bench_reveal');
      var r = ChkAnim.revealCard(z, ar, card, null);
      setTimeout(function(){ r.remove(); }, 800);
    }, i * 1000);
  });
  return 1;
})(%s)""" % json.dumps(BENCH_CARDS, ensure_ascii=False)


def per_reveal(pm, mark="opp_reveal"):
    f = pm["f"]
    rows = []
    for t, n in pm["ev"]:
        if n != mark: continue
        fr = [x for x in f if t <= x <= t + WINDOW_MS]
        gaps = [b - a for a, b in zip(fr, fr[1:])]
        if fr and fr[0] - t > 0: gaps.insert(0, fr[0] - t)      # a late first frame counts
        lo = [[round(s - t), round(d), sc, sl] for s, d, sc, sl, ra in pm.get("loaf2", []) if t - 20 <= s <= t + WINDOW_MS]
        rows.append({"at": round(t), "frames": len(fr), "worst": round(max(gaps)) if gaps else None,
                     "over50": sum(g > 50 for g in gaps), "loaf": lo})
    return rows


def main():
    c = prodlib.browser(w=390, h=844, mobile=True)
    out = {"cpu": CPU}
    try:
        c.call("Page.addScriptToEvaluateOnNewDocument", source=MON)
        c.call("Page.addScriptToEvaluateOnNewDocument", source=LOAF)
        c.call("Page.navigate", url=BASE + "/lobby"); wait(c, "document.readyState==='complete'")
        c.call("Page.navigate", url=BASE + "/"); wait(c, "!!document.getElementById('solo-form')")
        c.call("Emulation.setCPUThrottlingRate", rate=CPU)
        c.js("document.getElementById('solo-form').submit(); 1")
        time.sleep(0.5)
        wait(c, "document.readyState==='complete' && !!document.getElementById('hand-cards')", 20)
        if SHOT:
            # Only the picture: the midpoint of the flip for a number card and a picture card.
            time.sleep(1.5)
            shots = []
            for card in ("7♦", "K♥"):
                b = c.js(HOLD % json.dumps(card, ensure_ascii=False))
                pad = 40
                clip = {"x": max(0, b["x"] - pad), "y": max(0, b["y"] - pad), "width": b["w"] + 2 * pad,
                        "height": b["h"] + 2 * pad, "scale": 2}
                name = SHOT.replace(".png", "_%s.png" % ("7D" if card == "7♦" else "KH"))
                open(name, "wb").write(base64.b64decode(c.call("Page.captureScreenshot", format="png", clip=clip)["data"]))
                c.js("document.querySelectorAll('.opp-reveal-card').forEach(function(n){ n.parentNode.remove(); }); 1")
                shots.append({"card": card, "file": name, "rect": b})
            out["shots"] = shots
            print("shots", json.dumps(shots, ensure_ascii=False))
            return
        if os.environ.get("BENCH"):
            # The same reveals every run, nothing else moving: the cards below,
            # one a second, each removed once it has flipped.
            time.sleep(2.0)
            c.js(BENCH)
            time.sleep(len(BENCH_CARDS) * 1.0 * max(1, CPU / 2) + 1.5)
            pm = json.loads(c.js("JSON.stringify(window.__pm)"))
            pm["loaf2"] = json.loads(c.js("JSON.stringify(window.__loaf||[])"))
            out["reveals"] = per_reveal(pm, "bench_reveal")
            ws = [r["worst"] for r in out["reveals"] if r["worst"] is not None]
            out["summary"] = {"n": len(ws), "first": ws[0], "later_max": max(ws[1:]),
                              "median": sorted(ws)[len(ws) // 2], "max": max(ws)}
            for r in out["reveals"]: print("reveal", json.dumps(r), flush=True)
            print("summary", json.dumps(out["summary"]), flush=True)
            return
        if os.environ.get("TRACE"): trace_start(c)          # TRACE=<file.json.gz>: a Chrome trace of the game
        end = time.time() + 60 * max(1, CPU / 2)
        while time.time() < end:
            if (c.js("window.__pm.ev.filter(function(e){return e[1]==='opp_reveal'}).length") or 0) >= N:
                time.sleep(1.0); break
            if c.js(STEP) == "over": break
            time.sleep(0.25)
        pm = json.loads(c.js("JSON.stringify(window.__pm)"))
        pm["origin"] = c.js("performance.timeOrigin")
        pm["loaf2"] = json.loads(c.js("JSON.stringify(window.__loaf||[])"))
        if os.environ.get("TRACE"): trace_end(c, os.environ["TRACE"])
        out["origin"] = pm["origin"]
        out["reveals"] = per_reveal(pm)
        ws = [r["worst"] for r in out["reveals"] if r["worst"] is not None]
        if ws:
            out["summary"] = {"n": len(ws), "first": ws[0], "later_max": max(ws[1:]) if ws[1:] else None,
                              "median": sorted(ws)[len(ws) // 2], "max": max(ws)}
        for r in out["reveals"]: print("reveal", json.dumps(r), flush=True)
        print("summary", json.dumps(out.get("summary")), flush=True)
    finally:
        json.dump(out, open(OUTF, "w", encoding="utf-8"), indent=1)
        H.cleanup()


if __name__ == "__main__":
    main()
