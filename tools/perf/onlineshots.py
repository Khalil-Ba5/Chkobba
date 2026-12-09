"""Play-online screenshots: the phone home (Play online and its "11-point game"
line), the friends sheet and the bots sheet (the target choice in the sheet).

usage: python onlineshots.py <port> <outdir> [sizes] [langs] [scenes]
  sizes: 390x844   langs: fr,ar-TN   scenes: home,friends,bots
The bots sheet shows a remembered choice (21, saved through /api/prefs).
Prints one JSON line per screenshot, with checks: the Play online label on
one line, no sideways scroll, and the pressed target in the open sheet.
"""
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness as H  # noqa: E402

PORT = int(sys.argv[1]); OUT = os.path.abspath(sys.argv[2]); os.makedirs(OUT, exist_ok=True)
SIZES = (sys.argv[3] if len(sys.argv) > 3 else "390x844").split(",")
LANGS = (sys.argv[4] if len(sys.argv) > 4 else "fr,ar-TN").split(",")
SCENES = (sys.argv[5] if len(sys.argv) > 5 else "home,friends,bots").split(",")
BASE = f"http://127.0.0.1:{PORT}"
ENV = {"CHKOBBA_TEST_HOOKS": "1", "CHKOBBA_RATE_LIMITS": "0"}

CHECKS = r"""(() => {
  const out = { overflowX: document.documentElement.scrollWidth > innerWidth + 1, dir: document.documentElement.dir || 'ltr' };
  const s = document.querySelector('#m-play-btn span');
  if (s && s.offsetParent) {
    const lh = parseFloat(getComputedStyle(s).lineHeight) || parseFloat(getComputedStyle(s).fontSize) * 1.3;
    out.playLabel = s.textContent; out.playOneLine = s.getBoundingClientRect().height < lh * 1.5;
    const b = document.getElementById('m-play-btn').getBoundingClientRect();
    out.playFits = s.getBoundingClientRect().width <= b.width;
  }
  const t = document.getElementById('m-play-target');
  if (t && t.offsetParent) out.target = t.textContent;
  const on = document.querySelector('.play-card.sheet-on');
  if (on) {
    const p = on.querySelector('[data-seg="target"] [aria-pressed="true"]');
    out.sheetTarget = p && p.offsetParent ? p.textContent : null;
    const btn = on.querySelector('.btn-play-card').getBoundingClientRect();
    out.buttonInView = btn.bottom <= innerHeight;
  }
  return JSON.stringify(out);
})()"""


def scene(name, lang, w, h):
    c = H.browser(w=w, h=h, mobile=w <= 820)
    H.set_name(c, BASE, "Khalil")
    H.post(c, "/api/profile/locale", json.dumps({"locale": lang}))
    H.post(c, "/__test/finish_game", json.dumps({"result": "W", "my": 11, "opp": 7, "opponents": ["Sahbi"]}))
    H.post(c, "/api/first_visit/dismiss")
    H.post(c, "/api/prefs", json.dumps({"key": "bots_target", "value": "21"}))
    H.go(c, BASE, "/", 1.5)
    if name in ("friends", "bots"):
        c.js(f"document.querySelector('.m-tile[data-sheet=\"{name}\"]').click()")
        time.sleep(0.8)
    elif name != "home":
        raise SystemExit(f"unknown scene {name}")
    return c


def main():
    srv = H.Server(PORT, extra_env=ENV).start()
    try:
        for lang in LANGS:
            for name in SCENES:
                for size in SIZES:
                    w, h = (int(x) for x in size.split("x"))
                    c = scene(name, lang, w, h)
                    f = f"{name}_{lang}_{size}"
                    c.shot(os.path.join(OUT, f + ".png"))
                    print(json.dumps({"file": f, "checks": json.loads(c.js(CHECKS)), "log": c.log[-3:]},
                                     ensure_ascii=False), flush=True)
                    H.cleanup(); H.PROCS.clear()
    except BaseException:
        import traceback
        traceback.print_exc()
        sys.stdout.flush(); sys.stderr.flush()
    finally:
        H.cleanup(); srv.stop(); os._exit(0)


if __name__ == "__main__":
    main()
