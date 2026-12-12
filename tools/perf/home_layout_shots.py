"""Full-page screenshots of the home at wide sizes (REPORT.md "Home layout fix").

    venv/Scripts/python tools/perf/home_layout_shots.py <outdir> [sizes] [langs]

First visit and returning player (3 games, so the save card shows), whole
page; also prints, per shot, the mode cards' rows (to prove: 3 across or 1
per row, never 2 + 1) and the title's top/bottom (always on the first screen).
"""
import base64, io, json, os, sys, time

sys.path.insert(0, os.path.dirname(__file__))
import harness as H  # noqa: E402
from PIL import Image  # noqa: E402

OUT = sys.argv[1]
SIZES = (sys.argv[2] if len(sys.argv) > 2 else "1280x800,1536x864,1920x1080").split(",")
LANGS = (sys.argv[3] if len(sys.argv) > 3 else "fr,ar-TN").split(",")
GAMES = [
    dict(mode="1v1", category="online", opponents=["Yasmine"], bots=[False], my=11, opp=8, result="W", chk=1),
    dict(mode="solo", category="bot", opponents=["Sidi Daoued"], my=6, opp=11, result="L"),
    dict(mode="2v2", category="bot", opponents=["Salah", "Karim"], bots=[True, True], my=11, opp=4, result="W", haya=1),
    dict(mode="1v1", category="online", opponents=["Ines"], bots=[False], my=11, opp=5, result="W", chk=2),
]
PROBE = r"""(() => {
  const rows = {}; document.querySelectorAll('.play-modes > .play-card').forEach(e => { const t = Math.round(e.getBoundingClientRect().top + scrollY); (rows[t] = rows[t] || []).push(Math.round(e.getBoundingClientRect().width)); });
  const h = document.querySelector('.home-title').getBoundingClientRect();
  const art = document.querySelector('.home-art');
  const lower = document.querySelector('.home-lower').getBoundingClientRect();
  return {rows: Object.values(rows).map(r => r.length), title: [Math.round(h.top), Math.round(h.bottom)], vh: innerHeight,
          overflowX: document.documentElement.scrollWidth > innerWidth + 1, pageH: document.documentElement.scrollHeight,
          lower: [Math.round(lower.left), Math.round(lower.right), Math.round(lower.top + scrollY)]};
})()"""


def main():
    os.makedirs(OUT, exist_ok=True)
    srv = H.Server(H.free_port(), extra_env={"CHKOBBA_TEST_HOOKS": "1", "CHKOBBA_RATE_LIMITS": "0"}).start()
    base = f"http://127.0.0.1:{srv.port}"
    bad = 0
    try:
        for lang in LANGS:
            for state in ("new", "ret"):
                for size in SIZES:
                    w, h = (int(x) for x in size.split("x"))
                    c = H.browser(w=w, h=h)
                    H.set_name(c, base, "Khalil")
                    H.post(c, "/api/profile/locale", json.dumps({"locale": lang}))
                    if state == "ret":
                        for g in GAMES:
                            H.post(c, "/__test/finish_game", json.dumps(g))
                    H.post(c, "/api/first_visit/dismiss") if state == "ret" else None
                    H.go(c, base, "/", 2.0)
                    time.sleep(1.0)
                    for _ in range(8):      # a reward the seeded games earned: closed, as a player would
                        if not c.js("!!document.querySelector('.reward-moment')"):
                            break
                        c.js("document.querySelectorAll('.reward-moment').forEach(e => e.click())"); time.sleep(0.5)
                    info = c.js(PROBE)
                    ph = info["pageH"]
                    c.call("Emulation.setDeviceMetricsOverride", width=w, height=ph, deviceScaleFactor=1, mobile=False)
                    time.sleep(0.8)
                    im = Image.open(io.BytesIO(base64.b64decode(c.call("Page.captureScreenshot")["data"]))).convert("RGB")
                    name = f"home_{state}_{lang}_{w}.webp"
                    im.save(os.path.join(OUT, name), "WEBP", quality=70, method=6)
                    ok = info["rows"] in ([3], [1, 1, 1]) and info["title"][1] <= h and not info["overflowX"]
                    bad += (not ok)
                    print(("OK   " if ok else "FAIL ") + f"{name}: cards per row {info['rows']}, title y {info['title']} of {h}, page {ph}px, lower row x {info['lower'][:2]}", flush=True)
                    c.proc.kill()
    finally:
        H.cleanup(); srv.stop(); sys.stdout.flush(); os._exit(1 if bad else 0)


if __name__ == "__main__":
    main()
