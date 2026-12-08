"""Animation frame audit.

usage: python perf.py <outdir> <port> <label> [modes] [configs]
  modes:   solo,online,team          (default all)
  configs: 1920x1080@1,1920x1080@4,390x844@1,390x844@4 (default all)
Writes <outdir>/<label>.json (per config/mode/animation) and Chrome traces.
"""
import json, os, sys, time, gzip
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness as H

OUT = os.path.abspath(sys.argv[1]); os.makedirs(OUT, exist_ok=True)
PORT = int(sys.argv[2]); LABEL = sys.argv[3]
MODES = (sys.argv[4] if len(sys.argv) > 4 else "solo,online,team").split(",")
CONFIGS = (sys.argv[5] if len(sys.argv) > 5 else "1920x1080@1,1920x1080@4,390x844@1,390x844@4").split(",")
TURNS = int(os.environ.get("TURNS", "24"))
HEADED = os.environ.get("HEADED") == "1"
BASE = f"http://127.0.0.1:{PORT}"
MON = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "monitor.js"), encoding="utf-8").read()
TRACE_CATS = ["devtools.timeline", "disabled-by-default-devtools.timeline", "disabled-by-default-devtools.timeline.frame",
              "blink.user_timing", "cc", "viz", "benchmark", "loading"]

STEP = r"""(()=>{
const vis=e=>!!e&&e.getClientRects().length>0&&getComputedStyle(e).display!=='none'&&getComputedStyle(e).visibility!=='hidden';
const mo=document.getElementById('match-over-modal')||document.getElementById('team-match-over');
if(vis(mo)) return 'over';
const k=document.getElementById('cut-keep-btn'); if(vis(k)){k.click();return 'cut';}
const nx=[document.getElementById('rop-next-btn'),document.getElementById('team-next-round'),
  ...[...document.querySelectorAll('a.btn-stamp,button.btn-stamp')].filter(b=>/Next Round|next/i.test(b.textContent))].find(vis);
if(nx){nx.click();return 'next';}
const o=document.querySelector('.capture-option'); if(vis(o)){o.click();return 'pick';}
const want=window.__want;
const h=[...document.querySelectorAll('#hand-cards .hand-card.selectable')];
if(!h.length) return 'wait';
let x=want&&h.find(e=>(e.dataset.cardStr||'')===want);
if(want&&!x) return 'wait';
window.__want=null;
if(!x){const t=[...document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)')].map(e=>(e.dataset.cardStr||'').slice(0,-1));
 x=h.find(e=>t.includes((e.dataset.cardStr||'').slice(0,-1)))||h[0];}
x.click(); return 'tap:'+(x.dataset.cardStr||'');})()"""
PICK = "(()=>{const o=document.querySelector('.capture-option');if(o)o.click();for(let i=0;i<4;i++){const x=document.querySelector('#table-cards .table-card.valid-capture:not(.selected)');if(x)x.click()}})()"
SUITS = "♦♥♠♣"; RANKS = ["A", "2", "3", "4", "5", "6", "7", "Q", "J", "K"]


def rig(c, room, seat, scene):
    """Try card combinations until the server accepts one. Returns the card to play or None."""
    tries = []
    if scene == "chkobba":
        for r in RANKS:
            for s1 in SUITS:
                for s2 in SUITS:
                    if s1 != s2 and not (r == "7" and "♦" in (s1, s2)):
                        tries.append(([r + s1], [r + s2]))
    elif scene == "haya":
        for s in "♠♣♥":
            for k in ["K♣", "K♠", "K♥", "Q♣", "Q♠", "J♣", "J♠"]:
                tries.append((["7" + s], ["7♦", k]))
    elif scene == "play":
        for a in ["A♣", "A♠", "A♥", "2♣", "2♠"]:
            for k in ["K♣", "K♠", "K♥", "K♦", "J♣", "J♠"]:
                tries.append(([a], [k]))
    for hand, table in tries:
        r = c.js("fetch('/__test/rig',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(%s)}).then(r=>r.json())"
                 % json.dumps({"room_id": room, "hands": {str(seat): hand}, "table": table}, ensure_ascii=False))
        if r and r.get("ok"):
            c.js("window.__pm&&window.__pm.mark('rig'); 1")
            c.js("window.Game.socket.emit('request_resync',{room_id:%s}); 1" % json.dumps(room))
            time.sleep(0.9)
            c.js("window.__want=%s; 1" % json.dumps(hand[0], ensure_ascii=False))
            return hand[0]
    return None


