"""Move latency between two clients (same machine, so Date.now() is one clock).

usage: python online.py <port> <label> [moves] [scenarios]
  scenarios: local,rtt100,rtt300loss  (default all)  or  remote:<base-url>
For each move: A's play_card emit -> B receives the event (network + server)
             -> B shows the opponent's card (reveal in the DOM).
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness as H

PORT = int(sys.argv[1]); LABEL = sys.argv[2]
MOVES = int(sys.argv[3]) if len(sys.argv) > 3 else 30
SCEN = (sys.argv[4] if len(sys.argv) > 4 else "local,rtt100,rtt300loss").split(",")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")

PROBE = r"""(function(){
  if(window.__lat) return; var L = window.__lat = {sent:[], got:[], seen:[]};
  function hook(){
    var G = window.Game; if(!G || !G.socket){ return setTimeout(hook, 50); }
    var emit = G.socket.emit.bind(G.socket);
    G.socket.emit = function(name, d){ if(name==='play_card' && d && d.card) L.sent.push([Date.now(), d.card.rank+'-'+d.card.suit]); return emit.apply(null, arguments); };
    ['card_played','cards_captured'].forEach(function(n){
      G.socket.on(n, function(d){ L.got.push([Date.now(), d.seat, d.card || d.played_card]); });
    });
  }
  hook();
  (function obs(){ if(!document.documentElement) return setTimeout(obs, 10);
  new MutationObserver(function(ms){ ms.forEach(function(m){ m.addedNodes.forEach(function(n){
    if(n.nodeType===1 && n.classList && n.classList.contains('opp-reveal-card')) L.seen.push([Date.now(), (n.textContent||'').trim()]);
  });});}).observe(document.documentElement, {childList:true, subtree:true}); })();
})();"""

STEP = r"""(()=>{const vis=e=>!!e&&e.getClientRects().length>0&&getComputedStyle(e).display!=='none';
const mo=document.getElementById('match-over-modal'); if(vis(mo)) return 'over';
const k=document.getElementById('cut-keep-btn'); if(vis(k)){k.click();return 'cut';}
const nx=document.getElementById('rop-next-btn'); if(vis(nx)){nx.click();return 'next';}
const h=[...document.querySelectorAll('#hand-cards .hand-card.selectable')]; if(!h.length) return 'wait';
const t=[...document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)')].map(e=>(e.dataset.cardStr||'').slice(0,-1));
const x=h.find(e=>t.includes((e.dataset.cardStr||'').slice(0,-1)))||h[0]; x.click(); return 'tap';})()"""
PICK = "(()=>{const o=document.querySelector('.capture-option');if(o)o.click();for(let i=0;i<4;i++){const x=document.querySelector('#table-cards .table-card.valid-capture:not(.selected)');if(x)x.click()}})()"


def run(base, label):
    a = H.browser("chrome", w=1280, h=800); b = H.browser("chrome", w=1280, h=800)
    for c in (a, b): c.call("Page.addScriptToEvaluateOnNewDocument", source=PROBE)
    # On a real server, give test names (CHK_PLAYER_NAMES="TestPerf1A,TestPerf1B") so the
    # players can be found, marked as test and deleted in /admin afterwards.
    na, nb = (os.environ.get("CHK_PLAYER_NAMES") or "Khalil,Yasmine").split(",")
    H.set_name(a, base, na); H.set_name(b, base, nb)
    H.start_online(a, b, base); time.sleep(6)
    seat = {id(c): c.js("window._chkMySeat(window._gameEngine.getState())") for c in (a, b)}
    n, t0 = 0, time.time()
    while n < MOVES and time.time() - t0 < 600:
        acted = False
        for c in (a, b):
            r = c.js(STEP)
            if r == "tap":
                time.sleep(0.3); c.js(PICK); n += 1; acted = True
            elif r == "over":
                n = MOVES
        time.sleep(0.6 if acted else 0.25)
    time.sleep(3)
    L = {id(c): json.loads(c.js("JSON.stringify(window.__lat)")) for c in (a, b)}
    net, vis = [], []
    for src, dst in ((a, b), (b, a)):
        got = [g for g in L[id(dst)]["got"] if g[1] == seat[id(src)]]
        seen = list(L[id(dst)]["seen"])
        for (ts, _card), g in zip(L[id(src)]["sent"], got):
            net.append(g[0] - ts)
            s = next((x for x in seen if x[0] >= g[0] - 5), None)
            if s:
                vis.append(s[0] - ts); seen.remove(s)
    H.cleanup(); H.PROCS.clear()
    res = {"moves": len(net),
           "event_p50": round(H.pct(net, 50)), "event_p95": round(H.pct(net, 95)), "event_max": max(net),
           "visible_p50": round(H.pct(vis, 50)) if vis else None, "visible_p95": round(H.pct(vis, 95)) if vis else None,
           "visible_n": len(vis)}
    print(label, json.dumps(res), flush=True)
    return res


def run_retry(base, label):
    for attempt in (1, 2):
        try:
            return run(base, label)
        except Exception as e:
            import traceback; traceback.print_exc()
            H.cleanup(); H.PROCS.clear()
            if attempt == 2: return {"error": str(e)[:200]}


def main():
    out = {}
    remote = [s for s in SCEN if s.startswith("remote:")]
    srv = None if remote and len(SCEN) == 1 else H.Server(PORT).start()
    try:
        for s in SCEN:
            if s == "local":
                out[s] = run_retry(f"http://127.0.0.1:{PORT}", s)
            elif s.startswith("rtt"):
                lat = 100 if s == "rtt100" else 300
                loss = 0.02 if "loss" in s else 0.0
                pp = H.free_port(); H.Proxy(pp, PORT, lat_ms=lat, jitter_ms=lat // 10, loss=loss)
                out[s] = run_retry(f"http://127.0.0.1:{pp}", s)
            elif s.startswith("remote:"):
                out[s] = run_retry(s[len("remote:"):], s)
            json.dump(out, open(os.path.join(OUT, f"lat_{LABEL}.json"), "w", encoding="utf-8"), indent=1)
    finally:
        H.cleanup()
        if srv: srv.stop()


if __name__ == "__main__":
    main()
