"""Motion lab: real games in WebKit (iPhone 15) and Chromium (CPU 4x / 6x), with the
tracer (tracer.js) recording every socket event, every card animation, frames,
long tasks and the turn indicator, and shaping delivery (latency, jitter,
bursts, a 3 s stall, background/return).  REPORT.md "Motion, final".

    from lab import Lab
    with Lab("webkit") as lab:
        data = lab.solo(moves=8, shape=dict(lat=150, jit=100))
"""
import json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "perf"))
import harness as H  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

TRACER = open(os.path.join(HERE, "tracer.js"), encoding="utf-8").read()

# What a player does: play the first playable hand card (one that captures when there is one); pick a capture option.
TAP = r"""(()=>{const h=[...document.querySelectorAll('#hand-cards .hand-card.selectable')];if(!h.length)return null;
const t=[...document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)')].map(e=>(e.dataset.cardStr||'').slice(0,-1));
const x=h.find(e=>t.includes((e.dataset.cardStr||'').slice(0,-1)))||h[0]; x.click(); return x.dataset.cardStr;})()"""
PICK = r"""(()=>{const o=document.querySelector('.capture-option'); if(o&&o.offsetParent){o.click();return 1;} return 0;})()"""
KEEP = r"""(()=>{var k=document.getElementById('cut-keep-btn'); if(k&&k.offsetParent){k.click();return 1;} return 0;})()"""
CLOSE = r"""(()=>{const m=document.querySelector('.reward-moment,.daily-pop,.match-over-panel .btn-primary'); if(m){(m.querySelector('button')||m).click();return 1;}return 0;})()"""


class Lab:
    def __init__(self, kind="webkit", cpu=1, port=None):
        self.kind, self.cpu = kind, cpu
        self.port = port or H.free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.srv = None
        self.pw = None
        self.br = None

    def __enter__(self):
        self.srv = H.Server(self.port, extra_env={"CHKOBBA_TEST_HOOKS": "1", "CHKOBBA_RATE_LIMITS": "0",
                                                  "CHKOBBA_BOT_OFFER_AFTER": "2"}).start()
        self.pw = sync_playwright().start()
        if self.kind == "webkit":
            self.br = self.pw.webkit.launch()
        else:
            self.br = self.pw.chromium.launch(channel="chrome", headless=True)
        return self

    def __exit__(self, *a):
        try:
            self.br.close(); self.pw.stop()
        finally:
            self.srv.stop()

    # ── players ─────────────────────────────────────────────────────────
    def player(self, name="Khalil", shape=None, lang="fr", trace=True):
        if self.kind == "webkit":
            dev = dict(self.pw.devices["iPhone 15"])
            ctx = self.br.new_context(**dev, locale="fr-FR")
        else:
            ctx = self.br.new_context(viewport={"width": 393, "height": 852}, device_scale_factor=3, is_mobile=True, has_touch=True,
                                      locale="fr-FR")
        if trace:
            ctx.add_init_script("window.__LAB = %s;" % json.dumps(shape or {}))
            ctx.add_init_script(TRACER)
        p = ctx.new_page()
        p.errors = []
        p.on("pageerror", lambda e: p.errors.append(str(e)[:200]))
        p.console = []
        p.on("console", lambda m: p.console.append((m.type, m.text[:300])) if m.type in ("warning", "error") else None)
        if self.kind != "webkit" and self.cpu != 1:
            cdp = ctx.new_cdp_session(p)
            cdp.send("Emulation.setCPUThrottlingRate", {"rate": self.cpu})
        p.goto(self.base + "/lobby")
        self.post(p, "/api/profile/name", {"name": name})
        self.post(p, "/api/profile/locale", {"locale": lang})
        self.post(p, "/api/first_visit/dismiss")
        return p

    def post(self, p, url, body=None):
        return p.evaluate("""([u, b]) => fetch(u, {method:'POST', headers:{'Content-Type':'application/json'},
            body: JSON.stringify(Object.assign({_csrf_token: document.querySelector('meta[name=csrf-token]').content}, b))})
            .then(r => r.text())""", [url, body or {}])

    def trace(self, p):
        return p.evaluate("() => window.__T ? JSON.parse(JSON.stringify(Object.assign({}, window.__T, {cfg: undefined}))) : null")

    # ── games ───────────────────────────────────────────────────────────
    def keep_cut(self, p):
        for _ in range(16):
            if p.evaluate(KEEP):
                return
            time.sleep(0.5)

    def my_turn(self, p):
        return p.evaluate("() => !!document.querySelector('#hand-cards .hand-card.selectable')")

    def play_loop(self, p, moves, timeout=40, between=0.6):
        """Play *moves* cards. Returns how many were played."""
        done, t0 = 0, time.time()
        while done < moves and time.time() - t0 < timeout * max(1, moves // 3):
            p.evaluate(KEEP)
            if p.evaluate(CLOSE) == 0 and p.evaluate(TAP):
                time.sleep(0.5)
                p.evaluate(PICK)
                done += 1
                time.sleep(between)
            time.sleep(0.25)
        return done

    def solo(self, moves=8, shape=None, level="medium"):
        p = self.player(shape=shape)
        p.goto(self.base + "/")
        time.sleep(1.0)
        p.evaluate("document.getElementById('solo-form').submit()")
        time.sleep(3)
        self.keep_cut(p)
        time.sleep(3)
        n = self.play_loop(p, moves)
        time.sleep(3)
        out = self.trace(p)
        out["played"] = n
        out["errors"] += p.errors
        p.context.close()
        return out

    def step(self, p):
        """One poll of a page: close popups, keep the cut, play if it is my turn. Returns 1 when a card was played."""
        p.evaluate(KEEP)
        if p.evaluate(CLOSE):
            return 0
        if p.evaluate(TAP):
            time.sleep(0.45)
            p.evaluate(PICK)
            return 1
        return 0

    def play_pages(self, pages, moves, timeout=150):
        """Play until the first page has made *moves* moves (every page plays when it is its turn)."""
        done = [0] * len(pages)
        t0 = time.time()
        while done[0] < moves and time.time() - t0 < timeout:
            for i, p in enumerate(pages):
                done[i] += self.step(p)
            time.sleep(0.3)
        return done[0]

    def online1v1(self, moves=8, shape=None):
        a = self.player("Amira", shape=shape)
        b = self.player("Sami", trace=False)
        room = json.loads(self.post(a, "/api/rooms/invite", {"target_score": 31}))["room_id"]
        a.goto(f"{self.base}/play/{room}")
        self.post(b, f"/api/rooms/{room}/join")
        b.goto(f"{self.base}/play/{room}")
        time.sleep(4)
        n = self.play_pages([a, b], moves)
        time.sleep(3)
        out = self.trace(a)
        out["played"] = n
        out["errors"] += a.errors
        a.context.close(); b.context.close()
        return out

    def team_online(self, moves=8, shape=None):
        a = self.player("Amira", shape=shape)
        r = json.loads(self.post(a, "/api/t/quickmatch"))
        a.goto(self.base + r["url"])
        time.sleep(4)
        room = r["room_id"]
        for _ in range(8):
            res = self.post(a, f"/api/t/{room}/fill_bots")
            if '"ok"' in res:
                break
            time.sleep(1.5)
        time.sleep(4)
        n = self.play_pages([a], moves)
        time.sleep(3)
        out = self.trace(a)
        out["played"] = n
        out["errors"] += a.errors
        a.context.close()
        return out
