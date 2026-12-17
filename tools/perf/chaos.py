"""Connection hardening, part 4: chaos tests with real pages (headless Chrome,
390x844, fr), each page behind its own harness.Proxy (its own network).

usage: python chaos.py <label> [tests]
  tests: c1,c2,c3,c4,c5,c6,c7,c9 (default all; c8 is chaos_load.py, c10 is
  tests/test_chaos_once.py)

c1  1v1 and 2v2 at 300 ms RTT + 5% loss: a full match each
c2  a network switch right after a tap (all connections die at once)
c3  the page hidden (frozen) 30 s / 90 s / 3 min: random 1v1, friends 1v1,
    vs the computer; as a browser tab and as the installed app
c4  airplane mode 10 s, on my turn and on the opponent's turn
c5  bfcache: leave the game page and come back with "back"
c6  SIGTERM + restart during a 1v1, a 2v2, the matchmaking queue and a
    waiting friends table
c7  the database slow (2 s per round trip) for 30 s, then unreachable 10 s,
    mid-game (Postgres)
c9  polling only: a full 1v1 with WebSocket switched off on the page, and
    with WebSocket blocked by the network (the page falls back by itself)

Every case ends with scen.Table.check() (both pages agree with each other
and with their own state, nothing left in flight, no console errors) plus
its own checks; "ok" sums them up. Writes tools/perf/out/chaos_<label>.json.
"""
import json, os, subprocess, sys, time, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness as H  # noqa: E402

LABEL = sys.argv[1] if len(sys.argv) > 1 else "run"
NAMES = (sys.argv[2] if len(sys.argv) > 2 else "c1,c2,c3,c4,c5,c6,c7,c9").split(",")
PORT = H.free_port()
sys.argv = ["scen.py", str(PORT), "chaos_" + LABEL, ""]
import scen as S  # noqa: E402

OUT = S.OUT
RES = {}
PG = os.environ.get("CHK_PG", "postgresql://chkobba:chkobba@127.0.0.1:54329")

# Every card played or captured, as the page receives it (to count a move once).
CP = r"""(function(){
  if(window.__cp) return; window.__cp = [];
  (function hook(){ var G = window.Game; if(!G || !G.socket) return setTimeout(hook, 30);
    ['card_played','cards_captured'].forEach(function(n){ G.socket.on(n, function(d){
      window.__cp.push([Date.now(), d && d.seat, d && (d.card || d.played_card)]); }); }); })();
})();"""
STANDALONE = r"""(function(){try{Object.defineProperty(navigator,'standalone',{get:()=>true});}catch(e){}
  var mm = window.matchMedia; window.matchMedia = function(q){ if(/display-mode:\s*standalone/.test(q))
    return {matches:true, media:q, addListener:function(){}, removeListener:function(){},
            addEventListener:function(){}, removeEventListener:function(){}}; return mm.call(window, q); };})();"""
POLLING = "(function(){try{sessionStorage.setItem('chk_transport','polling')}catch(e){}})();"
TRANSPORT = "(window.Game&&Game.socket&&Game.socket.io.engine&&Game.socket.io.engine.transport&&Game.socket.io.engine.transport.name)||null"


def record(name, d):
    probs = d.get("problems") or []
    d["ok"] = bool(d.get("ok", True)) and not probs and not d.get("error")
    RES[name] = d
    print(name, "OK" if d["ok"] else "FAIL", json.dumps(d, ensure_ascii=False, default=str)[:900], flush=True)
    os.makedirs(OUT, exist_ok=True)
    json.dump(RES, open(os.path.join(OUT, f"chaos_{LABEL}.json"), "w", encoding="utf-8"),
              indent=1, ensure_ascii=False, default=str)


