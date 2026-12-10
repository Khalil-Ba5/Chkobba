"""Save-prompt screenshots: the save card on the results screen (a solo game
won with a Chkobba), the home card's loss reminder (10 games), and the
profile's "Not saved" status with the top bar's dot, and the save sheet
itself (scene "sheet": the profile's save button, with the four benefits).

usage: python saveshots.py <port> <outdir> [sizes] [langs] [scenes]
  sizes: 390x844   langs: fr,ar-TN   scenes: results,reminder,profile,sheet
The server has fake Google / Facebook keys (the buttons show; no sign-in is
made) and CHKOBBA_TEST_HOOKS. Prints one JSON line per screenshot.
"""
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness as H  # noqa: E402

PORT = int(sys.argv[1]); OUT = os.path.abspath(sys.argv[2]); os.makedirs(OUT, exist_ok=True)
SIZES = (sys.argv[3] if len(sys.argv) > 3 else "390x844").split(",")
LANGS = (sys.argv[4] if len(sys.argv) > 4 else "fr,ar-TN").split(",")
SCENES = (sys.argv[5] if len(sys.argv) > 5 else "results,reminder,profile").split(",")
BASE = f"http://127.0.0.1:{PORT}"
ENV = {"CHKOBBA_TEST_HOOKS": "1", "CHKOBBA_RATE_LIMITS": "0",
       "GOOGLE_CLIENT_ID": "shots.apps.googleusercontent.com", "GOOGLE_CLIENT_SECRET": "shots",
       "FACEBOOK_APP_ID": "1234567890", "FACEBOOK_APP_SECRET": "shots"}

CHECKS = r"""(() => {
  const out = { overflowX: document.documentElement.scrollWidth > innerWidth + 1, dir: document.documentElement.dir || 'ltr' };
  for (const id of ['acct-results', 'acct-prompt', 'pf-unsaved']) {
    const e = document.getElementById(id);
    if (e && e.offsetParent) { const b = e.getBoundingClientRect(); out[id] = [Math.round(b.top), Math.round(b.height)]; }
  }
  const d = document.getElementById('save-dialog');
  if (d && d.open) { const b = d.getBoundingClientRect(); out.sheet = [Math.round(b.top), Math.round(b.height)];
    out.sheetScrolls = d.scrollHeight > d.clientHeight + 1; }
  out.benefitLines = Array.from(document.querySelectorAll('dialog[open] .acct-benefits li, #acct-prompt .acct-benefits li, #acct-results .acct-benefits li'))
    .filter(e => e.offsetParent).map(e => Math.round(e.getBoundingClientRect().height));
  out.dot = !!document.querySelector('.has-unsaved-dot');
  out.order = Array.from(document.querySelectorAll('#acct-results [data-provider], #acct-results .acct-recovery-btn, #acct-prompt [data-provider], #acct-prompt .acct-recovery-btn'))
    .map(e => e.dataset.provider || 'code');
  const small = Array.from(document.querySelectorAll('#acct-results button, #acct-results a, #acct-prompt button, #pf-unsaved button'))
    .filter(e => { const b = e.getBoundingClientRect(); return b.width && b.height < 40; }).map(e => e.id || e.className);
  if (small.length) out.smallTargets = small;
  return JSON.stringify(out);
})()"""


def player(w, h, lang, name="Khalil"):
    c = H.browser(w=w, h=h, mobile=w <= 820)
    H.set_name(c, BASE, name)
    H.post(c, "/api/profile/locale", json.dumps({"locale": lang}))
    return c


def games(c, n, result="L"):
    for _ in range(n):
        H.post(c, "/__test/finish_game", json.dumps({"result": result, "my": 7, "opp": 11, "opponents": ["Sahbi"]}))
    H.post(c, "/api/first_visit/dismiss")


def scroll_to(c, sel, block="center"):
    c.js(f"(() => {{ const e = document.querySelector('{sel}'); if (e) e.scrollIntoView({{block: '{block}'}}); }})()")
    time.sleep(0.6)


def scene(name, lang, w, h):
    if name == "results":
        c = player(w, h, lang)
        games(c, 1)                                   # a returning guest (no first-game popups)
        H.go(c, BASE, "/", 1.5)
        c.js("document.getElementById('solo-form').submit()"); time.sleep(4)
        room = c.js("window.Game&&window.Game.roomId")
        r = json.loads(H.post(c, "/__test/end_match", json.dumps({"room_id": room, "my": 21, "opp": 14, "chk": 2})))
        assert r.get("ok"), r
        H.go(c, BASE, c.js("location.pathname+location.search"), 3.0)
        scroll_to(c, "#acct-results")
    elif name == "reminder":
        c = player(w, h, lang)
        games(c, 10)
        H.post(c, "/__test/account", json.dumps({"prompts_shown": ["games3", "level2", "reminder_level3"]}))
        H.go(c, BASE, "/", 1.5)
        scroll_to(c, "#acct-prompt")
    elif name == "profile":
        c = player(w, h, lang)
        games(c, 2)
        H.go(c, BASE, "/profile", 1.5)
    elif name == "sheet":
        c = player(w, h, lang)
        games(c, 2)
        H.go(c, BASE, "/profile", 1.5)
        c.js("document.querySelector('#pf-unsaved .js-open-save').click()"); time.sleep(0.8)
    else:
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
                    print(json.dumps({"file": f, "checks": json.loads(c.js(CHECKS)), "log": c.log[-3:]}), flush=True)
                    H.cleanup(); H.PROCS.clear()
    except BaseException:
        import traceback
        traceback.print_exc()
        sys.stdout.flush(); sys.stderr.flush()
    finally:
        H.cleanup(); srv.stop(); os._exit(0)


if __name__ == "__main__":
    main()
