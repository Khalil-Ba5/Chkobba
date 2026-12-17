"""Part 4 online scenarios with two Chrome clients, each behind its own proxy.

usage: python scen.py <port> <label> [names]
  names: s1,s2,s3,s4,s5,s6,s7,s8 (default all)
Every scenario ends with the same consistency check on both pages: the table
and hand counts agree with each other, the screen matches the state, nothing
is left in flight, no console errors, plus scenario-specific checks.
"""
import json, os, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness as H

PORT = int(sys.argv[1]); LABEL = sys.argv[2]
NAMES = (sys.argv[3] if len(sys.argv) > 3 else "s1,s2,s3,s4,s5,s6,s7,s8").split(",")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
RES = {}

PROBE = r"""(function(){
  if(window.__sc) return; var S = window.__sc = {ev:[]};
  function hook(){
    var G = window.Game; if(!G || !G.socket) return setTimeout(hook, 30);
    var s = G.socket;
    s.on('connect', function(){ S.ev.push([Date.now(),'connect']); });
    s.on('disconnect', function(r){ S.ev.push([Date.now(),'disconnect:'+r]); });
    s.on('state_snapshot', function(d){ S.ev.push([Date.now(),'snapshot',d&&d.seq]); });
    s.on('error', function(d){ S.ev.push([Date.now(),'error:'+(d&&d.code)]); });
    ['player_disconnected','player_reconnected','player_replaced_with_bot','you_were_replaced','session_moved','match_over']
      .forEach(function(n){ s.on(n, function(){ S.ev.push([Date.now(), n]); }); });
  }
  hook();
})();"""

STATE = """(()=>{const e=window._gameEngine,s=e&&e.getState&&e.getState();
const vis=id=>{const x=document.getElementById(id);return !!x&&x.getClientRects().length>0&&getComputedStyle(x).display!=='none'&&!x.classList.contains('hidden')};
if(!s)return {nostate:true,mo:vis('match-over-modal'),gone:!!document.getElementById('session-gone'),
  connected:!!(window.Game&&window.Game.socket&&window.Game.socket.connected),url:location.pathname,check:[],fly:0,mm:[]};
return {mine:!!s.human_is_current,hand:(s.human_hand||[]).length,opp:s.bot_hand_count,
 table:(s.table_slots||[]).filter(x=>x&&x.card).map(x=>x.card).sort().join(','),
 scores:JSON.stringify(s.match_scores||null),moves:-((s.human_hand||[]).length+(s.bot_hand_count||0)),
 fly:document.querySelectorAll('.card-in-flight,.opp-reveal-card').length,
 check:((window.ChkAnim.checkDom&&window.ChkAnim.checkDom())||[]),mm:(window.ChkAnim.mismatches||[]).slice(-3),
 ro:!!s.round_over,mo:!!s.match_over,connected:!!(window.Game.socket&&window.Game.socket.connected),
 banner:!!document.querySelector('#conn-banner.show'),gone:!!document.getElementById('session-gone'),
 moved:!!document.querySelector('#session-moved.show'),replaced:vis('replaced-overlay'),
 oppName:(window.currentOppName&&window.currentOppName())||''}})()"""

STEP = r"""(()=>{const vis=e=>!!e&&e.getClientRects().length>0&&getComputedStyle(e).display!=='none';
const mo=document.getElementById('match-over-modal'); if(vis(mo)) return 'over';
const k=document.getElementById('cut-keep-btn'); if(vis(k)){k.click();return 'cut';}
const nx=document.getElementById('rop-next-btn'); if(vis(nx)){nx.click();return 'next';}
const h=[...document.querySelectorAll('#hand-cards .hand-card.selectable')]; if(!h.length) return 'wait';
const t=[...document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)')].map(e=>(e.dataset.cardStr||'').slice(0,-1));
const x=h.find(e=>t.includes((e.dataset.cardStr||'').slice(0,-1)))||h[0]; x.click(); return 'tap';})()"""
PICK = "(()=>{const o=document.querySelector('.capture-option');if(o)o.click();for(let i=0;i<4;i++){const x=document.querySelector('#table-cards .table-card.valid-capture:not(.selected)');if(x)x.click()}})()"