class Table(S.Table):
    """scen.Table, French, with the card counter; extra page scripts first."""

    def __init__(self, port, lat=0, loss=0.0, scripts=()):
        super().__init__(port, lat=lat, loss=loss)
        for c in (self.a, self.b):
            for src in (CP,) + tuple(scripts):
                c.call("Page.addScriptToEvaluateOnNewDocument", source=src)

    def start(self, target=11, kind="invite"):
        a, b = self.a, self.b
        H.set_name(a, self.ba, "Khalil"); H.set_name(b, self.bb, "Yasmine")
        for c, base in ((a, self.ba), (b, self.bb)):
            H.post(c, "/api/profile/locale", json.dumps({"locale": "fr"}))
        if kind == "invite":
            H.go(a, self.ba, "/lobby", 1.0)
            self.room = json.loads(H.post(a, "/api/rooms/invite", "{target_score:%d}" % target))["room_id"]
            H.go(a, self.ba, "/play/" + self.room, 1.5)
            H.go(b, self.bb, "/lobby", 1.0)
            H.post(b, "/api/rooms/%s/join" % self.room)
            H.go(b, self.bb, "/play/" + self.room, 1.0)
        else:                                       # random: both ask for a quick match
            H.go(a, self.ba, "/lobby", 1.0); H.go(b, self.bb, "/lobby", 1.0)
            ra = json.loads(H.post(a, "/api/rooms/quickmatch"))
            rb = json.loads(H.post(b, "/api/rooms/quickmatch"))
            self.room = rb.get("room_id") or ra.get("room_id")
            H.go(a, self.ba, "/play/" + self.room, 1.0)
            H.go(b, self.bb, "/play/" + self.room, 1.0)
        time.sleep(6)
        return self

    def cp(self, c):
        try: return json.loads(c.js("JSON.stringify(window.__cp||[])"))
        except Exception: return []

    def mover(self, wait=20):
        end = time.time() + wait
        while time.time() < end:
            for c, p in ((self.a, self.pa), (self.b, self.pb)):
                s = self.st(c)
                if s and s.get("mine") and s.get("hand") and not s.get("fly"):
                    return c, p
            self.step_others()
            time.sleep(0.25)
        return None, None

    def step_others(self):
        for c in (self.a, self.b):
            try:
                r = c.js(S.STEP.replace("const h=[", "if(1)return 'wait';const h=["))   # only cut / next round
            except Exception:
                r = None
            if r in ("cut", "next"): time.sleep(0.3)

    def tap(self, c):
        r = c.js(S.STEP)
        if r == "tap":
            time.sleep(0.3); c.js(S.PICK)
        return r


def played_card(c):
    return c.js("(window.Game&&Game._pending&&Game._pending.cardStr)||window.__lastTap||null")


TAPCARD = r"""(()=>{const h=[...document.querySelectorAll('#hand-cards .hand-card.selectable')];if(!h.length)return null;
const t=[...document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)')].map(e=>(e.dataset.cardStr||'').slice(0,-1));
const x=h.find(e=>t.includes((e.dataset.cardStr||'').slice(0,-1)))||h[0]; window.__lastTap=x.dataset.cardStr; x.click(); return x.dataset.cardStr;})()"""


def full_match(T, limit=1500):
    n = T.play(until_over=True, limit=limit, pause=0.3)
    d = T.check()
    d["moves"] = n
    d["screen_repaired"] = [T.a.js("window.ChkAnim.healed||0"), T.b.js("window.ChkAnim.healed||0")]
    d["match_over_both"] = bool((d["A"] or {}).get("mo") and (d["B"] or {}).get("mo"))
    if not d["match_over_both"]:
        d["problems"].append("the match did not end on both pages")
    return d


# ── c1: 300 ms RTT + 5% loss ────────────────────────────────────────────────
def c1(port):
    T = Table(port, lat=300, loss=0.05).start(target=11)
    try:
        record("c1_1v1_rtt300_loss5", full_match(T, limit=1800))
    finally: T.close()
    record("c1_2v2_rtt300_loss5", team_match(port, lat=300, loss=0.05))


# ── c2: a network switch right after a tap ─────────────────────────────────
def c2(port):
    T = Table(port).start(target=31)
    out, probs = [], []
    try:
        T.play(moves=1)                                 # past the cut and the deal
        for delay_ms in (0, 20, 60, 150, 400, 0, 20, 60, 150, 400):
            c, p = T.mover()
            if not c: probs.append("no turn"); break
            other = T.b if c is T.a else T.a
            seat_cards_before = T.st(c)["hand"]
            card = c.js(TAPCARD)
            if not card: continue
            time.sleep(0.3); c.js(S.PICK)
            time.sleep(delay_ms / 1000)
            t_cut = time.time() * 1000
            p.cut()                                     # Wi-Fi -> 4G: every connection dies
            ms, how = S.reconnect_after(T, c, t_cut, wait=20)
            T.settle(1.5)
            seen = [x for x in T.cp(other) if x[2] == card]
            hand_after = T.st(c)["hand"]
            dealt = hand_after > seat_cards_before          # a new deal came in between
            once = len(seen) == 1
            out.append({"delay_ms": delay_ms, "card": card, "reconnect_ms": ms, "how": how,
                        "opponent_saw": len(seen), "hand": [seat_cards_before, hand_after]})
            if not once: probs.append(f"{card} seen {len(seen)}x by the opponent (cut {delay_ms} ms after the tap)")
            if not dealt and hand_after != seat_cards_before - 1:
                probs.append(f"{card}: hand {seat_cards_before}->{hand_after}")
        d = T.check(); d["problems"] += probs; d["taps"] = out
        if len(out) < 8: d["problems"].append(f"only {len(out)} taps tested")
        record("c2_network_switch_after_tap", d)
    finally: T.close()


