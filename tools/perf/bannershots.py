"""Connection banner and dot (Part 7): screenshots and a layout check, in a
real online 1v1, at phone and desktop sizes, LTR (fr) and RTL (ar).

usage: python bannershots.py <out_dir> [probe]
For each size and language: a few moves are played, then the page's network
dies (reconnecting), then the browser goes offline. Screenshots of each
state, and the check: the banner must not overlap the score pills, the
last-move line, the hand, the opponent's cards or the bottom bar.
"probe": only the connected state, with every element's box (to choose a place).
Writes <out_dir>/<size>_<lang>_<state>.png and <out_dir>/bannershots.json.
"""
import base64, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness as H  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", "banner")
PROBE = "probe" in sys.argv[2:]
ONLY = "team" if "team" in sys.argv[2:] else ("1v1" if "1v1" in sys.argv[2:] else None)
SIZES = [("390x844", 390, 844, True), ("375x667", 375, 667, True), ("1280x800", 1280, 800, False)]
LANGS = ["fr", "ar-TN"]

# Elements the banner must never cover, by name.
KEEP = {
    "hud": ".hud", "scores": "#table-match-scores", "last_moves": "#last-move-top.has-moves",
    "hand": "#hand-cards", "opp_cards": "#bot-cards", "opp_zone": ".opp-zone", "bar": "#side-panels",
    "felt": ".felt", "hint": "#selection-hint", "table": "#table-cards",
}
# The 2v2 page (team_online.html): the scores are in the top bar.
KEEP_TEAM = {
    "hud": ".hud", "scores": ".team-scores", "last_moves": "#last-move-top.has-moves", "t2_banner": "#t2-banner",
    "hand": "#hand-cards", "partner": "#seat-2", "left": "#seat-1", "right": "#seat-3",
    "felt": ".team-felt", "hint": "#team-hint", "table": "#table-cards",
}
BOXES_JS = """(()=>{const K=%s, out={};
for (const [k,s] of Object.entries(K)) { const e=document.querySelector(s);
  if(!e||!e.getClientRects().length) continue; const r=e.getBoundingClientRect();
  if(r.width<1||r.height<1) continue; out[k]=[Math.round(r.left),Math.round(r.top),Math.round(r.right),Math.round(r.bottom)]; }
const b=document.getElementById('conn-banner');
if(b&&b.classList.contains('show')){const r=b.getBoundingClientRect(); out.banner=[Math.round(r.left),Math.round(r.top),Math.round(r.right),Math.round(r.bottom)];
  out.banner_bg=getComputedStyle(b).backgroundColor; out.banner_text=b.innerText;}
const d=document.querySelector('#conn-dot'); if(d){const cs=getComputedStyle(d); const r=d.getBoundingClientRect();
  out.dot={cls:d.className,bg:cs.backgroundColor,opacity:cs.opacity,size:[Math.round(r.width),Math.round(r.height)],shadow:cs.boxShadow};}
out.scrollH=document.documentElement.scrollHeight; out.innerH=innerHeight; out.state=window.ChkConn&&ChkConn.state;
return out;})()"""
BOXES = BOXES_JS % json.dumps(KEEP)
BOXES_TEAM = BOXES_JS % json.dumps(KEEP_TEAM)
TT_STEP = r"""(()=>{
const vis=e=>!!e&&e.getClientRects().length>0&&getComputedStyle(e).display!=='none'&&getComputedStyle(e).visibility!=='hidden';
const o=document.querySelector('.capture-option'); if(vis(o)){o.click();return 'pick';}
const h=[...document.querySelectorAll('#hand-cards .hand-card.selectable')];
if(!h.length) return 'wait';
const t=[...document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)')].map(e=>(e.dataset.cardStr||'').slice(0,-1));
const x=h.find(e=>t.includes((e.dataset.cardStr||'').slice(0,-1)))||h[0]; x.click(); return 'tap';})()"""
TAP = r"""(()=>{const h=[...document.querySelectorAll('#hand-cards .hand-card.selectable')];if(!h.length)return null;
const t=[...document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)')].map(e=>(e.dataset.cardStr||'').slice(0,-1));
const x=h.find(e=>t.includes((e.dataset.cardStr||'').slice(0,-1)))||h[0]; x.click(); return x.dataset.cardStr;})()"""
PICK = r"""(()=>{const o=document.querySelector('.capture-option'); if(o&&o.offsetParent){o.click();return 1;} return 0;})()"""


