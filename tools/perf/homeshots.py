"""Home page screenshots: new player, returning player, player with a running
game, and (phones) each bottom sheet open; with a few layout checks.

usage: python homeshots.py <port> <outdir> [sizes] [langs] [who]
  sizes: 390x844,375x667,1920x1080,1366x768   langs: ar-TN,fr,en
  who:   new,returning,running                (default all three)
Prints one JSON line per screenshot: {file, checks}. Needs CHKOBBA_TEST_HOOKS
(set here for the server it starts) to record the returning player's games.
"""
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness as H  # noqa: E402

PORT = int(sys.argv[1]); OUT = os.path.abspath(sys.argv[2]); os.makedirs(OUT, exist_ok=True)
SIZES = (sys.argv[3] if len(sys.argv) > 3 else "390x844,375x667,1920x1080,1366x768").split(",")
LANGS = (sys.argv[4] if len(sys.argv) > 4 else "ar-TN,fr,en").split(",")
WHO = (sys.argv[5] if len(sys.argv) > 5 else "new,returning,running").split(",")
BASE = f"http://127.0.0.1:{PORT}"

# A returning player: wins and losses, online and vs bots, two forfeits, a
# 2v2 with bots on both sides, and the three first goals reached.
GAMES = [
    dict(mode="1v1", category="online", opponents=["Yasmine"], bots=[False], my=11, opp=8, result="W", chk=1),
    dict(mode="solo", category="bot", opponents=["Sidi Daoued"], my=6, opp=11, result="L"),
    dict(mode="1v1", category="online", opponents=["Mehdi"], bots=[False], my=0, opp=0, result="W", forfeit=True),
    dict(mode="2v2", category="bot", opponents=["Salah", "Karim"], bots=[True, True], my=11, opp=4, result="W", haya=1),
    dict(mode="1v1", category="online", opponents=["Ines"], bots=[False], my=3, opp=5, result="L", left=True),
]

CHECKS = r"""(() => {
  const r = s => { const e = document.querySelector(s); if (!e) return null;
                   const b = e.getBoundingClientRect(); return b.width || b.height ? b : null; };
  const out = { scrollW: document.documentElement.scrollWidth, w: innerWidth, h: innerHeight,
                pageH: document.documentElement.scrollHeight };
  const btns = Array.from(document.querySelectorAll('.btn-play-card, #m-play-btn, .m-tile'))
    .map(e => e.getBoundingClientRect()).filter(b => b.width);
  if (btns.length) out.modesBottom = Math.round(Math.max.apply(null, btns.map(b => b.bottom)));
  const a = r('.home-lower > .panel:first-child'), b = r('.home-lower > .panel:last-child');
  if (a && b && Math.abs(a.top - b.top) < 2) out.lowerHeights = [Math.round(a.height), Math.round(b.height)];
  out.overflowX = out.scrollW > out.w + 1;
  return JSON.stringify(out);
})()"""


def seed(c):
    for g in GAMES:
        H.post(c, "/__test/finish_game", json.dumps(g))


def start_team(c):
    H.go(c, BASE, "/team", 1.0)
    c.js("document.querySelector('form[action$=\"/team/start\"]').submit()")
    time.sleep(4)


def main():
    srv = H.Server(PORT, extra_env={"CHKOBBA_TEST_HOOKS": "1"}).start()
    try:
        for lang in LANGS:
            for who in WHO:
                for size in SIZES:
                    w, h = (int(x) for x in size.split("x"))
                    phone = w <= 820
                    c = H.browser(w=w, h=h, mobile=phone)
                    H.set_name(c, BASE, "Khalil")
                    H.post(c, "/api/profile/locale", json.dumps({"locale": lang}))
                    if who != "new":
                        seed(c)
                        H.post(c, "/api/first_visit/dismiss")
                    if who == "running":
                        start_team(c)
                    H.go(c, BASE, "/", 1.5)
                    name = f"{lang}_{who}_{size}"
                    c.shot(os.path.join(OUT, name + ".png"))
                    print(json.dumps({"file": name, "checks": json.loads(c.js(CHECKS))}), flush=True)
                    if phone:
                        for tile in ("friends", "bots"):
                            if not c.js(f"!!document.querySelector('.m-tile[data-sheet=\"{tile}\"]')"):
                                continue
                            c.js(f"document.querySelector('.m-tile[data-sheet=\"{tile}\"]').click()")
                            time.sleep(0.6)
                            c.shot(os.path.join(OUT, f"{name}_sheet-{tile}.png"))
                            print(json.dumps({"file": f"{name}_sheet-{tile}", "checks": json.loads(c.js(CHECKS))}), flush=True)
                            c.js("document.querySelector('.m-sheet-close') && document.querySelector('.m-sheet:not([hidden]) .m-sheet-close').click()")
                            time.sleep(0.4)
                    c.close() if hasattr(c, "close") else None
                    H.cleanup(); H.PROCS.clear()
    finally:
        H.cleanup(); srv.stop(); os._exit(0)


if __name__ == "__main__":
    main()