# ── c3: the page hidden ─────────────────────────────────────────────────────
HIDE = ("Object.defineProperty(document,'visibilityState',{configurable:true,get:()=>'hidden'});"
        "Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});"
        "document.dispatchEvent(new Event('visibilitychange'));window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}));1")
SHOW = ("delete document.visibilityState;delete document.hidden;"
        "window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}));"
        "document.dispatchEvent(new Event('visibilitychange'));1")


def solo_page(port, scripts=()):
    c = H.browser("chrome", w=390, h=844, mobile=True)
    for src in (S.PROBE, CP) + tuple(scripts):
        c.call("Page.addScriptToEvaluateOnNewDocument", source=src)
    base = f"http://127.0.0.1:{port}"
    H.go(c, base, "/lobby", 0.8)
    H.post(c, "/api/profile/locale", json.dumps({"locale": "fr"}))
    H.go(c, base, "/", 1.5)
    c.js("document.getElementById('solo-form').submit()")
    time.sleep(4)
    return c


def solo_steps(c, n, limit=60):
    done, t0 = 0, time.time()
    while done < n and time.time() - t0 < limit:
        r = c.js(S.STEP)
        if r == "tap":
            time.sleep(0.3); c.js(S.PICK); done += 1
        time.sleep(0.4)
    return done


def c3(port):
    for app in ("browser", "installed"):
        scripts = (STANDALONE,) if app == "installed" else ()
        for kind in ("random", "friends", "computer"):
            for secs in (30, 90, 180):
                name = f"c3_hidden_{secs}s_{kind}_{app}"
                try:
                    if kind == "computer":
                        record(name, hidden_solo(port, secs, scripts, app))
                    else:
                        record(name, hidden_1v1(port, secs, kind, scripts, app))
                except Exception as e:
                    import traceback; traceback.print_exc()
                    record(name, {"error": str(e)[:300]})
                    H.cleanup(); H.PROCS.clear()


def expected(kind, secs):
    """What the rules say (ui/sockets: a frozen page is noticed after ~10 s
    (ping 5 s + 5 s), then the reconnect window: 30 s random, 90 s friends;
    the computer never takes over a game against the computer)."""
    if kind == "computer":
        return "continues"
    window = 30 if kind == "random" else 90
    return "continues" if secs < 10 + window - 2 else "computer took the seat"


def hidden_1v1(port, secs, kind, scripts, app):
    T = Table(port, scripts=scripts).start(target=31, kind="random" if kind == "random" else "invite")
    try:
        T.play(moves=3)
        standalone = T.a.js("window.matchMedia('(display-mode: standalone)').matches")
        T.a.js(HIDE)
        T.a.call("Page.setWebLifecycleState", state="frozen")
        t_down = time.time() * 1000
        end = time.time() + secs
        while time.time() < end:                    # the opponent plays on when it is their turn
            r = T.b.js(S.STEP)
            if r == "tap": time.sleep(0.3); T.b.js(S.PICK)
            time.sleep(0.6)
        T.a.call("Page.setWebLifecycleState", state="active")
        T.a.js(SHOW)
        t_up = time.time() * 1000
        ms, how = S.reconnect_after(T, T.a, t_up, wait=20)
        time.sleep(2)
        sa = T.st(T.a)
        replaced = bool(sa.get("replaced") or sa.get("gone"))
        got = "computer took the seat" if replaced else "continues"
        after = 0 if replaced else T.play(moves=4, limit=90)
        d = T.check(both=not replaced)
        exp = expected(kind, secs)
        d.update({"hidden_s": secs, "kind": kind, "app": app, "standalone_seen_by_page": standalone,
                  "expected": exp, "got": got, "back_to_state_ms": ms, "how": how, "moves_after": after,
                  "b_events": [e[1] for e in T.events(T.b) if e[0] >= t_down][:10]})
        if got != exp: d["problems"].append(f"expected '{exp}', got '{got}'")
        if got == "continues" and after < 2: d["problems"].append("no move after coming back")
        return d
    finally: T.close()


