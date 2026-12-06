"""Part 2 robustness checks on an online 1v1 (two Chrome clients).

usage: python robust.py <port> [w h]
Cases: normal play with Chkobba/7aya, double-click and rapid taps, a hidden
(frozen) tab mid-animation, rotation mid-animation, a refresh mid-game,
reduced motion.  Each case reports the DOM/state check, clipping, covering,
the longest input block and console errors.
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness as H
sys.argv = [sys.argv[0], os.path.join(os.path.dirname(os.path.abspath(__file__)), "out"), "0", "x"] + sys.argv[1:]
PORT = int(sys.argv[4]) if len(sys.argv) > 4 else 5790
W, HH = (int(sys.argv[5]), int(sys.argv[6])) if len(sys.argv) > 6 else (390, 844)
import perf as P  # STEP, PICK, rig helpers (argv parsed above)
BASE = f"http://127.0.0.1:{PORT}"
RB = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "robmon.js"), encoding="utf-8").read()
RESULTS = {}

STATE = """(()=>{const e=window._gameEngine,s=e&&e.getState&&e.getState();if(!s)return null;
return {mine:!!s.human_is_current,hand:(s.human_hand||[]).length,opp:s.bot_hand_count,seq:window.Game.lastSeq,
 table:(s.table_slots||[]).filter(x=>x&&x.card).map(x=>x.card).sort().join(','),
 fly:document.querySelectorAll('.card-in-flight,.opp-reveal-card').length,
 check:(window.ChkAnim.checkDom()||[]),mm:window.ChkAnim.mismatches.length,
 ro:!!s.round_over,mo:!!s.match_over,cut:!!s.awaiting_cut_choice}})()"""


def page(w=W, h=HH):
    c = H.browser("chrome", w=w, h=h, mobile=w < 600)
    c.call("Page.addScriptToEvaluateOnNewDocument", source=RB)
    return c


def st(c):
    return c.js(STATE)


def settle(c, secs=3.0):
    """Wait until nothing flies, then a little more."""
    end = time.time() + secs + 6
    time.sleep(secs)
    while time.time() < end:
        s = st(c)
        if s and not s["fly"]: break
        time.sleep(0.2)
    time.sleep(0.4)
    return st(c)


def who_moves(a, b):
    for c in (a, b):
        s = st(c)
        if s and s["mine"] and c.js("document.querySelectorAll('#hand-cards .hand-card.selectable').length") > 0:
            return c
    return None


def advance(a, b, secs=20):
    """Clear cut / next-round screens until someone can play."""
    end = time.time() + secs
    while time.time() < end:
        c = who_moves(a, b)
        if c: return c
        for x in (a, b):
            r = x.js(P.STEP.replace("x.click(); return 'tap:'", "return 'can:'"))
            if r == "over": return None
        time.sleep(0.25)
    return None


def tap(c):
    r = c.js(P.STEP)
    if r and r.startswith("tap"):
        time.sleep(0.3); c.js(P.PICK); return True
    return False


def report(name, a, b, extra=None):
    out = {}
    for tag, c in (("A", a), ("B", b)):
        s = settle(c, 0.5)
        rb = c.js("JSON.stringify(window.__rb)")
        rb = json.loads(rb)
        out[tag] = {"dom_vs_state": s["check"] if s else "no state", "mismatch_log": s["mm"] if s else None,
                    "in_flight_left": s["fly"] if s else None, "clipped": rb["clip"][-5:], "covered": rb["cover"][-5:],
                    "input_block_max_ms": rb["blockMax"],
                    "blocks_over_1500": [x for x in rb["block"] if x > 1500], "why": rb.get("why", [])[-3:],
                    "console": [l for l in c.log if "favicon" not in l][-6:]}
        c.js("window.__rb.clip=[];window.__rb.cover=[];window.__rb.block=[];window.__rb.blockMax=0;window.__rb.why=[];1")
        c.log.clear()
    sa, sb = st(a), st(b)
    out["same_table"] = bool(sa and sb and sa["table"] == sb["table"])
    out["counts_agree"] = bool(sa and sb and sa["hand"] == sb["opp"] and sb["hand"] == sa["opp"])
    out["over"] = [sa and (sa["ro"], sa["mo"]), sb and (sb["ro"], sb["mo"])]
    if extra: out.update(extra)
    RESULTS[name] = out
    print(name, json.dumps(out, ensure_ascii=False), flush=True)


def solo_case():
    """8. Vs bot: Chkobba/7aya rigs, checks and the longest input block."""
    c = page()
    H.go(c, BASE, "/lobby", 1.0); H.go(c, BASE, "/", 1.5)
    c.js("document.getElementById('solo-form').submit()"); time.sleep(4)
    room = c.js("window.Game.roomId"); seat = c.js("window.Game.mySeat||0")
    plan = ["chkobba", "haya", None, "play", None, None]
    turns, last = 0, time.time()
    while turns < 24 and time.time() - last < 25:
        if P.my_turn(c):
            scene = plan[turns % len(plan)]
            if scene: P.rig(c, room, seat, scene)
            r = c.js(P.STEP)
            if r and r.startswith("tap"):
                time.sleep(0.35); c.js(P.PICK); turns += 1; last = time.time()
        else:
            r = c.js(P.STEP)
            if r in ("next", "cut"): last = time.time()
            if r == "over": break
        time.sleep(0.2)
    s = settle(c, 1.0)
    rb = json.loads(c.js("JSON.stringify(window.__rb)"))
    out = {"turns": turns, "dom_vs_state": s["check"] if s else None, "mismatch_log": s["mm"] if s else None,
           "in_flight_left": s["fly"] if s else None, "clipped": rb["clip"][-5:], "covered": rb["cover"][-5:],
           "input_block_max_ms": rb["blockMax"], "blocks_over_1500": [x for x in rb["block"] if x > 1500],
           "why": rb.get("why", [])[-3:], "console": [l for l in c.log if "favicon" not in l][-6:],
           "flying": c.js("JSON.stringify([...document.querySelectorAll('.card-in-flight,.opp-reveal-card')].map(e=>[e.className,(e.textContent||'').trim().slice(0,4),e.parentElement&&(e.parentElement.id||e.parentElement.className),e.getAnimations().map(a=>a.playState+':'+Math.round(a.currentTime||0))]))")}
    RESULTS["8_solo_vs_bot"] = out
    print("8_solo_vs_bot", json.dumps(out, ensure_ascii=False), flush=True)


def main():
    srv = H.Server(PORT, extra_env={"CHKOBBA_TEST_HOOKS": "1"}).start()
    try:
        a, b = page(), page()
        H.set_name(a, BASE, "Khalil"); H.set_name(b, BASE, "Yasmine")
        room = H.start_online(a, b, BASE, 31)
        time.sleep(6)
        seat_of = {id(a): a.js("window._chkMySeat(window._gameEngine.getState())"),
                   id(b): b.js("window._chkMySeat(window._gameEngine.getState())")}

        # 1. Normal play with a Chkobba and the 7aya, both seats.
        for scene in ("chkobba", None, "haya", None, "chkobba", None, "haya", None):
            c = advance(a, b)
            if not c: break
            if scene: P.rig(c, room, seat_of[id(c)], scene)
            tap(c); time.sleep(0.4)
        settle(a, 3)
        report("1_normal_chkobba_7aya", a, b)

        # 2. Double-click and rapid taps on two cards.
        c = advance(a, b)
        before = st(c)
        errs0 = len(c.log)
        c.js("""(()=>{const h=[...document.querySelectorAll('#hand-cards .hand-card.selectable')];
          if(!h.length)return;const x=h[0];
          x.dispatchEvent(new MouseEvent('click',{bubbles:true}));x.dispatchEvent(new MouseEvent('click',{bubbles:true}));
          x.dispatchEvent(new MouseEvent('dblclick',{bubbles:true}));
          if(h[1]){h[1].dispatchEvent(new MouseEvent('click',{bubbles:true}));}
          setTimeout(()=>{const o=document.querySelector('.capture-option');if(o)o.click();
            for(let i=0;i<4;i++){const t=document.querySelector('#table-cards .table-card.valid-capture:not(.selected)');if(t)t.click()}},150);
          setTimeout(()=>{const y=document.querySelector('#hand-cards .hand-card');if(y)y.dispatchEvent(new MouseEvent('click',{bubbles:true}))},260);
        })()""")
        time.sleep(4)
        after = st(c)
        played = (before["hand"] - after["hand"]) if before and after else None
        report("2_double_click", a, b, {"cards_left_hand": played,
                                         "server_errors": [l for l in c.log[errs0:] if "server error" in l]})

        # 3. Tab hidden (and frozen) while the opponent's move animates, then back.
        c = advance(a, b); watcher = b if c is a else a
        tap(c); time.sleep(0.15)
        watcher.js("Object.defineProperty(document,'visibilityState',{configurable:true,get:()=>'hidden'});"
                   "Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});"
                   "document.dispatchEvent(new Event('visibilitychange'));1")
        watcher.call("Page.setWebLifecycleState", state="frozen")
        time.sleep(4)
        # The other side plays on while this tab is away.
        c2 = who_moves(a, b)
        if c2 is c: pass
        watcher.call("Page.setWebLifecycleState", state="active")
        watcher.js("delete document.visibilityState;delete document.hidden;"
                   "document.dispatchEvent(new Event('visibilitychange'));1")
        t0 = time.time()
        for _ in range(60):
            s = st(watcher)
            if s and not s["fly"] and not s["check"]: break
            time.sleep(0.1)
        report("3_hidden_mid_animation", a, b, {"settled_after_s": round(time.time() - t0, 2)})
        if os.environ.get("STOP_AFTER") == "3": return
        if os.environ.get("ONLY") == "solo": solo_case(); return

        # 4. Rotation mid-animation (the watcher turns the phone while a capture flies).
        c = advance(a, b); watcher = b if c is a else a
        P.rig(c, room, seat_of[id(c)], "chkobba")
        tap(c); time.sleep(0.35)
        watcher.call("Emulation.setDeviceMetricsOverride", width=HH, height=W, deviceScaleFactor=1, mobile=W < 600)
        time.sleep(0.25)
        c.call("Emulation.setDeviceMetricsOverride", width=HH, height=W, deviceScaleFactor=1, mobile=W < 600)
        time.sleep(3)
        pos = watcher.js("""(()=>{const bad=[];const box=(s)=>{const e=document.querySelector(s);return e&&e.getBoundingClientRect()};
          const inside=(r,b)=>r.left>=b.left-2&&r.right<=b.right+2&&r.top>=b.top-2&&r.bottom<=b.bottom+2;
          const hb=box('#hand-cards'), tb=box('#table-cards');
          document.querySelectorAll('#hand-cards .hand-card').forEach(e=>{const r=e.getBoundingClientRect();
            if(r.right<0||r.left>innerWidth||r.bottom<0||r.top>innerHeight)bad.push('hand off screen '+e.dataset.cardStr)});
          document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)').forEach(e=>{const r=e.getBoundingClientRect();
            if(!inside(r,tb))bad.push('table card outside table '+e.dataset.cardStr)});
          return bad})()""")
        report("4_rotate_mid_animation", a, b, {"misplaced": pos})
        for x in (a, b):
            x.call("Emulation.setDeviceMetricsOverride", width=W, height=HH, deviceScaleFactor=1, mobile=W < 600)
        time.sleep(1.5)

        # 5. Events while animating: both play as fast as they can for several turns.
        n = 0; t0 = time.time()
        while n < 8 and time.time() - t0 < 60:
            c = who_moves(a, b)
            if c and tap(c): n += 1
            time.sleep(0.05)
        report("5_fast_play_events_queue", a, b, {"moves": n})

        # 6. Refresh mid-game resumes the same game.
        a.call("Page.reload"); time.sleep(4)
        s = st(a)
        report("6_refresh", a, b, {"same_room": a.js("window.Game&&window.Game.roomId") == room,
                                   "table_kept": bool(s) and s["table"] == st(b)["table"]})

        # 7. Reduced motion: reload both with prefers-reduced-motion.
        for x in (a, b):
            x.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
            x.call("Page.reload")
        time.sleep(5)
        n = 0
        for scene in ("chkobba", None, "haya", None, None, None):
            c = advance(a, b)
            if not c: break
            if scene: P.rig(c, room, seat_of[id(c)], scene)
            if tap(c): n += 1
            time.sleep(0.5)
        kf = [json.loads(x.js("JSON.stringify(window.__rb.kf)")) for x in (a, b)]
        moving = sum(k[0] for side in kf for k in side); total = sum(len(side) for side in kf)
        report("7_reduced_motion", a, b, {"moves": n, "card_animations": total, "with_motion": moving,
                                          "reduced_flag": a.js("window.ChkAnim.REDUCED_MOTION")})
        solo_case()
    finally:
        json.dump(RESULTS, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", f"robust_{W}x{HH}.json"), "w", encoding="utf-8"),
                  indent=1, ensure_ascii=False)
        H.cleanup(); srv.stop()


if __name__ == "__main__":
    main()
