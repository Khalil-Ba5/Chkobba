"""End-to-end check of the service worker in headless Chrome (REPORT.md "PWA").

    venv/Scripts/python tools/perf/pwa_check.py [outdir]

Starts the app on a free port, opens it as a phone (390×844), and checks:
the worker takes control; the cache holds only versioned static files (no
page, API, socket or auth answer, even after a game was played); with the
server stopped a page shows the offline page, and it comes back by itself
when the server returns; a short server blip during a game shows no offline
page. Writes offline-<lang>.png to outdir when given.
"""
import json, os, re, sys, time

sys.path.insert(0, os.path.dirname(__file__))
import harness as H  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else None
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (("  " + str(detail)) if detail else ""), flush=True)


def wait(c, expr, cap=15.0):
    end = time.time() + cap
    while time.time() < end:
        try:
            if c.js(expr, timeout=10):
                return True
        except Exception:
            pass
        time.sleep(0.25)
    return False


def sw_version(c):
    return c.js("""new Promise(res => { const ch = new MessageChannel(); ch.port1.onmessage = e => res(e.data);
        const w = navigator.serviceWorker.controller; if (!w) return res(null);
        w.postMessage({type: 'VERSION'}, [ch.port2]); setTimeout(() => res(null), 3000); })""")


def cached_urls(c):
    return c.js("""caches.keys().then(ks => Promise.all(ks.map(k => caches.open(k).then(c => c.keys())
        .then(rs => rs.map(r => k + ' ' + new URL(r.url).pathname + new URL(r.url).search))))).then(a => [].concat(...a))""")