def hidden_solo(port, secs, scripts, app):
    c = solo_page(port, scripts)
    try:
        solo_steps(c, 2)
        c.js(HIDE)
        c.call("Page.setWebLifecycleState", state="frozen")
        time.sleep(secs)
        c.call("Page.setWebLifecycleState", state="active")
        c.js(SHOW)
        t_up = time.time()
        ok_state = None
        for _ in range(100):
            s = c.js(S.STATE)
            if s and s.get("connected") and not s.get("nostate"): ok_state = s; break
            time.sleep(0.2)
        back_ms = round((time.time() - t_up) * 1000)
        after = solo_steps(c, 3)
        s = c.js(S.STATE) or {}
        probs = []
        if not ok_state: probs.append("not back")
        if after < 2: probs.append("no move after coming back")
        if s.get("check"): probs.append("screen != state: " + "; ".join(s["check"]))
        errs = [l for l in c.log if "favicon" not in l and "missed update" not in l]
        return {"hidden_s": secs, "kind": "computer", "app": app, "expected": "continues",
                "got": "continues" if ok_state and after >= 2 else "stuck", "back_ms": back_ms,
                "moves_after": after, "console": errs[-6:], "problems": probs}
    finally:
        H.cleanup(); H.PROCS.clear()


# ── c4: airplane mode 10 s ──────────────────────────────────────────────────
def airplane(c, p, on):
    c.call("Network.enable")
    c.call("Network.emulateNetworkConditions", offline=on, latency=0, downloadThroughput=-1, uploadThroughput=-1)
    if on:
        p.cut(); p.down(3600)
    else:
        p.down_until = 0.0
    c.js("window.dispatchEvent(new Event('%s'));1" % ("offline" if on else "online"))


def c4(port):
    for whose in ("mine", "theirs"):
        T = Table(port).start(target=31)
        try:
            T.play(moves=2)
            c, p = T.mover()
            if whose == "theirs":                       # the one offline is the one waiting
                c, p = (T.b, T.pb) if c is T.a else (T.a, T.pa)
            other = T.b if c is T.a else T.a
            airplane(c, p, True)
            time.sleep(1.0)
            s_off = T.st(c)
            note = tap_note = None
            if whose == "mine":
                before = s_off["hand"]
                c.js(TAPCARD); time.sleep(0.3); c.js(S.PICK); time.sleep(0.8)
                tap_note = c.js("(document.getElementById('chk-socket-note')||{}).textContent||''")
                if T.st(c)["hand"] != before: note = "an offline tap changed the hand"
            else:                                       # the opponent plays meanwhile
                for _ in range(10):
                    r = other.js(S.STEP)
                    if r == "tap": other.js(S.PICK); break
                    time.sleep(0.4)
            time.sleep(max(0, 10 - 2))
            airplane(c, p, False)
            t_up = time.time() * 1000
            ms, how = S.reconnect_after(T, c, t_up, wait=20)
            time.sleep(1.5)
            after = T.play(moves=4, limit=90)
            d = T.check()
            d.update({"whose_turn": whose, "offline_dot": s_off.get("banner"), "tap_note": tap_note,
                      "back_to_state_ms": ms, "how": how, "moves_after": after})
            if not s_off.get("banner"): d["problems"].append("no banner while offline")
            if note: d["problems"].append(note)
            if whose == "mine" and "pas partie" not in (tap_note or "").lower():     # connection.tap_blocked (fr)
                d["problems"].append("the offline tap was not refused out loud")
            if after < 2: d["problems"].append("no move after coming back")
            record(f"c4_airplane_10s_{whose}_turn", d)
        finally: T.close()


# ── c5: bfcache ─────────────────────────────────────────────────────────────
BF = r"""(function(){ window.__bf = window.__bf || {shows: []};
  window.addEventListener('pageshow', function(e){ window.__bf.shows.push(e.persisted); }); })();"""


