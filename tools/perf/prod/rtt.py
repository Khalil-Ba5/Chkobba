"""Round trip to production over the game websocket, from a real page:
Socket.IO emit with ack (t_quick with no room: the handler returns at once)."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import prodlib  # noqa: F401  (patches harness.browser)
import harness as H
BASE = "https://chkobba-hyk3.onrender.com"
c = H.browser(w=1280, h=800)
try:
    H.go(c, BASE, "/lobby", 2.0)
    r = c.js("""new Promise(function(done){
      var s = io({transports:['websocket']}), out = [];
      s.on('connect_error', function(e){ done({err: String(e)}); });
      s.on('connect', function(){
        var i = 0;
        (function one(){
          var t = performance.now();
          s.timeout(5000).emit('t_quick', {}, function(err){
            out.push(err ? -1 : performance.now() - t);
            if(++i < 60) setTimeout(one, 200); else { s.close(); done({rtt: out, transport: s.io.engine ? 'websocket' : '?'}); }
          });
        })();
      });
    })""", timeout=120)
    if "err" in r: print(r); raise SystemExit
    x = r["rtt"][10:]                     # drop warm-up
    bad = sum(1 for v in x if v < 0); x = sorted(v for v in x if v >= 0)
    print(json.dumps({"n": len(x), "timeouts": bad, "min": round(x[0], 1), "p50": round(H.pct(x, 50), 1),
                      "p95": round(H.pct(x, 95), 1), "max": round(x[-1], 1)}))
finally:
    H.cleanup()
