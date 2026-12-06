"""Sound diagnostics: background music and effects across pages, in real Chrome.

usage: python sound.py <port> [policy]
  policy: "real" (default) = Chrome's own rule, sound needs a tap or click on
          the page; "free" = autoplay allowed (as on a site you use often).

A sampler in every page records the music 25 times a second (track, position,
paused, muted, the volume actually applied) and every effect played. Each
scenario prints what a player would hear: when the music becomes audible
after a page opens, jumps in its position, fade-ins that restart, and the
final state. Nothing here changes the app.
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness as H

PORT = int(sys.argv[1]); POLICY = sys.argv[2] if len(sys.argv) > 2 else "real"
B = f"http://127.0.0.1:{PORT}"
EXTRA = ("--autoplay-policy=document-user-activation-required",) if POLICY == "real" else ()

SAMPLER = r"""(function(){
  if (window.__snd) return;
  var S = window.__snd = {m: [], fx: [], err: []};
  window.addEventListener('error', function(e){ S.err.push(String(e.message)); });
  (function hook(){
    if (!window.ChkAudio) return setTimeout(hook, 10);
    var p = window.ChkAudio.play;
    window.ChkAudio.play = function(n){ var a = p.apply(this, arguments); S.fx.push([Math.round(performance.now()), n, !!a]); return a; };
  })();
  setInterval(function(){
    var m = window.ChkMusic, a = m && m.el && m.el();
    if (!a) return;
    var vol = a.muted || a.paused ? 0 : (a._gain ? a._gain.gain.value : a.volume);
    S.m.push([Math.round(performance.now()), m.kind(), +a.currentTime.toFixed(2), a.paused, a.muted, +vol.toFixed(4)]);
  }, 40);
})();"""


def tap(c, x=5, y=300):
    for t in ("mousePressed", "mouseReleased"):
        c.call("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)


def page_report(c, tag):
    """What the music did on the page now open."""
    try:
        S = json.loads(c.js("JSON.stringify(window.__snd||null)"))
    except Exception:
        return None
    if not S or not S["m"]:
        print(f"  {tag}: no music samples")
        return None
    m = S["m"]
    audible = next((r for r in m if r[5] > 0.005), None)
    peak = max(r[5] for r in m)
    # A fade-in restarting: the volume drops while the music plays unmuted.
    restarts = sum(1 for p, q in zip(m, m[1:]) if not q[3] and not q[4] and p[5] > 0.004 and q[5] < p[5] * 0.6)
    # Position jumps (> 0.6 s off the clock) while playing.
    jumps = []
    for p, q in zip(m, m[1:]):
        if p[3] or q[3]:
            continue
        exp = p[2] + (q[0] - p[0]) / 1000
        if abs(q[2] - exp) > 0.6 and not (q[2] < 1 and p[2] > 20):   # a loop back to 0 is fine
            jumps.append((round(p[2], 1), round(q[2], 1)))
    last = m[-1]
    full = next((r for r in m if peak > 0 and r[5] >= peak * 0.9), None)
    out = {"track": last[1], "audible_after_ms": audible[0] if audible else None,
           "full_after_ms": full[0] if full else None,
           "start_pos": audible[2] if audible else None, "end_pos": last[2],
           "peak_vol": round(peak, 4), "fade_restarts": restarts, "jumps": jumps[:4],
           "end": "paused" if last[3] else ("muted" if last[4] else "playing"),
           "fx": len(S["fx"]), "errors": S["err"][:3]}
    print(f"  {tag}: " + json.dumps(out, ensure_ascii=False))
    return out


def browser():
    c = H.browser("chrome", headless=True, w=390, h=844, mobile=True, extra=EXTRA)
    c.call("Page.addScriptToEvaluateOnNewDocument", source=SAMPLER)
    return c


def go(c, path, wait=2.5):
    """Typed in the address bar: the browser wants a new tap before sound."""
    c.call("Page.navigate", url=B + path)
    time.sleep(wait)


def nav(c, path, wait=2.5):
    """A link or button on the page, the way players move."""
    c.js("location.href=%s;1" % json.dumps(path))
    time.sleep(wait)


def music_pos(c):
    return c.js("(window.ChkMusic&&window.ChkMusic.el())?+window.ChkMusic.el().currentTime.toFixed(2):null")


def main():
    srv = H.Server(PORT).start()
    try:
        c = browser()
        H.set_name(c, B, "Tester")

        print("0. Address typed in: Chrome allows no sound before a tap")
        go(c, "/lobby", 2.0); page_report(c, "lobby, no tap")
        print("1. First visit, then a tap")
        go(c, "/", 2.0); page_report(c, "home before tap")
        tap(c); time.sleep(2.5); page_report(c, "home after tap")

        print("2. Page to page by links (menu track): home -> lobby -> profile -> lobby, no taps")
        for path in ("/lobby", "/profile", "/lobby"):
            before = music_pos(c); t = time.time()
            nav(c, path, 3.0)
            r = page_report(c, path)
            if r and r["start_pos"] is not None and before is not None:
                print(f"     left at {before}s, heard again at {r['start_pos']}s "
                      f"(clock moved {round(time.time() - t, 1)}s)")

        print("3. Refresh three times quickly")
        for _ in range(3):
            c.js("location.reload();1"); time.sleep(0.6)
        time.sleep(2.5); page_report(c, "after 3 refreshes")

        print("4. Back and forward")
        nav(c, "/profile", 2.5)
        c.js("history.back();1"); time.sleep(2.5); page_report(c, "back to lobby")
        c.js("history.forward();1"); time.sleep(2.5); page_report(c, "forward to profile")

        print("5. Mute then unmute within 0.1 s, on the lobby")
        go(c, "/lobby", 2.5); tap(c); time.sleep(1.5)
        c.js("var b=document.querySelector('[data-audio-toggle]');b.click();setTimeout(function(){b.click()},100);1")
        time.sleep(2.0); page_report(c, "after quick mute/unmute")

        print("6. Tab hidden 3 s, then shown")
        c.js("Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});"
             "Object.defineProperty(document,'visibilityState',{configurable:true,get:()=>'hidden'});"
             "document.dispatchEvent(new Event('visibilitychange'));1")
        time.sleep(1.0); hid = c.js("window.ChkMusic.el().paused")
        c.js("Object.defineProperty(document,'hidden',{configurable:true,get:()=>false});"
             "Object.defineProperty(document,'visibilityState',{configurable:true,get:()=>'visible'});"
             "document.dispatchEvent(new Event('visibilitychange'));1")
        time.sleep(2.0); print(f"     paused while hidden: {hid}"); page_report(c, "shown again")

        print("7. Menu -> game -> menu -> game: each track resumes where it was")
        nav(c, "/", 2.0)
        menu_left = music_pos(c)
        c.js("document.getElementById('solo-form').submit()"); time.sleep(5); tap(c, 5, 120); time.sleep(3)
        game_left = music_pos(c); r = page_report(c, "game (solo)")
        nav(c, "/lobby", 3.0); r1 = page_report(c, "lobby")
        if r1: print(f"     menu track left at {menu_left}s, heard again at {r1['start_pos']}s")
        c.js("history.back();1"); time.sleep(3.0)
        r2 = page_report(c, "game again")
        if r2: print(f"     game track left at {game_left}s, heard again at {r2['start_pos']}s")

        print("8. Two tabs: mute in one, the other follows")
        # A second tab of the same browser (shared storage), opened over CDP.
        tgt = c.call("Target.createTarget", url=B + "/lobby")
        time.sleep(3)
        other = None
        for t in json.load(__import__("urllib.request").request.urlopen(f"http://127.0.0.1:{c.port}/json")):
            if t.get("id") == tgt["targetId"]:
                other = H.CDP(t["webSocketDebuggerUrl"]); other.call("Runtime.enable")
        nav(c, "/lobby", 2.5); tap(c); time.sleep(1.5)
        c.js("document.querySelector('[data-audio-toggle]').click();1"); time.sleep(1.5)
        if other:
            st = other.js("JSON.stringify({muted:window.ChkAudio.isMuted(),paused:window.ChkMusic.el().paused})")
            print(f"     tab 1 muted; tab 2 sees: {st}")
        c.js("document.querySelector('[data-audio-toggle]').click();1"); time.sleep(1.0)

        print("9. Effects in a solo game: every deal card sounds")
        H.cleanup(); H.PROCS.clear()
        c = browser(); H.set_name(c, B, "Tester2")   # a new player: no game open yet
        go(c, "/", 2.0); tap(c)
        c.js("document.getElementById('solo-form').submit()"); time.sleep(1.0)
        for _ in range(30):
            if c.js("!!(document.getElementById('cut-keep-btn')&&document.getElementById('cut-keep-btn').offsetParent)"):
                c.js("window.__snd.fx=[];document.getElementById('cut-keep-btn').click();1"); break
            time.sleep(0.2)
        time.sleep(4.5)
        fx = json.loads(c.js("JSON.stringify(window.__snd.fx)"))
        deal = [f for f in fx if f[1] == "deal_card"]
        print(f"     deal_card asked {len(deal)} times, played {sum(1 for f in deal if f[2])}")
        print("console:", [l for l in c.log if "favicon" not in l][-5:])
    finally:
        H.cleanup(); srv.stop()


if __name__ == "__main__":
    main()
