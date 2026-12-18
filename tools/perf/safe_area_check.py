"""The installed iPhone app against the notch (REPORT.md "Safe areas").

Playwright in the installed Chrome, an iPhone 15 viewport (393x852) in
standalone mode (display-mode: standalone) with Chrome's own safe-area
override: top 59 px (Dynamic Island), bottom 34 px (home indicator). Fixed and
sticky elements may draw their background under the insets, but their
content (buttons, score pills, the last-move line, banners, toasts) must not
touch them, and the leave button must really be the element under the finger.

    venv/Scripts/python tools/perf/safe_area_check.py [outdir]      # screenshots too
    check(lang, ...) / run(shots=None) are used by tests/test_safe_area.py.
"""
import json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness as H  # noqa: E402

W, HH, TOP, BOTTOM = 393, 852, 59, 34

# One scan: the fixed / sticky things on the page and what they hold.
SCAN = """([T, B]) => {
  const VW = innerWidth, VH = innerHeight, bad = [];
  const vis = e => { const s = getComputedStyle(e), r = e.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && +s.opacity > 0.05 && r.width > 1 && r.height > 1; };
  const name = e => (e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') +
    (e.className && e.className.baseVal === undefined ? '.' + String(e.className).trim().split(/\\s+/).slice(0, 2).join('.') : ''));
  const CONTENT = 'a,button,input,select,textarea,[role=button],img,svg,.table-score,.lm-line,.hud-score,.conn-dot,.count-badge';
  const hit = (r) => r.bottom > 0.5 && r.top < T - 0.5 ? 'top' : (r.top < VH - 0.5 && r.bottom > VH - B + 0.5 ? 'bottom' : null);
  document.querySelectorAll('body *').forEach(el => {
    const s = getComputedStyle(el);
    if (s.position !== 'fixed' && s.position !== 'sticky') return;
    if (!vis(el)) return;
    const r = el.getBoundingClientRect();
    if (r.width >= VW * 0.95 && r.height >= VH * 0.95) {           // a full-screen layer: look inside it
      el.querySelectorAll(CONTENT).forEach(c => { if (vis(c) && !c.closest('[aria-hidden=true]')) {
        const k = hit(c.getBoundingClientRect()); if (k) bad.push([name(el) + ' > ' + name(c), k, Math.round(c.getBoundingClientRect().top), Math.round(c.getBoundingClientRect().bottom)]); } });
      return;
    }
    const edge = r.top <= 1 || r.bottom >= VH - 1;                 // a bar: its background may reach the edge
    const subs = edge ? Array.from(el.querySelectorAll(CONTENT)).filter(vis) : [el];
    subs.forEach(c => { const q = c.getBoundingClientRect(); const k = hit(q);
      if (k) bad.push([name(el) + (c === el ? '' : ' > ' + name(c)), k, Math.round(q.top), Math.round(q.bottom)]); });
  });
  // The leave button must be what a finger lands on.
  const back = document.querySelector('.hud > .hud-game-back');
  let leave = null;
  if (back) { const r = back.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
    const at = document.elementFromPoint(x, y);
    leave = {ok: !!at && (at === back || back.contains(at)), top: Math.round(r.top), h: Math.round(r.height), by: at && name(at)}; }
  const hud = document.querySelector('.hud');
  return {bad, leave, hudTop: hud ? Math.round(hud.getBoundingClientRect().top) : null,
          hudBottom: hud ? Math.round(hud.getBoundingClientRect().bottom) : null,
          overflowX: document.documentElement.scrollWidth > innerWidth + 1};
}"""


def context(br, lang):
    ctx = br.new_context(viewport={"width": W, "height": HH}, device_scale_factor=3, is_mobile=True, has_touch=True,
                         locale={"ar-TN": "ar-TN", "fr": "fr-FR"}.get(lang, "en-US"),
                         user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
                                    "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1")
    return ctx


def standalone(ctx, page, top=TOP, bottom=BOTTOM):
    cdp = ctx.new_cdp_session(page)
    cdp.send("Emulation.setSafeAreaInsetsOverride", {"insets": {"top": top, "bottom": bottom, "left": 0, "right": 0}})
    cdp.send("Emulation.setEmulatedMedia", {"features": [{"name": "display-mode", "value": "standalone"}]})
    return cdp


def post(p, url, body=None):
    return p.evaluate("""([u, b]) => fetch(u, {method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify(Object.assign({_csrf_token: document.querySelector('meta[name=csrf-token]').content}, b))})
        .then(r => r.text())""", [url, body or {}])


def scan(p):
    return p.evaluate(SCAN, [TOP, BOTTOM])


def banner(p, on=True):
    p.evaluate("(on) => ChkConn.setState(on ? 'reconnecting' : 'connected')", on)
    time.sleep(0.5)


