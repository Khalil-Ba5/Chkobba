"""Production, 4 windows at 390x844 in one online 2v2 friends room.

usage: python t2prod.py <cpu_rate> <moves> <out.json>

Measures, all on this machine's one clock (Date.now / performance.timeOrigin):
- deal: host presses Start -> each window's opening deal starts -> its hand is
  ready (table not busy) -> the first player's cards become playable;
- sync: when each window starts the deal / Chkobba / 7aya animations, and the
  turn clock each window shows (its own end time) for the same turn key;
- the deal on screen against the page's state and across windows (counts,
  table cards, clipped / overlapping / covered / stray flying cards);
- frames and long tasks per animation (tools/perf/monitor.js).
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prodlib
import harness as H

CPU = int(sys.argv[1]); MOVES = int(sys.argv[2]); OUTF = sys.argv[3]
# T2_SKEWS="0,3000,-2000,700": each window's Date.now() is off by that many ms
# (a wrong device clock). T2_IDLE=<s>: with 0 moves, nobody plays for that
# long, so every turn's clock runs down to 0 and the server plays.
SKEWS = [int(x) for x in os.environ.get("T2_SKEWS", "0,0,0,0").split(",")]
IDLE = float(os.environ.get("T2_IDLE", "0"))
BASE = prodlib.BASE
MON = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "monitor.js"), encoding="utf-8").read()

PROBE = r"""(function(){
  if (window.__sync) return;
  var S = window.__sync = {recv: [], render: [], move: [], ready: null, playable: null, hand: null, t0: performance.timeOrigin,
                           zero: {}, skew: window.__skew || 0};
  // The moment the clock label shows 0, in real time, with the server deadline it counts to.
  (function watchZero(){
    var lab = document.getElementById('turn-timer-label'), box = document.getElementById('turn-timer');
    if (!lab || !box) return setTimeout(watchZero, 200);
    new MutationObserver(function(){
      var m = (lab.textContent || '').match(/(\d+)\D*$/), key = box.dataset.key;
      if (!m || +m[1] !== 0 || !key || S.zero[key] || box.classList.contains('idle')) return;
      S.zero[key] = [Date.now() - (window.__skew || 0), +box.dataset.deadline || null, +box.dataset.end || null];
    }).observe(lab, {childList: true, characterData: true, subtree: true});
  })();
  var _io;
  Object.defineProperty(window, 'io', {configurable: true, get: function(){ return _io; }, set: function(v){
    var w = function(){
      var s = v.apply(this, arguments);
      try { s.onAny(function(name, d){
        var vw = d && d.view, tu = vw && vw.turn;
        S.recv.push([Date.now(), name, d && d.seq, tu ? tu.key : null, tu ? tu.remaining : null]);
      }); } catch (e) {}
      return s;
    };
    for (var k in v) w[k] = v[k];
    _io = w;
  }});
  var _tt;
  Object.defineProperty(window, 'ChkTeamTable', {configurable: true, get: function(){ return _tt; }, set: function(v){
    var orig = v.create;
    v.create = function(opts){
      var or = opts.onRender, om = opts.onMoveStart;
      opts.onRender = function(V){
        var tu = V && V.turn;
        S.render.push([Date.now(), tu ? tu.key : null, tu ? tu.remaining : null, V && V.seq, tu ? !!tu.paused : null]);
        return or && or.apply(this, arguments);
      };
      opts.onMoveStart = function(ev){
        S.move.push([Date.now()]);
        if (window.__pm) window.__pm.mark('move');
        return om && om.apply(this, arguments);
      };
      var inst = orig.call(this, opts); window.__tt = inst; return inst;
    };
    _tt = v;
  }});
  var iv = setInterval(function(){
    if (!/^\/t\//.test(location.pathname) || !window.__tt) return;
    var hc = document.querySelector('#hand-cards .hand-card');
    if (hc && !S.hand) S.hand = Date.now();
    if (hc && !S.ready && !window.__tt.busy()) S.ready = Date.now();
    if (!S.playable && document.querySelector('#hand-cards .hand-card.selectable')) S.playable = Date.now();
    if (S.ready && (S.playable || Date.now() - performance.timeOrigin > 40000)) clearInterval(iv);
  }, 40);
})();"""

STEP = r"""(()=>{
const vis=e=>!!e&&e.getClientRects().length>0&&getComputedStyle(e).display!=='none'&&getComputedStyle(e).visibility!=='hidden';
if(vis(document.getElementById('team-match-over'))) return 'over';
const nx=document.getElementById('team-next-round'); if(vis(nx)&&!nx.disabled){nx.click();return 'next';}
const o=document.querySelector('.capture-option'); if(vis(o)){o.click();return 'pick';}
const h=[...document.querySelectorAll('#hand-cards .hand-card.selectable')];
if(!h.length) return 'wait';
const t=[...document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)')].map(e=>(e.dataset.cardStr||'').slice(0,-1));
const x=h.find(e=>t.includes((e.dataset.cardStr||'').slice(0,-1)))||h[0];
x.click(); return 'tap';})()"""
PICK = "(()=>{const o=document.querySelector('.capture-option');if(o)o.click();for(let i=0;i<4;i++){const x=document.querySelector('#table-cards .table-card.valid-capture:not(.selected)');if(x)x.click()}})()"

SNAP = r"""(()=>{
const V=window.__tt&&window.__tt.view(); if(!V) return null;
const vw=innerWidth, vh=innerHeight, R=e=>e.getBoundingClientRect();
const me=((V.room&&V.room.seats)||[]).find(s=>s&&s.is_me);
const hand=[...document.querySelectorAll('#hand-cards .hand-card')];
const tab=[...document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)')];
const backs={}; [1,2,3].forEach(n=>{backs[n]=document.querySelectorAll('#seat-cards-'+n+' .card-back').length;});
const clipped=[...hand,...tab].filter(e=>{const r=R(e);return r.left<-1||r.top<-1||r.right>vw+1||r.bottom>vh+1;}).map(e=>e.dataset.cardStr);
const over=(list,share)=>{let n=0;for(let i=0;i<list.length;i++)for(let j=i+1;j<list.length;j++){const a=R(list[i]),b=R(list[j]);
  const w=Math.min(a.right,b.right)-Math.max(a.left,b.left),h=Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top);
  if(w>0&&h>0&&w*h>share*a.width*a.height)n++;}return n;};
const covered=[...hand,...tab].filter(e=>{const r=R(e);const t=document.elementFromPoint(r.left+r.width/2,r.top+r.height*0.3);
  return !t||!(e.contains(t)||t.contains(e));}).map(e=>e.dataset.cardStr);
const stray=[...document.querySelectorAll('body > .card, body > .fly-card, body > [class*="fly"], .opp-reveal-card')].map(e=>String(e.className).slice(0,40)+(e.closest('#seat-1,#seat-2,#seat-3')?'@seat':''));
return {abs: me?me.abs:null, busy: window.__tt.busy(), hand: hand.map(e=>e.dataset.cardStr), table: tab.map(e=>e.dataset.cardStr).sort(),
  backs, v_counts: V.counts, v_hand: (V.hand||[]).length, v_table: (V.table_slots||[]).filter(Boolean).length,
  deck_dom: +document.getElementById('deck-count').textContent, v_deck: V.deck,
  clipped, table_overlaps: over(tab,0.1), hand_overlaps_half: over(hand,0.5), covered, stray};})()"""


def browser(skew=0):
    c = H.browser(w=390, h=844, mobile=True)
    if skew:
        c.call("Page.addScriptToEvaluateOnNewDocument", source=(
            "(function(){window.__skew=%d;var d=Date.now;Date.now=function(){return d()+%d;};})();" % (skew, skew)))
    c.call("Page.addScriptToEvaluateOnNewDocument", source=MON)
    c.call("Page.addScriptToEvaluateOnNewDocument", source=PROBE)
    return c


def main():
    names = ["Perf A", "Perf B", "Perf C", "Perf D"]
    W = [browser(SKEWS[i]) for i in range(len(names))]
    out = {"cpu": CPU, "snaps": [], "console": {}}
    room = None
    try:
        for c, n in zip(W, names):
            H.set_name(c, BASE, n)
        room = json.loads(H.post(W[0], "/api/t/create", "{target_score:11}"))["room_id"]
        H.go(W[0], BASE, "/t/" + room, 1.0)
        for c in W[1:]:
            print("join", H.post(c, f"/api/t/{room}/join"), flush=True)
            H.go(c, BASE, "/t/" + room, 1.0)
        for c in W:
            c.call("Emulation.setCPUThrottlingRate", rate=CPU)
        time.sleep(2)
        out["start_click"] = W[0].js("""(()=>{const t=Date.now();
            return fetch('/api/t/%s/start',{method:'POST',headers:{'Content-Type':'application/json'},
              body:JSON.stringify({_csrf_token:document.querySelector('meta[name=csrf-token]').content})})
              .then(r=>r.text()).then(x=>[t,Date.now(),x]);})()""" % room)
        print("start", out["start_click"], flush=True)
        # Opening deal: wait until every window is ready, then compare the deal.
        t_end = time.time() + 60
        while time.time() < t_end:
            try:
                if all(c.js("!!(window.__sync&&window.__sync.ready)") for c in W): break
            except Exception:
                pass
            time.sleep(0.3)
        out["snaps"].append({"when": "opening", "windows": [c.js(SNAP) for c in W]})
        last_deck = out["snaps"][0]["windows"][0]["v_deck"] if out["snaps"][0]["windows"][0] else None
        if IDLE: time.sleep(IDLE)
        moves, t0 = 0, time.time()
        while moves < MOVES and time.time() - t0 < 420:
            acted = False
            for c in W:
                try:
                    r = c.js(STEP)
                except Exception:
                    continue
                if r == "tap":
                    moves += 1; acted = True; time.sleep(0.3); c.js(PICK)
                elif r == "over":
                    moves = MOVES
            # A new deal (deck went down): once every window has settled, compare again.
            try:
                vs = [c.js("(()=>{const V=window.__tt&&window.__tt.view();return V?[V.deck,window.__tt.busy(),(V.hand||[]).length]:null})()") for c in W]
                if all(vs) and len({v[0] for v in vs}) == 1 and vs[0][0] != last_deck and not any(v[1] for v in vs) \
                        and all(v[2] == 3 for v in vs):
                    last_deck = vs[0][0]
                    out["snaps"].append({"when": f"deal deck={last_deck} after {moves} moves", "windows": [c.js(SNAP) for c in W]})
            except Exception:
                pass
            time.sleep(0.5 if acted else 0.2)
        out["moves"] = moves
        time.sleep(4)
        out["sync"] = [json.loads(c.js("JSON.stringify(window.__sync)")) for c in W]
        out["pm"] = [json.loads(c.js("JSON.stringify(window.__pm)")) for c in W]
        out["origin"] = [c.js("performance.timeOrigin") for c in W]
        out["console"] = [c.log[:10] for c in W]
    finally:
        if room:
            for c in W:
                try:
                    c.call("Emulation.setCPUThrottlingRate", rate=1)
                    H.post(c, f"/api/t/{room}/leave")
                except Exception:
                    pass
        json.dump(out, open(OUTF, "w", encoding="utf-8"), ensure_ascii=False)
        H.cleanup()


if __name__ == "__main__":
    main()
