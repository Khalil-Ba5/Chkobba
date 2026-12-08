"""Before/after clips of the card-motion fixes, at 390x844, cropped to the part that moves.

usage: python cmrec.py <port> <label> [scenes]
  scenes: m1_opp_backs, m2_hand_reflow, m6_cut_card, d2_ten_cards, m8_timeout (default all)
Frames go to tools/perf/out/cmrec/<label>/<scene>/, GIFs to docs/media/card-motion/<scene>-<label>.gif
(20 fps so a two-frame snap still shows; 48 colours; kept small for the repository).
"""
import base64, io, json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
PORT = int(sys.argv[1]); LABEL = sys.argv[2]
SCENES = (sys.argv[3] if len(sys.argv) > 3 else "m1_opp_backs,m2_hand_reflow,m6_cut_card,d2_ten_cards,m8_timeout").split(",")
_argv = sys.argv
sys.argv = [_argv[0], os.path.join(HERE, "out"), str(PORT), "cmrec"]
import harness as H  # noqa: E402
import perf as P  # noqa: E402
from PIL import Image  # noqa: E402
sys.argv = _argv
BASE = f"http://127.0.0.1:{PORT}"
ROOT = os.path.dirname(os.path.dirname(HERE))
FR = os.path.join(HERE, "out", "cmrec", LABEL)
GIFS = os.path.join(ROOT, "docs", "media", "card-motion")


def rect(c, sel, pad=(0, 0, 0, 0)):
    r = c.js("JSON.stringify((e=>{if(!e)return null;const b=e.getBoundingClientRect();return [b.left,b.top,b.right,b.bottom]})(document.querySelector(%s)))" % json.dumps(sel))
    r = json.loads(r or "null")
    if not r: return None
    return [max(0, r[0] - pad[0]), max(0, r[1] - pad[1]), min(390, r[2] + pad[2]), min(844, r[3] + pad[3])]


def record(c, secs, action=None, until=None):
    """Screencast for secs (or until until() is true, then 1.2 s more); action() runs at 0.3 s."""
    c.events.clear()
    c.call("Page.startScreencast", format="jpeg", quality=85, maxWidth=390, maxHeight=844, everyNthFrame=1)
    frames, t0, acted, stop = [], time.time(), action is None, None
    while True:
        now = time.time()
        if not acted and now - t0 > 0.3: action(); acted = True
        if stop is None and until and until(): stop = now + 1.2
        if (stop and now > stop) or now - t0 > secs: break
        c.pump(0.02)
        evs = [m for m in c.events if m.get("method") == "Page.screencastFrame"]
        c.events.clear()
        for m in evs:
            p = m["params"]
            frames.append((base64.b64decode(p["data"]), p["metadata"].get("timestamp", time.time())))
            c.call("Page.screencastFrameAck", sessionId=p["sessionId"])
    c.call("Page.stopScreencast")
    return frames