def shot(c, name):
    data = c.call("Page.captureScreenshot", format="png")["data"]
    open(os.path.join(OUT, name), "wb").write(base64.b64decode(data))


def overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def wait_state(c, want, secs=20):
    end = time.time() + secs
    while time.time() < end:
        if c.js("window.ChkConn&&ChkConn.state") == want:
            return True
        time.sleep(0.2)
    return False


def play_some(a, b, n=3):
    done, t0 = 0, time.time()
    while done < n and time.time() - t0 < 60:
        for c in (a, b):
            if c.js(TAP):
                time.sleep(0.4); c.js(PICK); done += 1; time.sleep(1.6)
        time.sleep(0.3)


def one(port, size, w, h, mobile, lang):
    pa, pb = H.Proxy(H.free_port(), port), H.Proxy(H.free_port(), port)
    ba, bb = f"http://127.0.0.1:{pa.listen}", f"http://127.0.0.1:{pb.listen}"
    a = H.browser(w=w, h=h, mobile=mobile)
    b = H.browser(w=390, h=844, mobile=True)
    H.set_name(a, ba, "Khalil"); H.set_name(b, bb, "Yasmine")
    H.post(a, "/api/profile/locale", json.dumps({"locale": lang}))
    H.post(b, "/api/profile/locale", json.dumps({"locale": "fr"}))
    H.go(a, ba, "/lobby", 1.0)
    room = json.loads(H.post(a, "/api/rooms/invite", "{target_score:11}"))["room_id"]
    H.go(a, ba, "/play/" + room, 1.5)
    H.go(b, bb, "/lobby", 1.0)
    H.post(b, "/api/rooms/%s/join" % room)
    H.go(b, bb, "/play/" + room, 1.0)
    time.sleep(6)
    for c in (a, b):
        c.js("(function(){var k=document.getElementById('cut-keep-btn'); if(k && k.offsetParent) k.click();})()")
    time.sleep(7)
    play_some(a, b)
    time.sleep(2)
    want_dir = "rtl" if lang.startswith("ar") else "ltr"
    got = a.js("document.documentElement.getAttribute('lang')+' '+document.documentElement.dir")
    if not str(got).endswith(want_dir):
        raise RuntimeError(f"{lang}: page is '{got}', wanted dir {want_dir}")
    res = {"connected": a.js(BOXES)}
    shot(a, f"{size}_{lang}_connected.png")
    if PROBE:
        return res
    pa.cut(); pa.down(300)
    wait_state(a, "reconnecting")
    time.sleep(2.5)
    res["reconnecting"] = a.js(BOXES)
    shot(a, f"{size}_{lang}_reconnecting.png")
    a.call("Network.enable")
    a.call("Network.emulateNetworkConditions", offline=True, latency=0, downloadThroughput=-1, uploadThroughput=-1)
    a.js("window.dispatchEvent(new Event('offline'));1")
    wait_state(a, "offline")
    time.sleep(1.0)
    res["offline"] = a.js(BOXES)
    shot(a, f"{size}_{lang}_offline.png")
    return res


def check_dir(c, lang):
    want = "rtl" if lang.startswith("ar") else "ltr"
    got = c.js("document.documentElement.getAttribute('lang')+' '+document.documentElement.dir")
    if not str(got).endswith(want):
        raise RuntimeError(f"{lang}: page is '{got}', wanted dir {want}")


