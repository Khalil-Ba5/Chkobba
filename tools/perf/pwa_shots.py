"""Screenshots of the installable app's screens at 390×844 (REPORT.md "PWA").

    venv/Scripts/python tools/perf/pwa_shots.py <outdir> [langs] [scenes]

scenes: android (the install button, Chrome's prompt captured), ios (the
iPhone guide), inapp (Facebook's browser: "open in your browser"),
transfer (the code in the iPhone guide, then the installed app asking for
it), standalone (home in display-mode standalone with iPhone safe areas).
The offline page and the update bar come from tools/perf/pwa_check.py.
"""
import json, os, sys, time

sys.path.insert(0, os.path.dirname(__file__))
import harness as H  # noqa: E402

OUT = sys.argv[1]
LANGS = (sys.argv[2] if len(sys.argv) > 2 else "fr,ar-TN").split(",")
SCENES = (sys.argv[3] if len(sys.argv) > 3 else "android,ios,inapp,transfer,standalone").split(",")
UA = {
    "android": "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
    "ios": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1",
    "inapp": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/22B83 [FBAN/FBIOS;FBAV/489.0.0.40.109;FBBV/668712011;FBDV/iPhone16,2;FBMD/iPhone;FBSN/iOS;FBSV/18.1;FBSS/3;FBID/phone;FBLC/fr_FR;FBOP/5]",
}
ENV = {"CHKOBBA_TEST_HOOKS": "1", "CHKOBBA_RATE_LIMITS": "0"}
PORT = H.free_port()
BASE = f"http://127.0.0.1:{PORT}"


def phone(kind, lang, name="Khalil"):
    c = H.browser(w=390, h=844, mobile=True)
    c.call("Emulation.setUserAgentOverride", userAgent=UA.get(kind, UA["ios"]),
           platform="iPhone" if kind != "android" else "Linux armv8l")
    if kind != "android":
        # Headless Chrome offers its own install prompt even with an iPhone user agent; Safari never does.
        c.call("Page.addScriptToEvaluateOnNewDocument", source=
               "window.addEventListener('beforeinstallprompt', function (e) { e.stopImmediatePropagation(); }, true);")
    H.set_name(c, BASE, name)
    H.post(c, "/api/profile/locale", json.dumps({"locale": lang}))
    H.post(c, "/api/first_visit/dismiss")
    c.js("localStorage.setItem('chk_pwa', JSON.stringify({visits: 3}))")      # a returning player
    return c


def shot(c, name):
    time.sleep(0.6)
    c.shot(os.path.join(OUT, name + ".png"))
    print(json.dumps({"file": name, "log": c.log[-3:]}, ensure_ascii=False), flush=True)


def scene(name, lang):
    if name == "android":
        c = phone("android", lang)
        H.go(c, BASE, "/", 1.0)
        c.js("""var ev = new Event('beforeinstallprompt'); ev.prompt = function () {};
                ev.userChoice = new Promise(function () {}); window.dispatchEvent(ev); 1""")
        shot(c, f"install-android-{lang}")
        c.js("location.href='/profile'"); time.sleep(2.5)
        c.js("""var ev = new Event('beforeinstallprompt'); ev.prompt = function () {};
                ev.userChoice = new Promise(function () {}); window.dispatchEvent(ev);
                document.querySelector('.pwa-install').scrollIntoView({block: 'center'}); 1""")
        shot(c, f"install-android-profile-{lang}")
    elif name == "ios":
        c = phone("ios", lang)
        H.go(c, BASE, "/", 1.0)
        shot(c, f"install-ios-button-{lang}")
        c.js("document.querySelector('.pwa-install .pwa-install-btn').click(); 1")
        time.sleep(1.2)
        shot(c, f"install-ios-guide-{lang}")
    elif name == "inapp":
        c = phone("inapp", lang)
        H.go(c, BASE, "/", 1.0)
        shot(c, f"install-inapp-{lang}")


def main():
    os.makedirs(OUT, exist_ok=True)
    srv = H.Server(PORT, extra_env=ENV).start()
    try:
        for lang in LANGS:
            for name in SCENES:
                try:
                    scene(name, lang)
                except Exception as exc:
                    print(json.dumps({"file": f"{name}-{lang}", "error": str(exc)[:300]}), flush=True)
                H.cleanup(); H.PROCS.clear()
    finally:
        H.cleanup(); srv.stop(); os._exit(0)


if __name__ == "__main__":
    main()
