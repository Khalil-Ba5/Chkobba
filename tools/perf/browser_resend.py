"""Real-browser check (Playwright, installed Chrome) of the move answers:

1. refused: the page's turn key is made stale, a tap is sent; the server
   refuses it: the card flies back to the hand (card-returning) and the
   "move refused" message shows.
2. answer lost: the tap reaches the server, its answer is dropped and the
   connection closes. After the reconnect the card is not resent (it is no
   longer in the hand): played once.
3. send lost: the tap never reaches the server, the connection closes.
   After the reconnect the page sends it again (same action id): played once.
4. duplicate: the move from 2 is sent again by hand, with its action id:
   the server answers {ok, repeat} and nothing changes.

"Played once": the player's hand lost exactly one card, and the opponent's
page received exactly one card_played/cards_captured for it.

usage: python browser_resend.py      (needs: pip install -r requirements-dev.txt)
"""
import json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness as H  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

PORT = H.free_port()
BASE = f"http://127.0.0.1:{PORT}"

SPY = """
window.__seen = [];
(function hook(){
  if(!(window.Game && Game.socket)) return setTimeout(hook, 100);
  ['card_played','cards_captured'].forEach(function(ev){
    Game.socket.on(ev, function(d){ __seen.push([ev, d && (d.card || d.played_card), d && d.seat]); });
  });
})();
"""
STATE = """() => { var s = window._gameEngine && _gameEngine.getState && _gameEngine.getState() || {};
  return {mine: !!s.human_is_current, hand: s.human_hand || [], conn: window.ChkConn && ChkConn.state,
          pending: !!(Game._pending), note: (document.getElementById('chk-socket-note')||{}).textContent || ''}; }"""
TAP = """() => { if(!Game.__wrapped){ var rp = Game.playCard; Game.__wrapped = true;
    Game.playCard = function(c, cap, s){ window.__lastCard = s; return rp.apply(this, arguments); }; }
  window.__lastCard = null;
  var c = document.querySelector('#hand-cards .hand-card'); if(!c) return null; c.click();
  var t = document.querySelector('#table-cards .table-card.valid-capture'); if(t) t.click();
  return window.__lastCard; }"""
# Next play_card: send it but drop the answer (mode 'answer'), or do not send
# it (mode 'send'); then close the connection. The payload is kept.
TRAP = """(mode) => { var real = Game.socket.timeout; window.__trapped = null;
  Game.socket.timeout = function(ms){ var t = real.call(Game.socket, ms);
    return {emit: function(ev, payload, cb){
      if(ev !== 'play_card') return t.emit(ev, payload, cb);
      Game.socket.timeout = real; window.__trapped = JSON.parse(JSON.stringify(payload));
      if(mode === 'answer') t.emit(ev, payload, function(){});
      setTimeout(function(){ Game.socket.io.engine.close(); }, mode === 'answer' ? 400 : 0);
    }}; }; }"""


def wait(cond, secs=15, step=0.2):
    end = time.time() + secs
    while time.time() < end:
        v = cond()
        if v: return v
        time.sleep(step)
    return None


