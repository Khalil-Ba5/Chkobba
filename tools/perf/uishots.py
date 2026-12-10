"""Game-UI screenshots (branch game-ui): every screen the redesign touches,
saved as small WebP files, with a few layout checks.

usage: python uishots.py <port> <outdir> [sizes] [langs] [scenes]
  sizes:  390x844,375x667,1920x1080         langs: fr,ar-TN
  scenes: home_new, home_ret (phones: + its two sheets), game_1v1, game_2v2,
          results, results_2v2, reward, profile, friends, sound_chip
Prints one JSON line per screenshot: {file, checks, log}.
"""
import io, json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness as H  # noqa: E402

PORT = int(sys.argv[1]); OUT = os.path.abspath(sys.argv[2]); os.makedirs(OUT, exist_ok=True)
SIZES = (sys.argv[3] if len(sys.argv) > 3 else "390x844,1920x1080").split(",")
LANGS = (sys.argv[4] if len(sys.argv) > 4 else "fr,ar-TN").split(",")
SCENES = (sys.argv[5] if len(sys.argv) > 5 else
          "home_new,home_ret,game_1v1,game_2v2,results,reward,profile,friends").split(",")
BASE = f"http://127.0.0.1:{PORT}"
ENV = {"CHKOBBA_TEST_HOOKS": "1", "CHKOBBA_RATE_LIMITS": "0", "TURN_SECONDS": "600",
       "GOOGLE_CLIENT_ID": "shots.apps.googleusercontent.com", "GOOGLE_CLIENT_SECRET": "shots"}

