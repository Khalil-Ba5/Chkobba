"""Saved-account screenshots: the "save your progress" card, the sign-in sheet,
the in-app browser variant, the profile's Account section (guest and saved),
the keep-or-merge dialog and the photo choice.

usage: python accountshots.py <port> <outdir> [sizes] [langs] [scenes]
  sizes:  390x844,1920x1080     langs: en,ar-TN
  scenes: prompt,signin,inapp,profile_guest,profile_saved,merge,photo
The server it starts has fake Google / Facebook keys (the buttons show; no
sign-in is made) and CHKOBBA_TEST_HOOKS for the linked / photo states.
Prints one JSON line per screenshot: {file, checks}.
"""
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness as H  # noqa: E402

PORT = int(sys.argv[1]); OUT = os.path.abspath(sys.argv[2]); os.makedirs(OUT, exist_ok=True)
SIZES = (sys.argv[3] if len(sys.argv) > 3 else "390x844,1920x1080").split(",")
LANGS = (sys.argv[4] if len(sys.argv) > 4 else "en,ar-TN").split(",")
SCENES = (sys.argv[5] if len(sys.argv) > 5 else
          "prompt,signin,inapp,profile_guest,profile_saved,merge,photo").split(",")
BASE = f"http://127.0.0.1:{PORT}"
ENV = {"CHKOBBA_TEST_HOOKS": "1", "CHKOBBA_RATE_LIMITS": "0",
       "GOOGLE_CLIENT_ID": "shots.apps.googleusercontent.com", "GOOGLE_CLIENT_SECRET": "shots",
       "FACEBOOK_APP_ID": "1234567890", "FACEBOOK_APP_SECRET": "shots"}
INSTAGRAM = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
             "Mobile/15E148 Instagram 357.0.0.25.101 (iPhone15,2; iOS 18_1; fr_FR; fr; scale=3.00; 1170x2532)")

CHECKS = r"""(() => {
  const open = Array.from(document.querySelectorAll('dialog[open]')).map(d => d.id);
  const out = { overflowX: document.documentElement.scrollWidth > innerWidth + 1, open: open,
                dir: document.documentElement.dir || 'ltr' };
  const sheet = document.getElementById('signin-sheet');
  if (sheet) out.sheetOpen = sheet.open || sheet.classList.contains('open') || sheet.classList.contains('sheet-on');
  const card = document.getElementById('acct-prompt');
  if (card) { const b = card.getBoundingClientRect(); out.card = [Math.round(b.top), Math.round(b.height)]; }
  out.googleDisabled = !!document.querySelector('.acct-google[disabled]');
  const small = Array.from(document.querySelectorAll('dialog[open] button, #acct-prompt button, .acct-provider'))
    .filter(e => { const b = e.getBoundingClientRect(); return b.width && b.height < 40; }).map(e => e.id || e.className);
  if (small.length) out.smallTargets = small;
  return JSON.stringify(out);
})()"""


def player(w, h, phone, lang, name="Khalil", ua=None):
    c = H.browser(w=w, h=h, mobile=phone)
    if ua:
        c.call("Emulation.setUserAgentOverride", userAgent=ua)
    H.set_name(c, BASE, name)
    H.post(c, "/api/profile/locale", json.dumps({"locale": lang}))
    return c


def games(c, n):
    for i in range(n):
        H.post(c, "/__test/finish_game", json.dumps({"result": "L", "my": 7, "opp": 11, "opponents": ["Sahbi"]}))
    H.post(c, "/api/first_visit/dismiss")


def scroll_to(c, sel):
    c.js(f"(() => {{ const e = document.querySelector('{sel}'); if (e) e.scrollIntoView({{block: 'start'}}); }})()")
    time.sleep(0.5)


def scene(name, lang, w, h):
    phone = w <= 820
    extra = []
    if name == "prompt":
        c = player(w, h, phone, lang)
        games(c, 3)
        H.go(c, BASE, "/", 1.5)
    elif name == "signin":
        c = player(w, h, phone, lang)
        H.go(c, BASE, "/?signin=1", 1.5)
    elif name == "inapp":
        c = player(w, h, phone, lang, ua=INSTAGRAM)
        H.go(c, BASE, "/?signin=1", 1.5)
    elif name == "profile_guest":
        c = player(w, h, phone, lang)
        games(c, 1)
        H.go(c, BASE, "/profile#account", 1.5)
        scroll_to(c, "#account")
    elif name == "profile_saved":
        c = player(w, h, phone, lang)
        games(c, 4)
        H.post(c, "/__test/account", json.dumps({"link": "google", "email": "khalil.b@gmail.com"}))
        H.post(c, "/api/account/recovery", json.dumps({"action": "create"}))
        H.go(c, BASE, "/profile#account", 1.5)
        scroll_to(c, "#account")
    elif name == "merge":
        owner = player(w, h, phone, lang, name="Khalil")
        games(owner, 5)
        code = json.loads(H.post(owner, "/api/account/recovery", json.dumps({"action": "create"})))["code"]
        extra.append(owner)
        c = player(w, h, phone, lang, name="Lion 42")
        games(c, 2)
        H.go(c, BASE, "/", 0.5)
        r = json.loads(H.post(c, "/api/account/recovery/use", json.dumps({"code": code})))
        assert r.get("status") == "choose", r
        H.go(c, BASE, "/", 1.5)
    elif name == "photo":
        c = player(w, h, phone, lang)
        games(c, 1)
        H.post(c, "/__test/account", json.dumps({"link": "google", "offer_photo": "google"}))
        H.go(c, BASE, "/profile", 1.5)
    else:
        raise SystemExit(f"unknown scene {name}")
    return c, extra


def main():
    srv = H.Server(PORT, extra_env=ENV).start()
    try:
        for lang in LANGS:
            for name in SCENES:
                for size in SIZES:
                    w, h = (int(x) for x in size.split("x"))
                    c, extra = scene(name, lang, w, h)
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
