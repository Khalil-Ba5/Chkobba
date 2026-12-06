"""Record short clips at 390x844: a capture, a Chkobba, the 7aya, a reconnect.

usage: python rec.py <port> <outdir> [solo|reconnect]
Frames are saved as JPEG + timing JSON per clip; gif.py turns them into GIFs.
"""
import base64, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
port = int(sys.argv[1]); OUTD = os.path.abspath(sys.argv[2]); os.makedirs(OUTD, exist_ok=True)
WHICH = sys.argv[3] if len(sys.argv) > 3 else "solo,reconnect"
sys.argv = [sys.argv[0], os.path.join(os.path.dirname(os.path.abspath(__file__)), "out"), str(port), "rec"]
import harness as H
import perf as P
BASE = f"http://127.0.0.1:{port}"


def record(c, name, secs, action):
    """Screencast for secs while action() runs; frames -> OUTD/name/."""
    d = os.path.join(OUTD, name); os.makedirs(d, exist_ok=True)
    for f in os.listdir(d): os.remove(os.path.join(d, f))
    c.events.clear()
    c.call("Page.startScreencast", format="jpeg", quality=80, maxWidth=390, maxHeight=844, everyNthFrame=1)
    frames = []
    t_end = time.time() + secs; acted = False
    while time.time() < t_end:
        if not acted and time.time() > t_end - secs + 0.4:
            action(); acted = True
        c.pump(0.03)
        evs = [m for m in c.events if m.get("method") == "Page.screencastFrame"]
        c.events.clear()
        for m in evs:
            p = m["params"]
            fn = os.path.join(d, f"{len(frames):04d}.jpg")
            open(fn, "wb").write(base64.b64decode(p["data"]))
            frames.append([fn, p["metadata"].get("timestamp", time.time())])
            c.call("Page.screencastFrameAck", sessionId=p["sessionId"])
    c.call("Page.stopScreencast")
    json.dump(frames, open(os.path.join(d, "frames.json"), "w"))
    print(name, len(frames), "frames", flush=True)


def rig_capture(c, room, seat):
    """A plain capture: one table card of the same rank, others stay."""
    for r in ["5", "4", "3", "6", "2", "A"]:
        for s1, s2 in (("♠", "♥"), ("♣", "♦"), ("♥", "♣")):
            for others in (["K♣", "J♦"], ["K♠", "Q♦"], ["J♣", "Q♥"]):
                body = {"room_id": room, "hands": {str(seat): [r + s1]}, "table": [r + s2] + others}
                res = c.js("fetch('/__test/rig',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(%s)}).then(r=>r.json())"
                           % json.dumps(body, ensure_ascii=False))
                if res and res.get("ok"):
                    c.js("window.Game.socket.emit('request_resync',{room_id:%s});1" % json.dumps(room))
                    time.sleep(1.0); c.js("window.__want=%s;1" % json.dumps(r + s1, ensure_ascii=False))
                    return r + s1
    return None


def wait_my_turn(c, secs=30):
    end = time.time() + secs
    while time.time() < end:
        if P.my_turn(c): return True
        c.js(P.STEP.replace("x.click(); return 'tap:'", "return 'can:'"))
        time.sleep(0.25)
    return False


def tap(c):
    r = c.js(P.STEP)
    if r and r.startswith("tap"):
        time.sleep(0.3); c.js(P.PICK)


def solo_clips():
    c = H.browser("chrome", headless=True, w=390, h=844, mobile=True)
    H.set_name(c, BASE, "Khalil")      # or the first-visit name dialog covers the table
    H.go(c, BASE, "/lobby", 1.0); H.go(c, BASE, "/", 1.5)
    c.js("document.getElementById('solo-form').submit()"); time.sleep(5)
    room = c.js("window.Game.roomId"); seat = c.js("window.Game.mySeat||0")
    for name, rig in (("capture", lambda: rig_capture(c, room, seat)),
                      ("chkobba", lambda: P.rig(c, room, seat, "chkobba")),
                      ("7aya", lambda: P.rig(c, room, seat, "haya"))):
        if not wait_my_turn(c): print("no turn for", name); continue
        if not rig(): print("rig failed", name); continue
        time.sleep(0.8)
        record(c, name, 4.2, lambda: tap(c))
        time.sleep(2.5)
    H.cleanup(); H.PROCS.clear()


def reconnect_clip():
    pa = H.Proxy(H.free_port(), port); pb = H.Proxy(H.free_port(), port)
    ba, bb = f"http://127.0.0.1:{pa.listen}", f"http://127.0.0.1:{pb.listen}"
    a = H.browser("chrome", w=390, h=844, mobile=True); b = H.browser("chrome", w=390, h=844, mobile=True)
    H.set_name(a, ba, "Khalil"); H.set_name(b, bb, "Yasmine")
    H.go(a, ba, "/lobby", 1.0)
    room = json.loads(H.post(a, "/api/rooms/invite", "{target_score:31}"))["room_id"]
    H.go(a, ba, "/play/" + room, 1.5)
    H.go(b, bb, "/lobby", 1.0); H.post(b, "/api/rooms/%s/join" % room); H.go(b, bb, "/play/" + room, 1.0)
    time.sleep(7)
    for _ in range(4):        # a few moves so the table has cards
        for x in (a, b):
            r = x.js(P.STEP)
            if r and r.startswith("tap"): time.sleep(0.3); x.js(P.PICK); time.sleep(1.5)
    time.sleep(2)
    # B (the opponent) is filmed: A's link dies for 12 s, then comes back.
    record(b, "reconnect_opponent_view", 17, lambda: pa.down(12))
    time.sleep(2)
    record(a, "reconnect_player_view", 17, lambda: pa.down(12))
    H.cleanup(); H.PROCS.clear()


srv = H.Server(port, extra_env={"CHKOBBA_TEST_HOOKS": "1"}).start()
try:
    if "solo" in WHICH: solo_clips()
    if "reconnect" in WHICH: reconnect_clip()
finally:
    H.cleanup(); srv.stop(); os._exit(0)
