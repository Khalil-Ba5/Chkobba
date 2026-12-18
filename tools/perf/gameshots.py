"""Game screen screenshots, with layout checks.

usage: python gameshots.py <port> <outdir> [sizes] [langs] [scenes] [prefix]
  sizes:  390x844,375x667,1920x1080      langs: fr,ar-TN
  scenes: my_turn    1v1 vs bots, my turn after a few moves
          opp_turn   1v1 online, seen by the player waiting for the other's move
          match      1v1 vs bots, "This match" open
          team       2v2 vs bots, my turn after a few moves
          leave      opp_turn, then "Leave" in the top bar (the confirmation)
          menu       opp_turn, then the account menu (the languages are there)
          team_online 2v2 online: me, a person as partner (long name), two bots;
                      seen by me while my partner plays (the clock on the partner)
  prefix: added to the file names (e.g. "before_")
Prints one JSON line per screenshot: {file, checks}.
"""
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness as H  # noqa: E402

PORT = int(sys.argv[1]); OUT = os.path.abspath(sys.argv[2]); os.makedirs(OUT, exist_ok=True)
SIZES = (sys.argv[3] if len(sys.argv) > 3 else "390x844,375x667").split(",")
LANGS = (sys.argv[4] if len(sys.argv) > 4 else "fr,ar-TN").split(",")
SCENES = (sys.argv[5] if len(sys.argv) > 5 else "my_turn,opp_turn,match,team").split(",")
PREFIX = sys.argv[6] if len(sys.argv) > 6 else ""
BASE = f"http://127.0.0.1:{PORT}"
ENV = {"CHKOBBA_TEST_HOOKS": "1", "CHKOBBA_RATE_LIMITS": "0", "TURN_SECONDS": "600"}

# One step of play: keep the cut, next round, pick a capture, or play a card.
STEP = r"""(()=>{
const vis=e=>!!e&&e.getClientRects().length>0&&getComputedStyle(e).display!=='none'&&getComputedStyle(e).visibility!=='hidden';
const k=document.getElementById('cut-keep-btn'); if(vis(k)){k.click();return 'cut';}
const o=document.querySelector('.capture-option'); if(vis(o)){o.click();return 'pick';}
const h=[...document.querySelectorAll('#hand-cards .hand-card.selectable, .t-hand .t-card.playable, .t2-hand .selectable')].filter(vis);
if(!h.length) return 'wait';
h[0].click(); return 'tap';
})()"""
PICK = "(()=>{const o=document.querySelector('.capture-option');if(o)o.click();for(let i=0;i<4;i++){const x=document.querySelector('.table-card.valid-capture:not(.selected)');if(x)x.click()}})()"

CHECKS = r"""(() => {
  const vis = e => !!e && e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).display !== 'none' && +getComputedStyle(e).opacity > 0.05;
  const box = e => { const b = e.getBoundingClientRect(); return [Math.round(b.left), Math.round(b.top), Math.round(b.width), Math.round(b.height)]; };
  const hit = (a, b) => { const x = a.getBoundingClientRect(), y = b.getBoundingClientRect();
                          return x.left < y.right - 1 && y.left < x.right - 1 && x.top < y.bottom - 1 && y.top < x.bottom - 1; };
  const out = { overflowX: document.documentElement.scrollWidth > innerWidth + 1, dir: document.documentElement.dir || 'ltr' };
  const lm = document.getElementById('last-move-top');
  if (lm && vis(lm)) { out.lastMoves = Array.from(lm.querySelectorAll('.lm-line')).filter(vis).map(e => e.textContent.trim()); out.lastMovesBox = box(lm); }
  // Overlaps that must not happen.
  const bad = [];
  const names = '.zone-name, .team-name, .t2-name, .opp-name';
  document.querySelectorAll('.turn-num').forEach(t => {
    if (!vis(t)) return;
    out.timer = t.textContent;
    document.querySelectorAll(names).forEach(n => { if (vis(n) && hit(t, n)) bad.push('timer/name:' + n.textContent.trim()); });
  });
  const hello = document.querySelector('.qc-hello');
  if (lm && hello && vis(lm) && vis(hello) && hit(lm, hello)) bad.push('hello/lastMoves');
  if (bad.length) out.overlaps = bad;
  const dot = document.querySelector('.conn-dot');
  if (dot) out.connDot = [dot.className, dot.getAttribute('aria-label')];
  const lw = document.querySelector('.hud .lang-wrap');
  out.globe = !!(lw && vis(lw));
  out.emptyPiles = Array.from(document.querySelectorAll('.capture-pile, .pile, .t2-pile')).filter(e => vis(e) && !e.querySelector('img, .pile-back, .card')).length;
  return JSON.stringify(out);
})()"""


# Long names, for the timer and name checks.
LONG = {"fr": ("Khalil Ben Slimane", "Abdelwaheb Ben Salah"),
        "ar-TN": ("خليل بن سليمان", "عبد الوهاب بن صالح"),
        "en": ("Khalil Ben Slimane", "Abdelwaheb Ben Salah")}