GAMES = [
    dict(mode="1v1", category="online", opponents=["Yasmine"], bots=[False], my=11, opp=8, result="W", chk=1),
    dict(mode="solo", category="bot", opponents=["Sidi Daoued"], my=6, opp=11, result="L"),
    dict(mode="2v2", category="bot", opponents=["Salah", "Karim"], bots=[True, True], my=11, opp=4, result="W", haya=1),
    dict(mode="1v1", category="online", opponents=["Ines"], bots=[False], my=11, opp=5, result="W", chk=2),
]
NAMES = {"fr": ("Khalil", "Yasmine", "Mehdi"), "ar-TN": ("خليل", "ياسمين", "مهدي"), "en": ("Khalil", "Yasmine", "Mehdi")}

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
  const vis = e => !!e && e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).display !== 'none';
  const out = { overflowX: document.documentElement.scrollWidth > innerWidth + 1, dir: document.documentElement.dir || 'ltr',
                pageH: document.documentElement.scrollHeight };
  const fonts = new Set();
  document.querySelectorAll('h1, h2, button, .lobby-btn').forEach(e => { if (vis(e)) fonts.add(getComputedStyle(e).fontFamily.split(',')[0].replace(/["']/g, '')); });
  out.fonts = Array.from(fonts);
  const small = Array.from(document.querySelectorAll('button, a.lobby-btn, [role=button]')).filter(e => {
    if (!vis(e)) return false; const b = e.getBoundingClientRect(); return b.width > 0 && b.top < innerHeight && b.bottom > 0 && (b.height < 32 || b.width < 32);
  }).map(e => (e.id || e.className || e.tagName).toString().slice(0, 40));
  if (small.length) out.smallTargets = small.slice(0, 8);
  const fx = document.querySelector('.reward-moment'); if (fx) out.reward = vis(fx);
  // Text sitting on the page background (no solid box under it): its
  // contrast against the lamp gradient + the zellige lines (game-ui.css "8").
  const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
  const mix = (a, b, t) => a.map((x, i) => x + (b[i] - x) * t);
  const lum = c => { const v = c.map(x => { x /= 255; return x <= .03928 ? x / 12.92 : Math.pow((x + .055) / 1.055, 2.4); });
                     return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]; };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + .05) / (Math.min(x, y) + .05); };
  const W = document.documentElement.clientWidth;
  const lamp = (x, y) => { const t = Math.min(1, Math.hypot((x - W / 2) / (1.5 * W), y / 680));
    const c = t <= .4 ? mix(hex('#1c4a35'), hex('#0f2a1e'), t / .4) : mix(hex('#0f2a1e'), hex('#0b1712'), (t - .4) / .6);
    return mix(c, hex('#e9d9a8'), .04); };
  const onBg = e => { for (let a = e; a && a !== document.body; a = a.parentElement) { const s = getComputedStyle(a);
    const bg = s.backgroundColor.match(/[\d.]+/g); if ((bg && (bg.length < 4 || +bg[3] > .5)) || s.backgroundImage !== 'none') return false; } return true; };
  const low = [];
  if (!document.body.classList.contains('session-game')) document.querySelectorAll('body *').forEach(e => {
    if (!vis(e) || !Array.from(e.childNodes).some(n => n.nodeType === 3 && n.textContent.trim())) return;
    if (e.closest('.res-overlay, .reward-moment, svg') || !onBg(e)) return;
    const s = getComputedStyle(e), b = e.getBoundingClientRect(); if (+s.opacity < .99) return;
    const col = s.color.match(/[\d.]+/g).slice(0, 3).map(Number);
    const r = ratio(col, lamp(b.left + b.width / 2, b.top + scrollY + b.height / 2));
    const big = parseFloat(s.fontSize) >= 24 || (parseFloat(s.fontSize) >= 18.66 && +s.fontWeight >= 700);
    if (r < (big ? 3 : 4.5)) low.push((e.id || e.className || e.tagName).toString().slice(0, 30) + ' ' + r.toFixed(2));
  });
  if (low.length) out.lowContrast = low.slice(0, 8);
  return JSON.stringify(out);
})()"""


def save(c, name):
    if not name.startswith("reward"):
        # A reward moment the setup earned (games played on the way): closed,
        # as a player would, so the screen itself shows.
        for _ in range(8):
            if not c.js("!!document.querySelector('.reward-moment')"):
                break
            c.js("document.querySelectorAll('.reward-moment').forEach(e=>e.click())"); time.sleep(0.4)
    raw = c.call("Page.captureScreenshot")["data"]
    import base64
    from PIL import Image
    img = Image.open(io.BytesIO(base64.b64decode(raw))).convert("RGB")
    img.save(os.path.join(OUT, name + ".webp"), "WEBP", quality=72, method=6)
    print(json.dumps({"file": name, "checks": json.loads(c.js(CHECKS)), "log": c.log[-3:]}, ensure_ascii=False), flush=True)


def player(w, h, lang, name="Khalil", seed=True):
    c = H.browser(w=w, h=h, mobile=w <= 820)
    H.set_name(c, BASE, name)
    H.post(c, "/api/profile/locale", json.dumps({"locale": lang}))
    if seed:
        for g in GAMES:
            H.post(c, "/__test/finish_game", json.dumps(g))
        H.post(c, "/api/first_visit/dismiss")
    return c


def my_turn(c):
    return c.js("(()=>{const h=[...document.querySelectorAll('#hand-cards .hand-card.selectable, .t2-hand .selectable')];"
                "return h.some(e=>e.getClientRects().length>0)})()")


def play(c, moves, secs=60):
    done, end = 0, time.time() + secs
    while time.time() < end:
        if done >= moves and my_turn(c):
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


def friends_setup(lang, w, h):
    me_n, a_n, b_n = NAMES[lang]
    me = player(w, h, lang, me_n)
    a = player(390, 844, lang, a_n, seed=False); b = player(390, 844, lang, b_n, seed=False)
    for x in (me, a, b):
        H.post(x, "/api/account/recovery", "{action:'create'}")
    ids = {}
    for x in (a, b):
        H.go(x, BASE, "/profile", 0.5)
        ids[x] = x.js("document.getElementById('pf-number-value').textContent.replace(/\\D/g,'')")
    # a is a friend (request accepted), b sent a request (pending).
    H.post(me, "/api/friends/lookup", "{number:'%s'}" % ids[a])
    H.post(me, "/api/friends/add", "{number:'%s'}" % ids[a])
    H.go(a, BASE, "/friends", 0.5)
    reqs = json.loads(a.js("fetch('/api/friends/requests').then(r=>r.text())"))["requests"]
    for r in reqs:
        H.post(a, "/api/friends/respond", "{request_id:%s,accept:true}" % json.dumps(r.get("id") or r.get("request_id")))
    H.go(me, BASE, "/profile", 0.5)
    my_no = me.js("document.getElementById('pf-number-value').textContent.replace(/\\D/g,'')")
    H.post(b, "/api/friends/lookup", "{number:'%s'}" % my_no)
    H.post(b, "/api/friends/add", "{number:'%s'}" % my_no)
    return me


def scenes(name, lang, w, h, size):
    phone = w <= 820
    tag = f"{name}_{lang}_{size}"
    if name in ("home_new", "home_ret"):
        c = player(w, h, lang, seed=(name == "home_ret"))
        H.go(c, BASE, "/", 1.8)
        save(c, tag)
        if phone and name == "home_ret":
            for tile in ("friends", "bots"):
                sel = f".m-tile[data-sheet=\"{tile}\"]"
                if not c.js(f"!!document.querySelector('{sel}')"):
                    continue
                c.js(f"document.querySelector('{sel}').click()"); time.sleep(0.7)
                save(c, f"home_sheet-{tile}_{lang}_{size}")
                c.js("var b=document.querySelector('.play-card.sheet-on .m-sheet-close'); if(b) b.click();"); time.sleep(0.4)
    elif name == "game_1v1":
        c = player(w, h, lang)
        H.go(c, BASE, "/", 1.0)
        c.js("document.getElementById('solo-form').submit()"); time.sleep(4)
        play(c, 2)
        save(c, tag)
    elif name == "game_2v2":
        c = player(w, h, lang)
        H.go(c, BASE, "/", 1.0)
        c.js("document.getElementById('team-form').submit()"); time.sleep(5)
        play(c, 2, 90)
        save(c, tag)
    elif name == "results":
        c = player(w, h, lang)
        H.go(c, BASE, "/", 1.0)
        c.js("document.getElementById('solo-form').submit()"); time.sleep(4)
        room = c.js("window.Game&&window.Game.roomId")
        r = json.loads(H.post(c, "/__test/end_match", json.dumps({"room_id": room, "my": 21, "opp": 14, "chk": 2})))
        assert r.get("ok"), r
        H.go(c, BASE, c.js("location.pathname+location.search"), 3.5)
        save(c, tag)
    elif name == "results_2v2":
        # The 2v2 results are filled in the page when the match ends (js/team-table.js):
        # the same call, on a 2v2 table.
        c = player(w, h, lang)
        H.go(c, BASE, "/", 1.0)
        c.js("document.getElementById('team-form').submit()"); time.sleep(3)
        c.js("document.getElementById('team-match-over').style.display='flex';"
             "ChkResults.fill({outcome:'lose',my:17,opp:21,oppLabel:'Salah · Karim',feats:{chk:1,haya:1}})")
        time.sleep(1.2)
        save(c, tag)
    elif name == "reward":
        c = player(w, h, lang)
        H.go(c, BASE, "/", 1.5)
        if not c.js("!!(window.ChkReward && window.CHK_ME)"):
            return
        # The real path: this browser last saw the player one level lower.
        c.js("(()=>{const m=window.CHK_ME;localStorage.setItem('chk_me_seen_'+m.id,"
             "JSON.stringify({level:m.level-1,goals:m.goals,founder:m.founder}))})()")
        H.go(c, BASE, "/", 1.0)            # the moment opens 350 ms after load; confetti mid-flight
        save(c, tag)
    elif name == "sound_chip":
        c = player(w, h, lang, seed=False)          # never chose: the chip on the first tap
        H.go(c, BASE, "/", 1.2)
        c.js("document.body.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true}))"); time.sleep(0.8)
        save(c, tag)
    elif name == "profile":
        c = player(w, h, lang)
        H.go(c, BASE, "/profile", 1.8)
        save(c, tag)
    elif name == "friends":
        c = friends_setup(lang, w, h)
        H.go(c, BASE, "/friends", 1.8)
        save(c, tag)
    else:
        raise SystemExit(f"unknown scene {name}")


def main():
    srv = H.Server(PORT, extra_env=ENV).start()
    try:
        for lang in LANGS:
            for name in SCENES:
                for size in SIZES:
                    w, h = (int(x) for x in size.split("x"))
                    try:
                        scenes(name, lang, w, h, size)
                    except Exception as exc:
                        print(json.dumps({"file": f"{name}_{lang}_{size}", "error": str(exc)[:300]}), flush=True)
                    H.cleanup(); H.PROCS.clear()
    finally:
        H.cleanup(); srv.stop(); os._exit(0)


if __name__ == "__main__":
    main()
