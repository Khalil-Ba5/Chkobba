"""Phone home, tab bar and goals screenshots (REPORT.md "Mobile home").

    venv/Scripts/python tools/perf/mobile_home_shots.py <outdir> [sizes] [langs] [scenes]

Scenes: home_new (first visit), home_empty (no open table), home (with open
tables), tables, goals, profile. Each is the first screen at phone size
(<name>.webp); the home ones also the whole page (<name>_full.webp). Prints
per shot: horizontal overflow, the tab bar, and whether the Play button and
the two tiles are above it.
"""
import base64, io, json, os, sys, time

sys.path.insert(0, os.path.dirname(__file__))
import harness as H  # noqa: E402
from PIL import Image  # noqa: E402

OUT = sys.argv[1]
SIZES = (sys.argv[2] if len(sys.argv) > 2 else "390x844,375x667").split(",")
LANGS = (sys.argv[3] if len(sys.argv) > 3 else "fr,ar-TN").split(",")
SCENES = (sys.argv[4] if len(sys.argv) > 4 else "home_new,home_empty,home,tables,goals").split(",")
GAMES = [dict(mode="solo", category="bot", opponents=["Sidi Daoued"], my=11, opp=7, result="W")]
HOSTS = [("Yasmine", "/api/rooms/public"), ("Mehdi", "/api/t/public")]
PROBE = r"""(() => {
  const vis = e => !!e && e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const bar = document.querySelector('.tabbar'), top = vis(bar) ? bar.getBoundingClientRect().top : innerHeight;
  const low = [...document.querySelectorAll('#m-play-btn, .m-tile')].filter(vis).filter(e => e.getBoundingClientRect().bottom > top + 1).length;
  const t = document.getElementById('m-tables');
  return {overflowX: document.documentElement.scrollWidth > innerWidth + 1, tabbar: vis(bar), hiddenByBar: low,
          tables: t && vis(t) ? t.dataset.state : null, pageH: document.documentElement.scrollHeight};
})()"""


def shot(c, path):
    im = Image.open(io.BytesIO(base64.b64decode(c.call("Page.captureScreenshot")["data"]))).convert("RGB")
    im.save(path, "WEBP", quality=72, method=6)


def close_rewards(c):
    for _ in range(8):
        if not c.js("!!document.querySelector('.reward-moment')"):
            return
        c.js("document.querySelectorAll('.reward-moment').forEach(e => e.click())"); time.sleep(0.5)


def main():
    os.makedirs(OUT, exist_ok=True)
    srv = H.Server(H.free_port(), extra_env={"CHKOBBA_TEST_HOOKS": "1", "CHKOBBA_RATE_LIMITS": "0"}).start()
    base = f"http://127.0.0.1:{srv.port}"
    bad = 0
    try:
        hosts = []
        # Empty state first, then the hosts open their tables.
        order = sorted(SCENES, key=lambda s: s in ("home", "tables"))
        for scene in order:
            if scene in ("home", "tables") and not hosts:
                for name, url in HOSTS:
                    h = H.browser(w=400, h=700)
                    H.set_name(h, base, name)
                    room = json.loads(H.post(h, url))["room_id"]
                    H.go(h, base, ("/t/" if "/api/t/" in url else "/play/") + room, 1.5)   # stays at its table
                    hosts.append(h)
            for lang in LANGS:
                for size in SIZES:
                    w, h = (int(x) for x in size.split("x"))
                    c = H.browser(w=w, h=h, mobile=True)
                    c.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=2, mobile=True)
                    H.set_name(c, base, "Khalil")
                    H.post(c, "/api/profile/locale", json.dumps({"locale": lang}))
                    if scene != "home_new":
                        for g in GAMES:
                            H.post(c, "/__test/finish_game", json.dumps(g))
                        H.post(c, "/api/first_visit/dismiss")
                    path = {"tables": "/lobby", "goals": "/goals", "profile": "/profile"}.get(scene, "/")
                    H.go(c, base, path, 2.0)
                    time.sleep(1.0)
                    close_rewards(c)
                    info = c.js(PROBE)
                    name = f"{scene}_{lang}_{size}"
                    shot(c, os.path.join(OUT, name + ".webp"))
                    if scene.startswith("home"):
                        c.call("Emulation.setDeviceMetricsOverride", width=w, height=info["pageH"], deviceScaleFactor=2, mobile=True)
                        time.sleep(0.8)
                        shot(c, os.path.join(OUT, name + "_full.webp"))
                    ok = not info["overflowX"] and (scene == "home_new" or not info["hiddenByBar"])
                    bad += (not ok)
                    print(("OK   " if ok else "FAIL ") + f"{name}: {info}", flush=True)
                    c.proc.kill()
    finally:
        H.cleanup(); srv.stop(); sys.stdout.flush(); os._exit(1 if bad else 0)


if __name__ == "__main__":
    main()