def main():
    srv = H.Server(PORT, extra_env={"CHKOBBA_TEST_HOOKS": "1"}).start()
    out, ok = {}, True
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch(channel="chrome", headless=True)
            pages = []
            for _ in range(2):
                ctx = br.new_context(viewport={"width": 390, "height": 844}, locale="fr-FR")
                p = ctx.new_page()
                p.on("pageerror", lambda e, n=len(pages): out.setdefault(f"js_error_{n}", []).append(str(e)[:200]))
                p.add_init_script(SPY)
                p.goto(BASE + "/lobby")
                pages.append(p)
            a, b = pages

            def post(p, url, body=None):
                return p.evaluate("""([u, b]) => fetch(u, {method:'POST', headers:{'Content-Type':'application/json'},
                    body: JSON.stringify(Object.assign({_csrf_token: document.querySelector('meta[name=csrf-token]').content}, b))})
                    .then(r => r.json())""", [url, body or {}])
            room = post(a, "/api/rooms/invite", {"target_score": 31})["room_id"]
            a.goto(f"{BASE}/play/{room}")
            post(b, f"/api/rooms/{room}/join")
            b.goto(f"{BASE}/play/{room}")

            def ready():
                for p in pages:
                    p.evaluate("() => { var k = document.getElementById('cut-keep-btn'); if (k && k.offsetParent) k.click(); }")
                sts = [p.evaluate(STATE) for p in pages]
                return any(s["mine"] and len(s["hand"]) for s in sts)
            assert wait(ready, 40), "the game did not start"

            def me():
                for p, o in ((a, b), (b, a)):
                    s = p.evaluate(STATE)
                    if s["mine"] and s["hand"] and not s["pending"]: return p, o
                return None

            def played_once(p, o, card, before, label):
                after = wait(lambda: (lambda s: s if len(s["hand"]) == len(before) - 1 and not s["pending"] else None)(p.evaluate(STATE)), 15)
                time.sleep(1.0)
                seen = [x for x in o.evaluate("() => __seen") if x[1] == card]
                res = {"card": card, "hand_before": len(before), "hand_after": len(p.evaluate(STATE)["hand"]),
                       "opponent_saw": len(seen), "conn": p.evaluate(STATE)["conn"]}
                res["ok"] = bool(after) and res["hand_after"] == len(before) - 1 and len(seen) == 1 and card not in p.evaluate(STATE)["hand"]
                out[label] = res
                return res["ok"]

            # 1. Refused move: flies back, with its message.
            p, o = wait(me, 20)
            hand = p.evaluate(STATE)["hand"]
            p.evaluate("""() => { window.__returning = 0; new MutationObserver(function(ms){ ms.forEach(function(m){
                if (m.target.classList && m.target.classList.contains('card-returning')) __returning++; }); })
                .observe(document.getElementById('hand-cards'), {attributes: true, subtree: true, attributeFilter: ['class']});
                Game.turnKey = 'stale'; }""")
            card = wait(lambda: p.evaluate(TAP), 15, 0.7)        # the deal may still be on screen
            wait(lambda: p.evaluate("() => __returning > 0"), 5, 0.05)
            time.sleep(0.5)
            s = p.evaluate(STATE)
            out["1_refused"] = {"card": card, "flew_back": p.evaluate("() => __returning"), "note": s["note"],
                                "hand_same": len(s["hand"]) == len(hand) and card in s["hand"]}
            out["1_refused"]["ok"] = out["1_refused"]["flew_back"] > 0 and "refus" in s["note"].lower() and out["1_refused"]["hand_same"]
            ok &= out["1_refused"]["ok"]
            time.sleep(1.5)

            # 2. Answer lost (the move did arrive), the connection drops: played once.
            p, o = wait(me, 20)
            before = p.evaluate(STATE)["hand"]
            p.evaluate(TRAP, "answer")
            card = p.evaluate(TAP)
            ok &= played_once(p, o, card, before, "2_answer_lost")
            trapped = p.evaluate("() => __trapped")

            # 4. The same move sent again by hand (same action id): {ok, repeat}, nothing changes.
            time.sleep(0.5)
            hand_now = len(p.evaluate(STATE)["hand"])
            ans = p.evaluate("""(pl) => new Promise(function(res){
                Game.socket.timeout(5000).emit('play_card', pl, function(err, r){ res(err ? {err: String(err)} : r); }); })""", trapped)
            time.sleep(1.0)
            seen = [x for x in o.evaluate("() => __seen") if x[1] == card]
            out["4_duplicate"] = {"answer": ans, "hand_same": len(p.evaluate(STATE)["hand"]) == hand_now,
                                  "opponent_saw": len(seen)}
            out["4_duplicate"]["ok"] = bool(ans and ans.get("ok") and ans.get("repeat")) and out["4_duplicate"]["hand_same"] and len(seen) == 1
            ok &= out["4_duplicate"]["ok"]

            # 3. Send lost, the connection drops: resent after the reconnect, played once.
            p, o = wait(me, 20)
            before = p.evaluate(STATE)["hand"]
            p.evaluate(TRAP, "send")
            card = p.evaluate(TAP)
            ok &= played_once(p, o, card, before, "3_send_lost")
            out["3_send_lost"]["trapped_action_id"] = (p.evaluate("() => __trapped") or {}).get("action_id")
            br.close()
    finally:
        srv.stop()
    out["ALL_OK"] = bool(ok)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
