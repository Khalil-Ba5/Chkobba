"""Deal check on production: 4 windows 390x844, cpu <rate>. Snapshots after the
opening deal (+0, +3, +6 s) and after the second deal (12 moves, then idle).
Leftover flying/reveal elements are listed with size, opacity and animations.
usage: python t2check.py <cpu> <out.json>"""
import json, os, sys, time
cpu, outf = sys.argv[1], sys.argv[2]
sys.argv = [sys.argv[0], cpu, "0", outf]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import t2prod as T
H, BASE = T.H, T.BASE

STRAY = r"""(()=>[...document.querySelectorAll('body > .card, body > [class*="fly"], .opp-reveal-card, .card-in-flight')].map(e=>{
 const r=e.getBoundingClientRect(), cs=getComputedStyle(e);
 return {cls:String(e.className).slice(0,50), parent:(e.parentElement&&(e.parentElement.id||e.parentElement.className)||'').slice(0,30),
   w:Math.round(r.width), h:Math.round(r.height), x:Math.round(r.left), y:Math.round(r.top), op:cs.opacity, vis:cs.visibility,
   disp:cs.display, anims:e.getAnimations({subtree:true}).filter(a=>a.playState==='running').length};}))()"""


def snap(W, when):
    return {"when": when, "windows": [c.js(T.SNAP) for c in W], "stray": [c.js(STRAY) for c in W]}


def main():
    W = [T.browser() for _ in range(4)]
    out = {"snaps": []}; room = None
    try:
        for c, n in zip(W, ["Perf A", "Perf B", "Perf C", "Perf D"]):
            H.set_name(c, BASE, n)
        room = json.loads(H.post(W[0], "/api/t/create", "{target_score:11}"))["room_id"]
        H.go(W[0], BASE, "/t/" + room, 1.0)
        for c in W[1:]:
            H.post(c, f"/api/t/{room}/join"); H.go(c, BASE, "/t/" + room, 1.0)
        for c in W:
            c.call("Emulation.setCPUThrottlingRate", rate=int(cpu))
        time.sleep(2)
        H.post(W[0], f"/api/t/{room}/start")
        end = time.time() + 60
        while time.time() < end and not all(c.js("!!(window.__sync&&window.__sync.ready)") for c in W):
            time.sleep(0.2)
        for dt in (0, 3, 6):
            if dt: time.sleep(3)
            out["snaps"].append(snap(W, f"opening +{dt}s"))
        moves = 0
        while moves < 12:
            for c in W:
                if c.js(T.STEP) == "tap":
                    moves += 1; time.sleep(0.3); c.js(T.PICK)
                    if moves >= 12: break
            time.sleep(0.25)
        time.sleep(5)                       # the second deal plays out; the next clock runs 12 s
        out["snaps"].append(snap(W, "second deal +5s"))
        out["console"] = [c.log[:10] for c in W]
    finally:
        if room:
            for c in W:
                try:
                    c.call("Emulation.setCPUThrottlingRate", rate=1); H.post(c, f"/api/t/{room}/leave")
                except Exception:
                    pass
        json.dump(out, open(outf, "w", encoding="utf-8"), ensure_ascii=False)
        H.cleanup()


main()