def run(lang="fr", shots=None):
    """Returns {page-name: scan result}. *shots*: a folder for .png screenshots."""
    from playwright.sync_api import sync_playwright
    port = H.free_port()
    base = f"http://127.0.0.1:{port}"
    srv = H.Server(port, extra_env={"CHKOBBA_TEST_HOOKS": "1", "CHKOBBA_RATE_LIMITS": "0"}).start()
    res = {}

    def look(p, name, with_banner=False):
        time.sleep(0.8)
        if with_banner:
            banner(p)
        r = scan(p)
        res[name] = r
        if shots:
            os.makedirs(shots, exist_ok=True)
            p.screenshot(path=os.path.join(shots, f"{name}_{lang}.png"))
        if with_banner:
            banner(p, False)
        return r
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch(channel="chrome", headless=True)
            ctx = context(br, lang)
            a = ctx.new_page()
            standalone(ctx, a)
            a.goto(base + "/lobby")
            post(a, "/api/profile/locale", {"locale": lang})
            post(a, "/api/profile/name", {"name": "Yasmine"})
            for path, name in (("/", "home"), ("/lobby", "lobby"), ("/goals", "goals"), ("/leaderboard", "leaderboard")):
                a.goto(base + path)
                look(a, name, with_banner=(name == "home"))

            # 1v1 against a second player (one move in, so the last-move line shows).
            ctx2 = context(br, "fr")
            b = ctx2.new_page()
            b.goto(base + "/lobby")
            post(b, "/api/profile/name", {"name": "Mehdi"})
            room = json.loads(post(a, "/api/rooms/invite", {"target_score": 11}))["room_id"]
            a.goto(f"{base}/play/{room}")
            post(b, f"/api/rooms/{room}/join")
            b.goto(f"{base}/play/{room}")
            end = time.time() + 40
            while time.time() < end:
                for p in (a, b):
                    p.evaluate("() => { var k = document.getElementById('cut-keep-btn'); if (k && k.offsetParent) k.click(); }")
                if a.evaluate("() => !!document.querySelector('#hand-cards .hand-card')"):
                    break
                time.sleep(0.4)
            time.sleep(1.5)
            for p in (a, b):
                mine = p.evaluate("() => !!(window._gameEngine && _gameEngine.getState().human_is_current)")
                if mine:
                    p.evaluate("() => { var c = document.querySelector('#hand-cards .hand-card'); c.click();"
                               " var t = document.querySelector('#table-cards .table-card.valid-capture'); if (t) t.click(); }")
                    break
            time.sleep(2.5)
            look(a, "game_1v1")
            look(a, "game_1v1_banner", with_banner=True)

            # 2v2 with friends (three more guests join, the host starts).
            tid = json.loads(post(a, "/api/t/create"))["room_id"]
            others = []
            for i in range(3):
                cx = context(br, "fr")
                pg = cx.new_page()
                pg.goto(base + "/lobby")
                post(pg, "/api/profile/name", {"name": "Ami%d" % i})
                post(pg, f"/api/t/{tid}/join")
                others.append(pg)
            a.goto(f"{base}/t/{tid}")
            time.sleep(1.5)
            post(a, f"/api/t/{tid}/start")
            time.sleep(4)
            look(a, "game_2v2")
            look(a, "game_2v2_banner", with_banner=True)

            # 2v2 against the computer (the offline table page).
            c = ctx.new_page()
            standalone(ctx, c)
            c.goto(base + "/team")
            c.evaluate("() => document.querySelector('form[action$=\"/team/start\"]').submit()")
            time.sleep(7)
            look(c, "game_2v2_practice")
            br.close()
    finally:
        srv.stop()
    return res


def problems(res):
    out = []
    for name, r in res.items():
        for b in r["bad"]:
            out.append(f"{name}: {b[0]} touches the {b[1]} inset (top {b[2]}, bottom {b[3]})")
        if r["leave"] is not None and not r["leave"]["ok"]:
            out.append(f"{name}: the leave button is covered by {r['leave']['by']}")
        if r["leave"] is not None and r["leave"]["top"] < TOP:
            out.append(f"{name}: the leave button starts at {r['leave']['top']} px, under the status bar ({TOP} px)")
        if r["hudBottom"] is not None and r["leave"] is not None and r["hudBottom"] < TOP + 40:
            out.append(f"{name}: the game header ends at {r['hudBottom']} px")
        if r["overflowX"]:
            out.append(f"{name}: the page scrolls sideways")
    return out


if __name__ == "__main__":
    out = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else None
    bad = []
    for lang in ("fr", "ar-TN"):
        res = run(lang, out)
        for name, r in res.items():
            print(lang, name, "leave=%s hud=%s-%s bad=%d" % (r["leave"], r["hudTop"], r["hudBottom"], len(r["bad"])), flush=True)
        bad += [f"[{lang}] {x}" for x in problems(res)]
    print("\n".join(bad) or "no problems", flush=True)
    sys.stdout.flush()
    os._exit(1 if bad else 0)