def c5(port):
    T = Table(port, scripts=(BF,)).start(target=31)
    try:
        T.play(moves=3)
        T.a.js("window.__mark = 42; location.href = '/lobby'; 1")
        time.sleep(2.5)
        T.a.js("history.back(); 1")
        time.sleep(3)
        restored = T.a.js("window.__mark === 42")           # same JS heap: restored from bfcache
        nav = T.a.js("(performance.getEntriesByType('navigation')[0]||{}).type")
        shows = T.a.js("JSON.stringify(window.__bf.shows)")
        ms, how = S.reconnect_after(T, T.a, time.time() * 1000 - 3000, wait=15)
        time.sleep(1.5)
        after = T.play(moves=4, limit=90)
        d = T.check()
        d.update({"restored_from_bfcache": restored, "navigation": nav, "pageshow_persisted": shows,
                  "state_after_ms": ms, "moves_after": after,
                  "same_room": T.a.js("window.Game.roomId") == T.room})
        if after < 2: d["problems"].append("no move after back")
        if not d["same_room"]: d["problems"].append("not in the game after back")
        record("c5_bfcache_back", d)
    finally: T.close()


# ── c6: SIGTERM + restart ───────────────────────────────────────────────────
def sigterm_restart(srv):
    """What Render does on a deploy without overlap: SIGTERM (the drain),
    the process exits, a new one starts on the same database."""
    t0 = time.time()
    req = urllib.request.Request(f"http://127.0.0.1:{srv.port}/__test/drain", data=b"{}",
                                 headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=10)
    try: srv.p.wait(timeout=40)
    except subprocess.TimeoutExpired: srv.stop()
    srv.p = None
    down = time.time() - t0
    time.sleep(1.0)
    srv.start()
    return round(down, 2), round(time.time() - t0, 2)


def c6(port, srv):
    # 1v1 mid-game
    T = Table(port).start(target=31)
    try:
        T.play(moves=4)
        t0 = time.time() * 1000
        down, total = sigterm_restart(srv)
        banner = T.st(T.a).get("banner")
        ms_a, how_a = S.reconnect_after(T, T.a, t0 + total * 1000, wait=30)
        ms_b, how_b = S.reconnect_after(T, T.b, t0 + total * 1000, wait=30)
        time.sleep(1.5)
        after = T.play(moves=6, limit=120)
        d = T.check()
        d.update({"drain_s": down, "down_total_s": total, "banner_during": banner,
                  "a_back_ms": ms_a, "b_back_ms": ms_b, "moves_after": after,
                  "a_events": [e[1] for e in T.events(T.a) if e[0] >= t0][:12]})
        if after < 3: d["problems"].append("the game did not go on")
        record("c6_restart_1v1", d)
    finally: T.close()
    # waiting friends table: the host waits, the server restarts, the friend joins
    T = Table(port)
    try:
        a, b = T.a, T.b
        H.set_name(a, T.ba, "Khalil"); H.set_name(b, T.bb, "Yasmine")
        H.go(a, T.ba, "/lobby", 1.0)
        T.room = json.loads(H.post(a, "/api/rooms/invite", "{target_score:31}"))["room_id"]
        H.go(a, T.ba, "/play/" + T.room, 2.0)
        sigterm_restart(srv)
        time.sleep(4)
        H.go(b, T.bb, "/lobby", 1.0)
        joined = json.loads(H.post(b, "/api/rooms/%s/join" % T.room))
        H.go(b, T.bb, "/play/" + T.room, 1.0)
        time.sleep(7)
        n = T.play(moves=4, limit=90)
        d = T.check(); d.update({"join": joined, "moves": n})
        if n < 3: d["problems"].append("the table did not start after the restart")
        record("c6_restart_waiting_friends_table", d)
    finally: T.close()
    # matchmaking queue: A waits in the queue, restart, B asks: they meet
    T = Table(port)
    try:
        a, b = T.a, T.b
        H.set_name(a, T.ba, "Khalil"); H.set_name(b, T.bb, "Yasmine")
        H.go(a, T.ba, "/lobby", 1.0)
        qa = json.loads(H.post(a, "/api/rooms/quickmatch"))
        room_a = qa.get("room_id")
        if room_a: H.go(a, T.ba, "/play/" + room_a, 2.0)
        sigterm_restart(srv)
        time.sleep(4)
        H.go(b, T.bb, "/lobby", 1.0)
        qb = json.loads(H.post(b, "/api/rooms/quickmatch"))
        H.go(b, T.bb, "/play/" + (qb.get("room_id") or ""), 1.0)
        time.sleep(7)
        T.room = qb.get("room_id")
        n = T.play(moves=4, limit=90)
        d = T.check(); d.update({"a_queued": qa, "b_got": qb, "same_room": room_a == qb.get("room_id"), "moves": n})
        if not d["same_room"]: d["problems"].append("B was not paired with A, who was in the queue")
        if n < 3: d["problems"].append("the game did not start")
        record("c6_restart_matchmaking_queue", d)
    finally: T.close()
    # 2v2 mid-game
    record("c6_restart_2v2", team_match(port, restart=srv))


