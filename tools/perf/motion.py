"""Card motion audit: plays each mode with motion.js injected and lists every
jump, pop, flicker, double, start/landing offset, covered or clipped flight.

usage: python motion.py <outdir> <port> <label> [modes] [configs]
  modes:   solo,botroom,online,online_ar,team,t2   (default all)
  configs: 390x844@1,390x844@4,1920x1080@1,1920x1080@4 (default all)
TURNS (env, default 14) = moves by the observed player per run; NORIG=1: no rigged scenes.
Writes <outdir>/<label>.motion.json.
"""
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
OUT = os.path.abspath(sys.argv[1]); os.makedirs(OUT, exist_ok=True)
PORT = int(sys.argv[2]); LABEL = sys.argv[3]
MODES = (sys.argv[4] if len(sys.argv) > 4 else "solo,botroom,online,online_ar,team,t2").split(",")
CONFIGS = (sys.argv[5] if len(sys.argv) > 5 else "390x844@1,390x844@4,1920x1080@1,1920x1080@4").split(",")
TURNS = int(os.environ.get("TURNS", "14"))
NORIG = os.environ.get("NORIG") == "1"          # plain play only (the test suite's check)
_argv = sys.argv
sys.argv = [_argv[0], os.path.join(HERE, "out"), str(PORT), "motion"]
import harness as H  # noqa: E402
import perf as P  # noqa: E402
sys.argv = _argv
BASE = f"http://127.0.0.1:{PORT}"
MOT = open(os.path.join(HERE, "motion.js"), encoding="utf-8").read()
PLAN = ["capture", "sum", "chkobba", "haya", None, None]


def page(cfg, lang=None):
    size, thr = cfg.split("@"); w, h = map(int, size.split("x"))
    c = H.browser("chrome", headless=True, w=w, h=h, mobile=w < 600)
    c.call("Page.addScriptToEvaluateOnNewDocument", source=MOT)
    c.thr = int(thr)
    return c


def throttle(*cs):
    for c in cs:
        c.call("Emulation.setCPUThrottlingRate", rate=c.thr)


def rig_one(c, room, seat, scene):
    if scene in ("chkobba", "haya"):
        mark(c, "rig")                    # the resync redraws everything: not a move
        r = P.rig(c, room, seat, scene)
        mark(c, "rig")
        return r
    tries = []
    if scene == "capture":
        for r in "5432A6":
            for s1, s2 in (("♠", "♥"), ("♣", "♦"), ("♥", "♣")):
                tries.append(([r + s1], [r + s2, "K♣", "J♦"]))
    elif scene == "sum":
        for hand, table in ((["7♠"], ["3♣", "4♥", "K♣"]), (["7♣"], ["2♠", "5♥", "K♠"]),
                            (["6♠"], ["2♣", "4♥", "J♣"]), (["K♠"], ["3♣", "7♥", "Q♣"])):
            tries.append((hand, table))
    for hand, table in tries:
        r = c.js("fetch('/__test/rig',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(%s)}).then(r=>r.json())"
                 % json.dumps({"room_id": room, "hands": {str(seat): hand}, "table": table}, ensure_ascii=False))
        if r and r.get("ok"):
            c.js("window.__mo&&window.__mo.mark('rig'); window.Game&&window.Game.socket&&window.Game.socket.emit('request_resync',{room_id:%s}); 1" % json.dumps(room))
            time.sleep(1.0)
            c.js("window.__want=%s; 1" % json.dumps(hand[0], ensure_ascii=False))
            return hand[0]
    return None


def mark(c, n):
    try: c.js("window.__mo&&window.__mo.mark(%s);1" % json.dumps(n))
    except Exception: pass


def drive(players, observed, rig=None, secs=240):
    """Everyone plays; the observed page gets rigged scenes on its turns."""
    turns, t0, k = 0, time.time(), 0
    while turns < TURNS and time.time() - t0 < secs:
        for c in players:
            if c is observed and rig and not NORIG and P.my_turn(c):
                scene = PLAN[k % len(PLAN)]; k += 1
                if scene: mark(c, "scene " + scene); rig(scene)
            r = c.js(P.STEP)
            if r == "over":
                return turns
            if r and r.startswith("tap"):
                if c is observed: turns += 1; mark(c, r)
                time.sleep(0.35); c.js(P.PICK)
        time.sleep(0.25)
    return turns