class Table:
    def __init__(self, port, lat=0, loss=0.0, w=390, h=844):
        self.pa = H.Proxy(H.free_port(), port, lat_ms=lat, jitter_ms=lat // 10, loss=loss)
        self.pb = H.Proxy(H.free_port(), port, lat_ms=lat, jitter_ms=lat // 10, loss=loss)
        self.ba, self.bb = f"http://127.0.0.1:{self.pa.listen}", f"http://127.0.0.1:{self.pb.listen}"
        self.a = H.browser("chrome", w=w, h=h, mobile=w < 600)
        self.b = H.browser("chrome", w=w, h=h, mobile=w < 600)
        for c in (self.a, self.b):
            c.call("Page.addScriptToEvaluateOnNewDocument", source=PROBE)

    def start(self, target=11):
        a, b = self.a, self.b
        H.set_name(a, self.ba, "Khalil"); H.set_name(b, self.bb, "Yasmine")
        H.go(a, self.ba, "/lobby", 1.0)
        self.room = json.loads(H.post(a, "/api/rooms/invite", "{target_score:%d}" % target))["room_id"]
        H.go(a, self.ba, "/play/" + self.room, 1.5)
        H.go(b, self.bb, "/lobby", 1.0)
        H.post(b, "/api/rooms/%s/join" % self.room)
        H.go(b, self.bb, "/play/" + self.room, 1.0)
        time.sleep(6)
        return self

    def st(self, c):
        try: return c.js(STATE, timeout=20)
        except Exception as e: return {"err": str(e)[:100]}

    def step(self):
        """One action by whoever can act. Returns 'tap', 'over' or None."""
        for c in (self.a, self.b):
            r = c.js(STEP)
            if r == "tap":
                time.sleep(0.3); c.js(PICK); return "tap"
            if r == "over": return "over"
        return None

    def play(self, moves=None, until_over=False, limit=900, pause=0.35):
        n, t0 = 0, time.time()
        while time.time() - t0 < limit:
            r = self.step()
            if r == "tap": n += 1
            if r == "over" and until_over: break
            if moves and n >= moves: break
            time.sleep(pause if r == "tap" else 0.2)
        return n

    def settle(self, secs=2.5):
        time.sleep(secs)
        for _ in range(40):
            if all((self.st(c) or {}).get("fly", 1) == 0 for c in (self.a, self.b)): break
            time.sleep(0.25)
        time.sleep(0.8)

    def check(self, both=True):
        self.settle()
        sa, sb = self.st(self.a), self.st(self.b)
        out = {"A": sa, "B": sb if both else None}
        probs = []
        for tag, s in (("A", sa), ("B", sb if both else None)):
            if not s: continue
            if s.get("err"): probs.append(tag + " page not answering"); continue
            if s["check"]: probs.append(tag + " screen != state: " + "; ".join(s["check"]))
            if s["fly"]: probs.append(tag + " cards left in flight")
            if s["mm"]: probs.append(tag + " logged mismatches")
            if not s["connected"] and not s["gone"]: probs.append(tag + " not connected")
        if both and sa and sb and not any(x.get("err") or x.get("nostate") for x in (sa, sb)):
            if sa["table"] != sb["table"]: probs.append("tables differ")
            if sa["hand"] != sb["opp"] or sb["hand"] != sa["opp"]: probs.append("hand counts differ")
            # match_scores is seen from each page: mine first.
            if json.loads(sa["scores"] or "null") != list(reversed(json.loads(sb["scores"] or "[]"))) and (sa["scores"] or sb["scores"]):
                probs.append("scores differ")
        errs = [l for c in (self.a, self.b) for l in c.log if "favicon" not in l and "missed update" not in l]
        out["console"] = errs[-6:]
        out["problems"] = probs
        for c in (self.a, self.b): c.log.clear()
        return out

    def events(self, c):
        return json.loads(c.js("JSON.stringify(window.__sc.ev)"))

    def close(self):
        H.cleanup(); H.PROCS.clear()


def record(name, d):
    RES[name] = d
    print(name, json.dumps(d, ensure_ascii=False, default=str)[:1500], flush=True)
    json.dump(RES, open(os.path.join(OUT, f"scen_{LABEL}.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False, default=str)


def reconnect_after(T, c, t_restore, wait=15):
    """ms from the link coming back to a fresh snapshot after a new connect."""
    end = time.time() + wait
    while time.time() < end:
        ev = T.events(c)
        con = [e for e in ev if e[1] == "connect" and e[0] >= t_restore - 50]
        if con:
            snap = [e for e in ev if e[1] == "snapshot" and e[0] >= con[0][0]]
            if snap: return snap[0][0] - t_restore, "reconnected"
        # The socket may have survived the outage (no disconnect at all).
        if not any(e[1].startswith("disconnect") for e in ev if e[0] >= t_restore - 60000) and \
                (T.st(c) or {}).get("connected") and time.time() * 1000 - t_restore > 3000:
            return 0, "socket survived"
        time.sleep(0.1)
    return None, "timeout"


# ── Scenarios ───────────────────────────────────────────────────────────────
def s1(port):
    T = Table(port).start()
    try:
        n = T.play(until_over=True, limit=1200, pause=0.25)
        d = T.check(); d["moves"] = n; d["match_over_both"] = bool((d["A"] or {}).get("mo") and (d["B"] or {}).get("mo"))
        record("s1_full_match", d)
    finally: T.close()


def s2(port):
    T = Table(port, lat=563)     # Fast 3G RTT; bandwidth below
    for c in (T.a, T.b):
        c.call("Network.enable")
        c.call("Network.emulateNetworkConditions", offline=False, latency=0,
               downloadThroughput=1.6e6 / 8 * 0.9, uploadThroughput=750e3 / 8 * 0.9)
    T.start()
    try:
        n = T.play(until_over=True, limit=1800, pause=0.3)
        d = T.check(); d["moves"] = n; d["match_over_both"] = bool((d["A"] or {}).get("mo") and (d["B"] or {}).get("mo"))
        record("s2_fast3g_full_match", d)
    finally: T.close()


def s3(port):
    for secs in (5, 20, 40):
        T = Table(port).start()
        try:
            T.play(moves=3)
            t_down = time.time() * 1000
            T.pa.down(secs)
            seen_banner_a = seen_banner_b_opp = None
            end = time.time() + secs
            while time.time() < end:
                sa = T.st(T.a)
                if sa and sa.get("banner") and seen_banner_a is None: seen_banner_a = time.time() * 1000 - t_down
                if seen_banner_b_opp is None and any(e[1] == "player_disconnected" for e in T.events(T.b)):
                    seen_banner_b_opp = time.time() * 1000 - t_down
                time.sleep(0.2)
            t_up = time.time() * 1000
            ms, how = reconnect_after(T, T.a, t_up)
            time.sleep(2)
            after = T.play(moves=4, limit=90)
            d = T.check(both=secs < 30)
            d.update({"outage_s": secs, "a_banner_after_ms": seen_banner_a, "b_told_after_ms": seen_banner_b_opp,
                      "reconnect_ms": ms, "how": how, "moves_after": after,
                      "a_events": [e[1] for e in T.events(T.a) if e[0] >= t_down][:12],
                      "b_events": [e[1] for e in T.events(T.b) if e[0] >= t_down][:12]})
            if secs >= 30:
                d["b_opponent_now"] = T.st(T.b).get("oppName")
                d["a_sees_replaced"] = T.st(T.a).get("replaced")
            record(f"s3_drop_{secs}s", d)
        finally: T.close()


def s4(port):
    T = Table(port).start()
    try:
        T.play(moves=5)
        t0 = time.time() * 1000
        T.a.call("Page.reload")
        time.sleep(0.3)
        ms = None
        for _ in range(100):
            try:
                ev = T.events(T.a)
                snap = [e for e in ev if e[1] == "snapshot"]
                if snap: ms = snap[0][0] - t0; break
            except Exception: pass
            time.sleep(0.1)
        time.sleep(1.5)
        after = T.play(moves=4, limit=90)
        d = T.check(); d.update({"reload_to_state_ms": ms, "moves_after": after,
                                 "same_room": T.a.js("window.Game.roomId") == T.room})
        record("s4_refresh", d)
    finally: T.close()


def s5(port):
    T = Table(port).start()
    try:
        T.play(moves=3)
        T.a.js("Object.defineProperty(document,'visibilityState',{configurable:true,get:()=>'hidden'});"
               "Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});"
               "document.dispatchEvent(new Event('visibilitychange'));1")
        T.a.call("Page.setWebLifecycleState", state="frozen")
        t_down = time.time() * 1000
        # The opponent plays on meanwhile (if it is their turn).
        end = time.time() + 30
        while time.time() < end:
            r = T.b.js(STEP)
            if r == "tap": time.sleep(0.3); T.b.js(PICK)
            time.sleep(0.5)
        T.a.call("Page.setWebLifecycleState", state="active")
        T.a.js("delete document.visibilityState;delete document.hidden;document.dispatchEvent(new Event('visibilitychange'));1")
        t_up = time.time() * 1000
        ms, how = reconnect_after(T, T.a, t_up)
        time.sleep(1.5)
        after = T.play(moves=4, limit=90)
        d = T.check(); d.update({"resume_ms": ms, "how": how, "moves_after": after,
                                 "b_events": [e[1] for e in T.events(T.b) if e[0] >= t_down][:10]})
        record("s5_background_30s", d)
    finally: T.close()


def s6(port):
    T = Table(port).start()
    try:
        T.play(moves=2)
        tid = T.a.call("Target.createTarget", url=f"{T.ba}/play/{T.room}")["targetId"]
        time.sleep(4)
        tabs = json.load(H.urllib.request.urlopen(f"http://127.0.0.1:{T.a.port}/json"))
        ws = next(t["webSocketDebuggerUrl"] for t in tabs if t["id"] == tid)
        new = H.CDP(ws); new.call("Runtime.enable")
        old_state = T.st(T.a)
        # The new tab plays; the old one is told the game moved.
        old_a = T.a; T.a = new
        moved = T.play(moves=3, limit=60)
        d1 = T.check()
        # "Play here" in the old tab takes the game back.
        old_a.js("document.querySelector('#session-moved button').click();1")
        time.sleep(2.5)
        T.a = old_a
        back = T.play(moves=2, limit=60)
        d2 = T.check()
        new_moved = new.js("!!document.querySelector('#session-moved.show')")
        record("s6_two_tabs", {"old_tab_told": old_state.get("moved"), "moves_in_new_tab": moved,
                                "problems_new_tab": d1["problems"], "moves_after_play_here": back,
                                "new_tab_told_after": new_moved, "problems": d2["problems"], "console": d1["console"] + d2["console"]})
    finally: T.close()


def s7(port):
    # (a) both act at the same instant (only one has the turn).
    T = Table(port).start()
    try:
        T.play(moves=2)
        res = []
        for _ in range(4):
            go = time.time() + 0.6
            JS = """(()=>{const s=window._gameEngine.getState();if(!s||!(s.human_hand||[]).length)return 'none';
              const m=s.capture_map||{};const k=Object.keys(m)[0];let card=s.human_hand[0],caps=[];
              if(k!=null){card=s.human_hand[+k];caps=(m[k][0].table_indices||[]).map(ti=>{const x=(s.table_slots||[]).find(z=>z.table_index===ti);return window.cardStrToData(x.card)});}
              window.Game.socket.emit('play_card',{room_id:window.Game.roomId,card:window.cardStrToData(card),captures:caps,
                turn_key:window.Game.turnKey||undefined,action_id:window.Game.actionId()});return 'sent'})()"""
            def fire(c):
                time.sleep(max(0, go - time.time())); c.js(JS)
            ts = [threading.Thread(target=fire, args=(c,)) for c in (T.a, T.b)]
            [t.start() for t in ts]; [t.join() for t in ts]
            T.settle(2.0)
            res.append(T.st(T.a)["moves"])
        d = T.check(); d["moves_seq"] = res
        record("s7a_simultaneous", d)
    finally: T.close()


def s7b(port_short, srv_log=None):
    # (b) the turn runs out while a move is in flight (server with a 4 s clock).
    # The move is sent straight over the socket (the page locks its own input
    # at 0), timed against the deadline the server gave, +- an offset.
    DL = """(function(){var G=window.Game;if(!G||!G.socket||G.__dl)return;G.__dl=1;
      G.socket.on('state_snapshot',function(d){if(d&&d.turn&&d.turn.mine)window.__deadline=Date.now()+d.turn.remaining*1000;});
      G.on&&0;})()"""
    SEND = """(()=>{const s=window._gameEngine.getState();const m=s.capture_map||{};const k=Object.keys(m)[0];if(k==null)return 'none';
      const opt=m[k][0];const card=s.human_hand[+k];
      const caps=(opt.table_indices||[]).map(ti=>{const x=(s.table_slots||[]).find(z=>z.table_index===ti);return window.cardStrToData(x.card)});
      window.Game.socket.emit('play_card',{room_id:window.Game.roomId,card:window.cardStrToData(card),captures:caps,
        turn_key:window.Game.turnKey||undefined,action_id:window.Game.actionId()});return card})()"""
    T = Table(port_short, lat=120).start()
    try:
        for c in (T.a, T.b): c.js(DL)
        T.play(moves=2)
        log = open(srv_log, encoding="utf-8", errors="replace") if srv_log else None
        if log: log.seek(0, 2)
        out = []
        for off in (-0.3, -0.1, -0.03, 0.0, 0.03, 0.1, 0.3):
            c = None
            for _ in range(80):
                for x in (T.a, T.b):
                    if x.js("!!(window._gameEngine.getState()||{}).human_is_current && !!window.__deadline && window.__deadline>Date.now()"): c = x
                if c: break
                time.sleep(0.1)
            if not c: out.append({"offset_s": off, "skipped": "no turn"}); continue
            dl = c.js("window.__deadline") / 1000.0
            # One-way latency is 60 ms: aim for arrival at deadline + off.
            time.sleep(max(0, dl + off - 0.06 - time.time()))
            card = c.js(SEND)
            c.js("window.__deadline=0;1")
            time.sleep(2.0)
            lines = [l.strip() for l in log.readlines()] if log else []
            applied = sum("executing selected move" in l for l in lines)
            timeout = sum("time up" in l for l in lines)
            stale = sum("stale play ignored" in l or "play rejected" in l for l in lines)
            out.append({"offset_s": off, "card": card, "moves_applied": applied, "timer_fired": timeout,
                        "late_move_rejected": stale})
        # The 4 s clock keeps playing turns: look for a moment where both
        # pages are still and agree (a desync would never agree).
        agreed = False
        for _ in range(60):
            sa, sb = T.st(T.a), T.st(T.b)
            if sa and sb and not sa["fly"] and not sb["fly"] and sa["table"] == sb["table"]                     and sa["hand"] == sb["opp"] and sb["hand"] == sa["opp"] and not sa["check"] and not sb["check"]:
                agreed = True; break
            time.sleep(0.15)
        d = {"pages_agree_when_still": agreed, "mismatch_logs": [T.st(T.a)["mm"], T.st(T.b)["mm"]],
             "console": [l for c in (T.a, T.b) for l in c.log][-6:], "races": out}
        d["problems"] = [] if agreed else ["pages never agreed"]
        d["ok"] = agreed and all(r.get("skipped") or r["moves_applied"] == 1 for r in out)
        record("s7b_timer_vs_move", d)
    finally: T.close()


def s8(port, srv):
    T = Table(port).start()
    try:
        T.play(moves=4)
        t0 = time.time() * 1000
        srv.stop(); time.sleep(3)
        banner = T.st(T.a).get("banner")
        srv.start()
        res = None
        for _ in range(150):
            sa, sb = T.st(T.a), T.st(T.b)
            if sa.get("gone") and sb.get("gone"):
                res = time.time() * 1000 - t0; break
            time.sleep(0.1)
        record("s8_server_restart", {"banner_while_down": banner, "message_after_ms": res,
                                      "A": T.st(T.a), "B": T.st(T.b),
                                      "a_events": [e[1] for e in T.events(T.a) if e[0] >= t0][:10],
                                      "console": [l for c in (T.a, T.b) for l in c.log][-6:]})
    finally: T.close()


def main():
    srv = H.Server(PORT, extra_env={"CHKOBBA_TEST_HOOKS": "1"}).start()
    short = None
    try:
        for n in NAMES:
            try:
                if n == "s7":
                    s7(PORT)
                    short = H.Server(PORT + 1, extra_env={"TURN_SECONDS": "4"}).start()
                    s7b(PORT + 1, short.log)
                elif n == "s8": s8(PORT, srv)
                else: globals()[n](PORT)
            except Exception as e:
                import traceback; traceback.print_exc()
                record(n, {"error": str(e)})
                H.cleanup(); H.PROCS.clear()
    finally:
        H.cleanup(); srv.stop()
        if short: short.stop()


if __name__ == "__main__":
    main()