def main():
    port = H.free_port()
    srv = H.Server(port, extra_env={"APP_VERSION": "aaaaaaa", "CHKOBBA_TEST_HOOKS": "1",
                                    "CHKOBBA_RATE_LIMITS": "0", "TURN_SECONDS": "600"}).start()
    base = f"http://127.0.0.1:{port}"
    c = H.browser(w=390, h=844, mobile=True)
    try:
        H.go(c, base, "/?source=pwa", 1.0)
        check("worker controls the page after a reload",
              wait(c, "navigator.serviceWorker.ready.then(()=>true)") and
              (H.go(c, base, "/", 1.0) or True) and wait(c, "!!navigator.serviceWorker.controller"))
        # Some traffic: API calls, a game against the computer (socket.io), the profile.
        H.post(c, "/api/prefs", '{"sound": true}')
        c.js("fetch('/api/online').then(r=>r.status)")
        c.js("fetch('/api/profile/prompt').then(r=>r.status)")
        H.go(c, base, "/profile", 1.0)
        H.go(c, base, "/lobby", 1.0)
        H.go(c, base, "/", 1.5)
        keys = cached_urls(c)
        names = sorted({k.split(" ")[0] for k in keys})
        paths = [k.split(" ", 1)[1] for k in keys]
        check("two caches, both versioned", len(names) == 2 and all(n.startswith("chk-") for n in names), names)
        bad = [p for p in paths if not (p.startswith("/static/") and "?v=" in p)
               and not p.startswith("/i18n/") and not p.startswith("/offline?v=")
               and not re.fullmatch(r"/static/fonts/[\w-]+-[0-9a-f]{6}\.woff2", p)]
        check("only versioned static files (+ offline page) cached", not bad, bad[:5])
        check("no API / socket / auth / admin answer cached",
              not [p for p in paths if p.startswith(("/api", "/socket.io", "/auth", "/admin"))])
        check("no page cached", not [p for p in paths if p in ("/", "/profile", "/lobby", "/?source=pwa")])
        check("fonts, scripts, CSS cached",
              any(".woff2" in p for p in paths) and any(p.startswith("/static/js/") for p in paths)
              and any(".css" in p for p in paths), len(paths))

        # Pages through the worker reach the server with the page's own User-Agent
        # (navigation preload): Android in-app browsers are still recognised.
        ua = c.js("navigator.userAgent")
        c.call("Emulation.setUserAgentOverride", userAgent=ua + " [FBAN/FB4A;FBAV/489.0]")
        H.go(c, base, "/", 1.0)
        check("controlled page sees the in-app browser server-side",
              c.js("!!navigator.serviceWorker.controller") and
              c.js("(document.querySelector('.pwa-install')||{}).getAttribute && document.querySelector('.pwa-install').getAttribute('data-inapp')") == "facebook")
        c.call("Emulation.setUserAgentOverride", userAgent=ua)

        # Offline: the server goes away.
        for lang in ("fr", "ar-TN"):
            c.js("document.cookie='chk_lang=%s;path=/'" % lang)
            srv.stop()
            c.call("Page.navigate", url=base + "/profile")
            shown = wait(c, "document.getElementById('t') && document.getElementById('t').textContent.length>0", 20)
            title = c.js("document.getElementById('t') && document.getElementById('t').textContent")
            d = c.js("document.documentElement.dir")
            check(f"offline page ({lang})", shown and title, (title, d))
            if OUT:
                time.sleep(0.6); c.shot(os.path.join(OUT, f"offline-{lang}.png"))
            srv.start()
            back = wait(c, "!document.getElementById('t') && document.readyState==='complete'", 40)
            check(f"back by itself when the server returns ({lang})", back, c.js("location.pathname"))
        c.js("document.cookie='chk_lang=fr;path=/'")

        # A blip during a game: no offline page, the page stays.
        H.go(c, base, "/", 1.0)
        r = c.js("""fetch('/api/rooms/create-bot',{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({_csrf_token:document.querySelector('meta[name=csrf-token]').content})})
            .then(r=>r.json()).catch(e=>({error:String(e)}))""")
        url = "/play/" + r["room_id"] if (r or {}).get("room_id") else None
        if url:
            H.go(c, base, url, 2.5)
            c.js("window.__marker=1")
            srv.stop(); time.sleep(3); srv.start(); time.sleep(4)
            check("short blip in a game: same page, no offline page",
                  c.js("window.__marker===1 && !document.getElementById('t')"), c.js("location.pathname"))
        else:
            check("started a game against the computer", False, r)

        # ── Part 3: a new version is deployed while the player is in a game.
        H.go(c, base, "/", 1.0)
        v1 = sw_version(c)
        srv.stop(); srv.env["APP_VERSION"] = "bbbbbbb"; srv.start()
        c.js("document.getElementById('solo-form').submit()"); time.sleep(4)      # a navigation: checks /sw.js
        room = c.js("window.Game&&window.Game.roomId")
        got = wait(c, "window.ChkPwa && ChkPwa.pendingUpdate()", 20)
        time.sleep(2)
        check("update found during the game", got)
        check("no update bar during the game", not c.js("(function(b){return !!b && !b.hidden})(document.getElementById('pwa-update'))"))
        r = json.loads(H.post(c, "/__test/end_match", json.dumps({"room_id": room, "my": 21, "opp": 14, "chk": 2})))
        H.go(c, base, c.js("location.pathname+location.search"), 3.5)
        bar = wait(c, "(function(b){return !!b && !b.hidden})(document.getElementById('pwa-update'))", 8)
        check("update bar on the results screen", bar and r.get("ok"), c.js("document.getElementById('pwa-update') && document.getElementById('pwa-update').textContent"))
        if OUT:
            c.shot(os.path.join(OUT, "update-results-fr.png"))
        c.js("document.cookie='chk_lang=ar-TN;path=/'")
        H.go(c, base, "/", 1.5)
        bar = wait(c, "(function(b){return !!b && !b.hidden})(document.getElementById('pwa-update'))", 8)
        check("update bar on the home screen (ar-TN)", bar)
        if OUT:
            c.shot(os.path.join(OUT, "update-home-ar-TN.png"))
        check("still the old worker until the tap", sw_version(c) == v1)
        c.js("window.__marker=1; document.querySelector('#pwa-update .pwa-bar-go').click()")
        reloaded = wait(c, "window.__marker===undefined && document.readyState==='complete'", 15)
        time.sleep(1.5)
        v2 = sw_version(c)
        check("tap: new worker and a reload", reloaded and v2 and v2 != v1, (v1, v2))
        check("no bar after the update", not c.js("(function(b){return !!b && !b.hidden})(document.getElementById('pwa-update'))"))
        c.js("document.cookie='chk_lang=fr;path=/'")
    finally:
        srv.stop(); c.proc.kill(); H.cleanup()
    failed = [r for r in results if not r[1]]
    print(json.dumps({"passed": len(results) - len(failed), "failed": len(failed)}), flush=True)
    os._exit(1 if failed else 0)


if __name__ == "__main__":
    main()