def collect(c):
    mo = json.loads(c.js("JSON.stringify(window.__mo||{})") or "{}")
    mm = c.js("JSON.stringify((window.ChkAnim&&window.ChkAnim.mismatches)||[])")
    mo["mismatches"] = json.loads(mm or "[]")
    return mo


def run(mode, cfg):
    if mode == "solo":
        c = page(cfg); H.set_name(c, BASE, "Khalil")
        H.go(c, BASE, "/", 1.5); throttle(c)
        c.js("document.getElementById('solo-form').submit()"); time.sleep(5)
        room = c.js("window.Game&&window.Game.roomId"); seat = c.js("(window.Game&&window.Game.mySeat)||0")
        turns = drive([c], c, lambda s: rig_one(c, room, seat, s))
        return c, turns
    if mode == "botroom":
        c = page(cfg); H.set_name(c, BASE, "Khalil")
        room = json.loads(H.post(c, "/api/rooms/create-bot", "{target_score:11}"))["room_id"]
        H.go(c, BASE, "/play/" + room, 2.0); throttle(c); time.sleep(3)
        # No rigs here: a rig leaves the bot's own state behind and the room stalls.
        return c, drive([c], c)
    if mode in ("online", "online_ar"):
        a, b = page(cfg), page(cfg)
        H.set_name(a, BASE, "Khalil"); H.set_name(b, BASE, "Yasmine")
        if mode == "online_ar":
            for x in (a, b): H.post(x, "/api/profile/locale", "{locale:'ar-TN'}")
        room = H.start_online(a, b, BASE)
        throttle(a, b); time.sleep(6)
        seat = a.js("(window.Game&&window.Game.mySeat)||0")
        turns = drive([a, b], a, lambda s: rig_one(a, room, seat, s))
        return a, turns
    if mode == "team":
        c = page(cfg); H.set_name(c, BASE, "Khalil")
        H.go(c, BASE, "/team", 2); throttle(c)
        c.js("document.querySelector('form[action$=\"/team/start\"]').submit()"); time.sleep(5)
        return c, drive([c], c)
    if mode == "t2":
        ps = [page(cfg) for _ in range(4)]
        for i, x in enumerate(ps): H.set_name(x, BASE, ["Khalil", "Yasmine", "Sami", "Ines"][i])
        H.go(ps[0], BASE, "/lobby", 0.5)
        room = json.loads(H.post(ps[0], "/api/t/create"))["room_id"]
        for x in ps[1:]:
            H.go(x, BASE, "/lobby", 0.3); H.post(x, "/api/t/%s/join" % room)
        H.post(ps[0], "/api/t/%s/start" % room)
        for x in ps: H.go(x, BASE, "/t/" + room, 1.0)
        throttle(*ps); time.sleep(4)
        return ps[0], drive(ps, ps[0])
    raise ValueError(mode)


def main():
    srv = H.Server(PORT, extra_env={"CHKOBBA_TEST_HOOKS": "1"}).start()
    path = os.path.join(OUT, LABEL + ".motion.json")
    results = json.load(open(path)) if os.path.exists(path) else {}
    try:
        for cfg in CONFIGS:
            for mode in MODES:
                key = f"{mode} {cfg}"
                print("==", key, flush=True)
                try:
                    obs, turns = run(mode, cfg)
                    time.sleep(2.5)
                    mo = collect(obs)
                    kinds = {}
                    for _t, k, _d in mo.get("issues", []): kinds[k] = kinds.get(k, 0) + 1
                    results[key] = {"turns": turns, "flights": mo.get("flights"), "frames": mo.get("frames"),
                                    "kinds": kinds, "issues": mo.get("issues", [])[:200],
                                    "events": mo.get("events", [])[-120:], "mismatches": mo.get("mismatches")}
                    print(json.dumps({"turns": turns, "flights": mo.get("flights"), "kinds": kinds}, ensure_ascii=False), flush=True)
                except Exception as exc:
                    import traceback; traceback.print_exc()
                    results[key] = {"error": str(exc)}
                finally:
                    H.cleanup(); H.PROCS.clear()
                json.dump(results, open(path, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    finally:
        H.cleanup(); srv.stop(); os._exit(0)


if __name__ == "__main__":
    main()