def player(w, h, lang, name):
    c = H.browser(w=w, h=h, mobile=w <= 820)
    H.set_name(c, BASE, name)
    H.post(c, "/api/profile/locale", json.dumps({"locale": lang}))
    H.post(c, "/__test/finish_game", json.dumps({"result": "W", "my": 11, "opp": 7, "opponents": ["Sahbi"]}))
    H.post(c, "/api/first_visit/dismiss")
    return c


def my_turn(c):
    return c.js("(()=>{const h=[...document.querySelectorAll('#hand-cards .hand-card.selectable, .t2-hand .selectable')];"
                "return h.some(e=>e.getClientRects().length>0)})()")


def play(c, moves, secs=60):
    """Play `moves` of my cards (answering cuts and captures), then wait for my turn again."""
    done, end = 0, time.time() + secs
    while time.time() < end:
        if done >= moves and my_turn(c):           # check first: STEP would play the card
            time.sleep(1.5)
            return True
        r = c.js(STEP)
        if r == "tap":
            time.sleep(0.4); c.js(PICK); done += 1; time.sleep(1.2)
        elif r in ("cut", "pick"):
            time.sleep(0.8)
        else:
            time.sleep(0.3)
    return False


def scene(name, lang, w, h):
    if name in ("my_turn", "match"):
        c = player(w, h, lang, "Khalil")
        H.go(c, BASE, "/", 1.0)
        c.js("document.getElementById('solo-form').submit()"); time.sleep(4)
        play(c, 2)
        if name == "match":
            c.js("document.getElementById('qc-match-btn').click()"); time.sleep(0.8)
        return [c]
    if name in ("leave", "menu"):
        cs = scene("opp_turn", lang, w, h)
        if name == "leave":
            cs[0].js("document.getElementById('hud-leave-btn').click()")
        else:
            cs[0].js("document.getElementById('hud-user-trigger').click()")
        time.sleep(0.6)
        return cs
    if name == "opp_turn":
        a = player(w, h, lang, LONG[lang][0]); b = player(w, h, lang, LONG[lang][1])
        room = H.start_online(a, b, BASE)
        time.sleep(6)
        end = time.time() + 60
        moved = 0
        while time.time() < end and moved < 3:          # a few moves, then stop on A's turn
            for x in (a, b):
                r = x.js(STEP)
                if r == "tap": time.sleep(0.4); x.js(PICK); moved += 1; time.sleep(1.5)
                elif r in ("cut", "pick"): time.sleep(0.8)
            time.sleep(0.3)
        for _ in range(60):
            if my_turn(a) and not my_turn(b): break
            r = b.js(STEP)
            if r == "tap": time.sleep(0.4); b.js(PICK); time.sleep(1.5)
            time.sleep(0.3)
        time.sleep(1.0)
        _ = room
        return [b, a]          # b: waiting for the opponent (Khalil)
    if name == "team_online":
        a = player(w, h, lang, LONG[lang][0]); b = player(w, h, lang, LONG[lang][1])
        H.go(a, BASE, "/lobby", 0.5)
        room = json.loads(H.post(a, "/api/t/create", "{target_score:11}"))["room_id"]
        H.go(b, BASE, "/lobby", 0.5)
        seat = json.loads(H.post(b, "/api/t/%s/join" % room)).get("seat")
        # B to the partner's seat (2), bots in the two others.
        if seat != 2:
            H.post(a, "/api/t/%s/seat" % room, "{action:'swap',a:%d,b:2}" % seat)
        for i in (1, 3):
            H.post(a, "/api/t/%s/seat" % room, "{action:'bot',seat:%d}" % i)
        H.go(a, BASE, "/t/" + room, 0.5); H.go(b, BASE, "/t/" + room, 0.5)
        H.post(a, "/api/t/%s/start" % room)
        time.sleep(5)
        end = time.time() + 90
        while time.time() < end:
            if a.js("!!document.querySelector('#seat-head-2 .turn-num')"):
                break
            for x in (a, b):
                r = x.js(STEP)
                if r == "tap": time.sleep(0.4); x.js(PICK); time.sleep(1.0)
            time.sleep(0.3)
        time.sleep(0.8)
        return [a, b]
    if name == "team":
        c = player(w, h, lang, "Khalil")
        H.go(c, BASE, "/", 1.0)
        c.js("document.getElementById('team-form').submit()"); time.sleep(5)
        play(c, 2, 90)
        return [c]
    raise SystemExit(f"unknown scene {name}")


def main():
    srv = H.Server(PORT, extra_env=ENV).start()
    try:
        for lang in LANGS:
            for name in SCENES:
                for size in SIZES:
                    w, h = (int(x) for x in size.split("x"))
                    cs = scene(name, lang, w, h)
                    c = cs[0]
                    f = f"{PREFIX}{name}_{lang}_{size}"
                    c.shot(os.path.join(OUT, f + ".png"))
                    print(json.dumps({"file": f, "checks": json.loads(c.js(CHECKS)), "log": c.log[-3:]},
                                     ensure_ascii=False), flush=True)
                    H.cleanup(); H.PROCS.clear()
    except BaseException:
        import traceback
        traceback.print_exc()
        sys.stdout.flush(); sys.stderr.flush()
    finally:
        H.cleanup(); srv.stop(); os._exit(0)


if __name__ == "__main__":
    main()