# ── c7: database slow, then unreachable (Postgres) ─────────────────────────
def c7(_port):
    import pg8000.native
    from urllib.parse import urlparse
    u = urlparse(PG)
    adm = pg8000.native.Connection(u.username, host=u.hostname, port=u.port, password=u.password, database="postgres")
    adm.run("DROP DATABASE IF EXISTS chkchaos WITH (FORCE)"); adm.run("CREATE DATABASE chkchaos"); adm.close()
    dbp = H.Proxy(H.free_port(), u.port)
    port = H.free_port()
    srv = H.Server(port, extra_env={"DATABASE_URL": f"postgresql://{u.username}:{u.password}@127.0.0.1:{dbp.listen}/chkchaos",
                                    "CHKOBBA_TEST_HOOKS": "1"}).start()
    T = None
    try:
        T = Table(port).start(target=31)
        T.play(moves=3)
        phases = {}
        for name, setup, secs in (("slow_2s", lambda: dbp.set(lat_ms=2000), 30),
                                  ("unreachable_10s", lambda: (dbp.set(lat_ms=0), dbp.cut(), dbp.down(10)), 10),
                                  ("back", lambda: None, 15)):
            setup()
            t0 = time.time()
            n = T.play(moves=200, limit=secs)
            phases[name] = {"seconds": secs, "moves": n, "moves_per_min": round(n * 60 / (time.time() - t0), 1)}
        dbp.set(lat_ms=0)
        d = T.check()
        d["phases"] = phases
        for k, v in phases.items():
            if v["moves"] < 3: d["problems"].append(f"{k}: the game stalled ({v['moves']} moves)")
        log = open(srv.log, encoding="utf-8", errors="replace").read()
        d["server_log"] = {"save_retries": log.count("could not save room"), "behind_alert": log.count("seconds behind") + log.count("s behind"),
                           "caught_up": log.count("saving games caught up"), "tracebacks": log.count("Traceback")}
        record("c7_db_slow_then_down", d)
    finally:
        if T: T.close()
        srv.stop()


# ── c9: polling only ────────────────────────────────────────────────────────
def c9(port):
    T = Table(port, scripts=(POLLING,)).start(target=11)
    try:
        tr = [T.a.js(TRANSPORT), T.b.js(TRANSPORT)]
        d = full_match(T)
        d["transport"] = tr + [T.a.js(TRANSPORT), T.b.js(TRANSPORT)]
        if set(d["transport"]) != {"polling"}: d["problems"].append("not polling: %s" % d["transport"])
        record("c9_polling_only_full_match", d)
    finally: T.close()
    T = Table(port)
    T.pa.block_ws = T.pb.block_ws = True               # the network lets no WebSocket through
    try:
        T.start(target=11)
        tr = [T.a.js(TRANSPORT), T.b.js(TRANSPORT)]
        d = full_match(T)
        d["transport"] = tr
        d["fell_back"] = [T.a.js("sessionStorage.getItem('chk_transport')"), T.b.js("sessionStorage.getItem('chk_transport')")]
        if set(tr) != {"polling"}: d["problems"].append("not polling: %s" % tr)
        record("c9_websocket_blocked_full_match", d)
    finally: T.close()


# ── 2v2 (four pages, four networks) ─────────────────────────────────────────
MON = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "monitor.js"), encoding="utf-8").read()
# The team page keeps its table in a local variable: keep the one create() returns.
TT_HOOK = r"""(()=>{let v; Object.defineProperty(window,'ChkTeamTable',{configurable:true,
 get(){return v;}, set(x){ const c=x.create; x.create=function(o){ const t=c.call(this,o); window.__tt=t; return t; }; v=x; }});})()"""
