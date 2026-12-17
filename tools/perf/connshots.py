"""Screenshots (connection hardening, part 4): the connection dot in its three
states and the reconnect banner, 390x844, fr, in a real online 1v1.

usage: python connshots.py
Writes docs/media/connection/: dot_connected.png, dot_reconnecting.png,
dot_offline.png (the score bar with the dot, 2x), banner_reconnecting.png
and banner_offline.png (the whole screen). States come from real conditions:
the page's network dies (reconnecting), the browser goes offline (offline).
"""
import base64, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness as H  # noqa: E402

DIR = os.path.join(H.PROJECT, "docs", "media", "connection")
STATE = "JSON.stringify({conn: window.ChkConn&&ChkConn.state, dot: (document.querySelector('#conn-dot')||{}).className||null})"
RECT = """(()=>{const d=document.querySelector('#conn-dot');if(!d)return null;
const bar=d.closest('header,.score-bar,.table-hud,.top-bar,#hud')||d.parentElement;const r=bar.getBoundingClientRect(),q=d.getBoundingClientRect();
return {x:0,y:Math.max(0,Math.min(r.top,q.top-24)),width:innerWidth,height:Math.max(r.height,q.height+48)}})()"""


def shot(c, name, clip=None):
    kw = {"format": "png"}
    if clip:
        kw["clip"] = dict(clip, scale=2)
    data = c.call("Page.captureScreenshot", **kw)["data"]
    open(os.path.join(DIR, name), "wb").write(base64.b64decode(data))


def wait_state(c, want, secs=20):
    end = time.time() + secs
    while time.time() < end:
        s = json.loads(c.js(STATE))
        if s["conn"] == want:
            return s
        time.sleep(0.2)
    return json.loads(c.js(STATE))


def main():
    os.makedirs(DIR, exist_ok=True)
    port = H.free_port()
    srv = H.Server(port, extra_env={"CHKOBBA_TEST_HOOKS": "1"}).start()
    pa, pb = H.Proxy(H.free_port(), port), H.Proxy(H.free_port(), port)
    ba, bb = f"http://127.0.0.1:{pa.listen}", f"http://127.0.0.1:{pb.listen}"
    out = {}
    try:
        a = H.browser(w=390, h=844, mobile=True)
        b = H.browser(w=390, h=844, mobile=True)
        H.set_name(a, ba, "Khalil"); H.set_name(b, bb, "Yasmine")
        for c in (a, b):
            H.post(c, "/api/profile/locale", json.dumps({"locale": "fr"}))
        H.go(a, ba, "/lobby", 1.0)
        room = json.loads(H.post(a, "/api/rooms/invite", "{target_score:11}"))["room_id"]
        H.go(a, ba, "/play/" + room, 1.5)
        H.go(b, bb, "/lobby", 1.0)
        H.post(b, "/api/rooms/%s/join" % room)
        H.go(b, bb, "/play/" + room, 1.0)
        time.sleep(6)
        for c in (a, b):
            c.js("(function(){var k=document.getElementById('cut-keep-btn'); if(k && k.offsetParent) k.click();})()")
        time.sleep(7)                                     # the deal settles
        clip = a.js(RECT)
        out["connected"] = wait_state(a, "connected")
        shot(a, "dot_connected.png", clip)
        # The network dies: the page tries again (orange dot, "Reconnexion…").
        pa.cut(); pa.down(120)
        out["reconnecting"] = wait_state(a, "reconnecting")
        time.sleep(2.5)                                   # the banner shows after a short grace
        shot(a, "dot_reconnecting.png", clip)
        shot(a, "banner_reconnecting.png")
        # The phone is offline (airplane mode): red dot, "Pas de connexion".
        a.call("Network.enable")
        a.call("Network.emulateNetworkConditions", offline=True, latency=0, downloadThroughput=-1, uploadThroughput=-1)
        a.js("window.dispatchEvent(new Event('offline'));1")
        out["offline"] = wait_state(a, "offline")
        time.sleep(1.0)
        shot(a, "dot_offline.png", clip)
        shot(a, "banner_offline.png")
        out["banner_text"] = a.js("(document.getElementById('conn-banner')||{}).innerText||''")
        out["console"] = a.log[-5:]
    finally:
        H.cleanup(); srv.stop()
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