def my_turn(c):
    return c.js("(()=>{const e=window._gameEngine,s=e&&e.getState&&e.getState();return !!(s&&s.human_is_current&&!s.round_over&&!s.has_pending_bot&&!s.awaiting_cut_choice&&document.querySelectorAll('#hand-cards .hand-card.selectable').length)})()")


def new_page(cfg):
    size, thr = cfg.split("@"); w, h = map(int, size.split("x")); mobile = w < 600
    c = H.browser("chrome", headless=not HEADED, w=w, h=h, mobile=mobile)
    c.call("Page.addScriptToEvaluateOnNewDocument", source=MON)
    c.call("Emulation.setCPUThrottlingRate", rate=int(thr))
    return c


def trace_start(c):
    c.call("Tracing.start", transferMode="ReturnAsStream",
           traceConfig={"includedCategories": TRACE_CATS, "recordMode": "recordContinuously"})


def trace_end(c, path):
    c.call("Tracing.end")
    stream = None
    for _ in range(600):
        for m in c.events:
            if m.get("method") == "Tracing.tracingComplete":
                stream = m["params"].get("stream")
        if stream: break
        c.pump(0.1)
    c.events.clear()
    if not stream: return None
    chunks = []
    while True:
        r = c.call("IO.read", handle=stream, size=4 << 20)
        chunks.append(r.get("data", ""))
        if r.get("eof"): break
    c.call("IO.close", handle=stream)
    data = "".join(chunks)
    with gzip.open(path, "wt", encoding="utf-8") as f: f.write(data)
    return 'saved'


def play_solo(c):
    H.go(c, BASE, "/lobby", 1.0)
    H.go(c, BASE, "/", 1.5)
    c.js("document.getElementById('solo-form').submit()"); time.sleep(4)
    room = c.js("window.Game&&window.Game.roomId")
    seat = c.js("(window.Game&&window.Game.mySeat)||0")
    plan = ["chkobba", "haya", None, "play"]
    turns, t0 = 0, time.time()
    while turns < TURNS and time.time() - t0 < 420:
        if my_turn(c):
            scene = plan[turns % len(plan)]
            if scene: rig(c, room, seat, scene)
            r = c.js(STEP)
            if r and r.startswith("tap"):
                time.sleep(0.35); c.js(PICK); turns += 1
        else:
            r = c.js(STEP)
            if r == "over":
                break
        time.sleep(0.25)
    return turns


def play_team(c):
    H.go(c, BASE, "/team", 2)
    c.js("document.querySelector('form[action$=\"/team/start\"]').submit()"); time.sleep(5)
    turns, t0 = 0, time.time()
    while turns < TURNS and time.time() - t0 < 300:
        r = c.js(STEP)
        if r and r.startswith("tap"): turns += 1; time.sleep(0.35); c.js(PICK)
        if r == "over": break
        time.sleep(0.3)
    return turns