def go_down(a, pa, name, boxes):
    """Reconnecting (server unreachable), then offline (the browser says so)."""
    res = {}
    pa.cut(); pa.down(300)
    wait_state(a, "reconnecting")
    time.sleep(2.5)
    res["reconnecting"] = a.js(boxes)
    shot(a, f"{name}_reconnecting.png")
    a.call("Network.enable")
    a.call("Network.emulateNetworkConditions", offline=True, latency=0, downloadThroughput=-1, uploadThroughput=-1)
    a.js("window.dispatchEvent(new Event('offline'));1")
    wait_state(a, "offline")
    time.sleep(1.0)
    res["offline"] = a.js(boxes)
    shot(a, f"{name}_offline.png")
    return res


def team_one(port, size, w, h, mobile, lang):
    names = ["Khalil", "Yasmine", "Mehdi", "Sarra"]
    W, P = [], []
    for i, n in enumerate(names):
        p = H.Proxy(H.free_port(), port)
        c = H.browser(w=w, h=h, mobile=mobile) if i == 0 else H.browser(w=390, h=844, mobile=True)
        base = f"http://127.0.0.1:{p.listen}"
        H.set_name(c, base, n)
        H.post(c, "/api/profile/locale", json.dumps({"locale": lang if i == 0 else "fr"}))
        W.append((c, base)); P.append(p)
    c0, b0 = W[0]
    room = json.loads(H.post(c0, "/api/t/create", "{target_score:11}"))["room_id"]
    H.go(c0, b0, "/t/" + room, 1.0)
    for c, base in W[1:]:
        H.post(c, f"/api/t/{room}/join"); H.go(c, base, "/t/" + room, 1.0)
    time.sleep(2)
    H.post(c0, f"/api/t/{room}/start")
    time.sleep(8)
    moves, t0 = 0, time.time()
    while moves < 5 and time.time() - t0 < 90:
        for c, _b in W:
            if c.js(TT_STEP) == "tap":
                moves += 1; time.sleep(0.4); c.js(PICK); time.sleep(1.2)
        time.sleep(0.3)
    time.sleep(2)
    check_dir(c0, lang)
    name = f"team_{size}_{lang}"
    res = {"connected": c0.js(BOXES_TEAM)}
    shot(c0, f"{name}_connected.png")
    if PROBE:
        return res
    res.update(go_down(c0, P[0], name, BOXES_TEAM))
    return res


def check(res):
    probs = []
    for state in ("reconnecting", "offline"):
        r = res.get(state) or {}
        if "banner" not in r:
            probs.append(f"{state}: no banner"); continue
        # The hint row ("choose a card") is the banner's place: nothing can be
        # played while the connection is down.
        for k in ("hud", "scores", "last_moves", "hand", "opp_cards", "bar", "table",
                  "t2_banner", "partner", "left", "right"):
            if k in r and overlaps(r["banner"], r[k]):
                probs.append(f"{state}: banner over {k}")
        # The banner floats: it must not make the page taller than it was.
        before = max((res.get("connected") or {}).get("scrollH", 0), r.get("innerH", 0))
        if r.get("scrollH", 0) > before + 1:
            probs.append(f"{state}: the banner makes the page scroll ({r['scrollH']} > {before})")
    return probs


def main():
    os.makedirs(OUT, exist_ok=True)
    port = H.free_port()
    srv = H.Server(port, extra_env={"CHKOBBA_TEST_HOOKS": "1"}).start()
    out = {}
    try:
        runs = [(kind, s, lang) for kind in ("1v1", "team") if ONLY in (None, kind)
                for s in SIZES for lang in LANGS]
        for kind, (size, w, h, mobile), lang in runs:
                key = f"{size}_{lang}" if kind == "1v1" else f"team_{size}_{lang}"
                fn = one if kind == "1v1" else team_one
                try:
                    out[key] = fn(port, size, w, h, mobile, lang)
                    out[key]["problems"] = [] if PROBE else check(out[key])
                except Exception as e:
                    out[key] = {"error": str(e)[:300]}
                finally:
                    H.cleanup(); H.PROCS.clear()
                print(key, json.dumps(out[key].get("problems", out[key].get("error")), ensure_ascii=False), flush=True)
    finally:
        H.cleanup(); srv.stop()
    json.dump(out, open(os.path.join(OUT, "bannershots.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