def gif(name, frames, box, fps=20, scale=1.0, hold=900):
    d = os.path.join(FR, name); os.makedirs(d, exist_ok=True)
    os.makedirs(GIFS, exist_ok=True)
    if not frames: print(name, "no frames", flush=True); return
    pick, nxt = [], frames[0][1]
    for i, (data, ts) in enumerate(frames):
        if ts + 1e-6 < nxt and i != len(frames) - 1: continue
        pick.append((data, ts)); nxt = ts + 1.0 / fps
    rgb = []
    for i, (data, ts) in enumerate(pick):
        im = Image.open(io.BytesIO(data)).convert("RGB")
        sx = im.width / 390.0
        im = im.crop(tuple(int(v * sx) for v in box))
        if scale != 1.0: im = im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)
        im.save(os.path.join(d, f"{i:04d}.jpg"), quality=85)
        rgb.append(im)
    pal = rgb[len(rgb) // 2].quantize(colors=48, method=Image.Quantize.MEDIANCUT)
    imgs = [x.quantize(palette=pal, dither=Image.Dither.NONE) for x in rgb]
    durs = []
    for i, (_, ts) in enumerate(pick):
        end = pick[i + 1][1] if i + 1 < len(pick) else ts
        durs.append(max(20, int(round((end - ts) * 1000))))
    durs[-1] = hold
    path = os.path.join(GIFS, f"{name}-{LABEL}.gif")
    imgs[0].save(path, save_all=True, append_images=imgs[1:], duration=durs, loop=0, optimize=True)
    print(name, len(imgs), "frames", round(os.path.getsize(path) / 1024), "KB", flush=True)


def rig(c, room, seat, hand, table):
    r = c.js("fetch('/__test/rig',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(%s)}).then(r=>r.json())"
             % json.dumps({"room_id": room, "hands": {str(seat): hand}, "table": table}, ensure_ascii=False))
    if r and r.get("ok"):
        c.js("window.Game.socket.emit('request_resync',{room_id:%s});1" % json.dumps(room)); time.sleep(1.5)
        return True
    return False


def bot_room(keep_cut=True):
    c = H.browser(w=390, h=844, mobile=True); H.set_name(c, BASE, "Khalil")
    room = json.loads(H.post(c, "/api/rooms/create-bot", "{target_score:11}"))["room_id"]
    H.go(c, BASE, "/play/" + room, 2.0); time.sleep(2)
    return c, room, c.js("(window.Game&&window.Game.mySeat)||0")


def to_my_turn(c, secs=30):
    end = time.time() + secs
    while time.time() < end:
        if P.my_turn(c): time.sleep(0.8); return True
        r = c.js(P.STEP.replace("x.click(); return 'tap:'", "return 'can:'"))
        if r and r.startswith("can:"): time.sleep(0.8); return True
        time.sleep(0.3)
    return False


def tap_js():
    return P.STEP


def scene(name):
    if name == "m1_opp_backs":           # the opponent plays: its other backs move up
        c, room, seat = bot_room(); to_my_turn(c)
        box = rect(c, ".opp-zone", (0, 10, 0, 10))
        c.js(P.STEP)                       # my move; the bot answers
        fr = record(c, 4.5)
        gif(name, fr, box)
    elif name == "m2_hand_reflow":        # a card leaves my hand: the others slide over
        c, room, seat = bot_room(); to_my_turn(c)
        rig(c, room, seat, ["3♠", "K♥", "5♦"], ["3♥", "J♣", "Q♦"]); to_my_turn(c)
        c.js("window.__want='3♠';1")
        box = rect(c, ".player-zone", (0, 40, 0, 6))
        fr = record(c, 3.2, lambda: c.js(P.STEP))
        gif(name, fr, box)
    elif name == "m6_cut_card":           # the opening deal when I keep the cut card
        for _ in range(8):
            c, room, seat = bot_room()
            end = time.time() + 6
            while time.time() < end and not c.js("!!(e=>e&&e.getClientRects().length)(document.getElementById('cut-keep-btn'))"):
                time.sleep(0.2)
            if c.js("!!(e=>e&&e.getClientRects().length)(document.getElementById('cut-keep-btn'))"):
                fr = record(c, 4.5, lambda: c.js("document.getElementById('cut-keep-btn').click();1"))
                gif(name, fr, [0, 150, 390, 844], fps=15, scale=0.6)
                return
            H.cleanup(); H.PROCS.clear()
        print(name, "I never cut", flush=True)
    elif name == "d2_ten_cards":          # ten cards on the table at 390 px
        c, room, seat = bot_room(); to_my_turn(c)
        rig(c, room, seat, ["6♠", "J♣", "7♠"], ["A♣", "2♥", "3♦", "4♣", "5♥", "Q♣", "K♦", "J♥", "7♦", "A♥"])
        time.sleep(1.0)
        box = rect(c, ".felt", (2, 2, 2, 2))
        gif(name, record(c, 0.6), box, fps=2, hold=3000)
    elif name == "m8_timeout":            # my time runs out: the server plays my card
        a = H.browser(w=390, h=844, mobile=True); b = H.browser(w=390, h=844, mobile=True)
        H.set_name(a, BASE, "Khalil"); H.set_name(b, BASE, "Yasmine")
        H.start_online(a, b, BASE); time.sleep(6)
        for _ in range(60):                # b plays; a waits for its own turn
            if P.my_turn(a): break
            r = b.js(P.STEP)
            if r and r.startswith("tap"): time.sleep(0.35); b.js(P.PICK)
            time.sleep(0.4)
        box = [0, 230, 390, 844]
        if os.environ.get("M8CAP"):       # the timer plays a capture
            room = a.js("window.Game&&window.Game.roomId") or a.js("(window._gameEngine&&window._gameEngine.getState&&window._gameEngine.getState()||{}).room_id")
            seat = a.js("(window.Game&&window.Game.mySeat)||0")
            for r in "5432A6":
                if rig(a, room, seat, [r + "♠", "K♥"], [r + "♥", "J♣", "Q♦"]): break
            time.sleep(0.5)
        while a.js("(document.querySelector('.turn-num')||{}).textContent") not in ("1", "0"):
            time.sleep(0.05)
        hand0 = a.js("document.querySelectorAll('#hand-cards .hand-card').length")
        fr = record(a, 7, until=lambda: a.js("document.querySelectorAll('#hand-cards .hand-card').length") != hand0)
        gif(name, fr, box, fps=20, scale=0.7)


def main():
    srv = H.Server(PORT, extra_env={"CHKOBBA_TEST_HOOKS": "1", "TURN_SECONDS": "4"}).start()
    try:
        for s in SCENES:
            try: scene(s)
            except Exception:
                import traceback; traceback.print_exc()
            finally:
                H.cleanup(); H.PROCS.clear()
    finally:
        H.cleanup(); srv.stop(); os._exit(0)


if __name__ == "__main__":
    main()