def analyze(pm, frame_ms=1000 / 60):
    f, a = pm["f"], pm["a"]
    runs, cur = [], None
    for i in range(1, len(f)):
        on = a[i] > 0 or a[i - 1] > 0
        if on:
            if cur and f[i - 1] - cur[1] <= 60: cur[1] = f[i]
            else:
                cur = [f[i - 1], f[i]]; runs.append(cur)
    prio = [("chkobba", ("chkobbaAnimation", "chkobba_banner")), ("7aya", ("7aya", "flyToPile:7aya")),
            ("opponent", ("opp_reveal",)), ("deal", ("animateDeal", "animateOpeningDeal", "dealItems", "flyFromDeckToEl", "drawCards")),
            ("round_sweep", ("animateRoundEndSweep",)), ("capture", ("flyToPile",)), ("play", ("scatterAndFlip",))]
    out = {}
    for s, e in runs:
        tags = {n for t, n in pm["ev"] if s - 80 <= t <= e}
        label = "other"
        if "rig" in tags: label = "test_rig"
        for name, keys in ([] if label == "test_rig" else prio):
            if tags & set(keys): label = name; break
        d = out.setdefault(label, {"n": 0, "ms": 0.0, "frames": 0, "dropped": 0, "worst": 0.0, "long_tasks": 0, "lt_ms": 0.0,
                                   "loaf_blocking": 0, "loaf_scripts": []})
        d["n"] += 1; d["ms"] += e - s
        for i in range(1, len(f)):
            if s < f[i] <= e:
                dt = f[i] - f[i - 1]; d["frames"] += 1
                d["dropped"] += max(0, round(dt / frame_ms) - 1); d["worst"] = max(d["worst"], dt)
        for t, dur in pm["lt"]:
            if t < e and t + dur > s: d["long_tasks"] += 1; d["lt_ms"] += dur
        for t, dur, blk, scr in pm["loaf"]:
            if t < e and t + dur > s:
                d["loaf_blocking"] += 1
                if scr and len(d["loaf_scripts"]) < 6: d["loaf_scripts"].append(f"{dur:.0f}ms {scr}")
    for d in out.values():
        d["expected"] = round(d["ms"] / frame_ms)
        d["drop_pct"] = round(100 * d["dropped"] / max(1, d["expected"]), 1)
        d["fps"] = round(1000 * d["frames"] / max(1, d["ms"]), 1)
        d["ms"] = round(d["ms"]); d["worst"] = round(d["worst"], 1); d["lt_ms"] = round(d["lt_ms"])
    dts = sorted(f[i] - f[i - 1] for i in range(1, len(f)))
    base = dts[len(dts) // 2] if dts else None
    return out, base


def main():
    srv = H.Server(PORT, extra_env={"CHKOBBA_TEST_HOOKS": "1"}).start()
    results = {}
    try:
        for cfg in CONFIGS:
            for mode in MODES:
                key = f"{mode} {cfg}"
                print("==", key, flush=True)
                try:
                    if mode == "online":
                        a = new_page(cfg); b = new_page(cfg)
                        H.set_name(a, BASE, "Khalil"); H.set_name(b, BASE, "Yasmine")
                        trace_start(b)
                        H.start_online(a, b, BASE)
                        time.sleep(6)
                        turns, t0 = 0, time.time()
                        while turns < TURNS and time.time() - t0 < 360:
                            for c in (a, b):
                                r = c.js(STEP)
                                if r and r.startswith("tap"): turns += 1; time.sleep(0.35); c.js(PICK)
                            time.sleep(0.3)
                        obs = b
                    else:
                        obs = new_page(cfg); trace_start(obs)
                        turns = play_solo(obs) if mode == "solo" else play_team(obs)
                    time.sleep(2)
                    tr = trace_end(obs, os.path.join(OUT, f"{LABEL}_{mode}_{cfg.replace('@', '_cpu')}.json.gz"))
                    pm = obs.js("JSON.stringify(window.__pm)")
                    open(os.path.join(OUT, f"{LABEL}_{mode}_{cfg.replace('@', '_cpu')}.pm.json"), "w", encoding="utf-8").write(pm)
                    pm = json.loads(pm)
                    anims, base = analyze(pm)
                    results[key] = {"turns": turns, "frame_median_ms": round(base, 2) if base else None,
                                    "trace_frames": tr, "anims": anims, "console": obs.log[:8]}
                    print(json.dumps(results[key], ensure_ascii=False), flush=True)
                except Exception as exc:
                    import traceback; traceback.print_exc()
                    results[key] = {"error": str(exc)}
                finally:
                    H.cleanup(); H.PROCS.clear()
                json.dump(results, open(os.path.join(OUT, LABEL + ".json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    finally:
        H.cleanup(); srv.stop()


if __name__ == "__main__":
    main()