TSTEP = r"""(()=>{
const vis=e=>!!e&&e.getClientRects().length>0&&getComputedStyle(e).display!=='none'&&getComputedStyle(e).visibility!=='hidden';
if(vis(document.getElementById('team-match-over'))) return 'over';
const nx=document.getElementById('team-next-round'); if(vis(nx)&&!nx.disabled){nx.click();return 'next';}
const o=document.querySelector('.capture-option'); if(vis(o)){o.click();return 'pick';}
const h=[...document.querySelectorAll('#hand-cards .hand-card.selectable')];
if(!h.length) return 'wait';
const t=[...document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)')].map(e=>(e.dataset.cardStr||'').slice(0,-1));
const x=h.find(e=>t.includes((e.dataset.cardStr||'').slice(0,-1)))||h[0]; x.click(); return 'tap';})()"""
TSTATE = r"""(()=>{const V=window.__tt&&window.__tt.view(); if(!V) return null;
return {table:[...document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)')].map(e=>e.dataset.cardStr).sort().join(','),
 v_table:(V.table_slots||[]).filter(Boolean).length, deck:V.deck, scores:(V.match_scores||[]).slice().sort().join(':'),
 busy:window.__tt.busy(), over:!!V.match_over, connected:!!(window.ChkConn&&ChkConn.state==='connected'),
 hand:(V.hand||[]).length}})()"""


def team_match(port, lat=0, loss=0.0, restart=None, limit=1500):
    names = ["Khalil", "Yasmine", "Mehdi", "Sarra"]
    W, P = [], []
    room = None
    try:
        for i, n in enumerate(names):
            p = H.Proxy(H.free_port(), port, lat_ms=lat, jitter_ms=lat // 10, loss=loss)
            c = H.browser("chrome", w=390, h=844, mobile=True)
            c.call("Page.addScriptToEvaluateOnNewDocument", source=MON)
            c.call("Page.addScriptToEvaluateOnNewDocument", source=TT_HOOK)
            base = f"http://127.0.0.1:{p.listen}"
            H.set_name(c, base, n)
            H.post(c, "/api/profile/locale", json.dumps({"locale": "fr"}))
            W.append((c, base)); P.append(p)
        c0, b0 = W[0]
        room = json.loads(H.post(c0, "/api/t/create", "{target_score:11}"))["room_id"]
        H.go(c0, b0, "/t/" + room, 1.0)
        for c, base in W[1:]:
            H.post(c, f"/api/t/{room}/join"); H.go(c, base, "/t/" + room, 1.0)
        time.sleep(2)
        H.post(c0, f"/api/t/{room}/start")
        time.sleep(8)
        moves, t0, restarted, after_restart = 0, time.time(), None, 0
        while time.time() - t0 < limit:
            over = False
            for c, _b in W:
                try: r = c.js(TSTEP)
                except Exception: r = None
                if r == "tap":
                    moves += 1; time.sleep(0.3); c.js(S.PICK)
                    if restarted: after_restart += 1
                if r == "over": over = True
            if over: break
            if restart and moves >= 6 and not restarted:
                restarted = sigterm_restart(restart)
                time.sleep(6)
            if restart and after_restart >= 8: break
            time.sleep(0.3)
        time.sleep(3)
        states = [c.js(TSTATE) for c, _b in W]
        probs = []
        if any(s is None for s in states): probs.append("a page has no state")
        else:
            for key in ("table", "deck", "scores"):
                if len({str(s[key]) for s in states}) > 1: probs.append(f"{key} differs between the pages")
            if not all(s["connected"] for s in states): probs.append("a page is not connected")
        if restart:
            if after_restart < 4: probs.append("the 2v2 did not go on after the restart")
        elif not all(s and s["over"] for s in states):
            probs.append("the match did not end on every page")
        errs = [l for c, _b in W for l in c.log if "favicon" not in l and "missed update" not in l]
        return {"moves": moves, "moves_after_restart": after_restart if restart else None,
                "restart": restarted, "states": states, "console": errs[-6:], "problems": probs}
    finally:
        H.cleanup(); H.PROCS.clear()


def main():
    srv = H.Server(PORT, extra_env={"CHKOBBA_TEST_HOOKS": "1"}).start()
    try:
        for n in NAMES:
            try:
                if n == "c6": c6(PORT, srv)
                else: globals()[n](PORT)
            except Exception as e:
                import traceback; traceback.print_exc()
                record(n, {"error": str(e)[:300]})
                H.cleanup(); H.PROCS.clear()
    finally:
        H.cleanup(); srv.stop()
    print(json.dumps({k: v["ok"] for k, v in RES.items()}, indent=1))


if __name__ == "__main__":
    main()
