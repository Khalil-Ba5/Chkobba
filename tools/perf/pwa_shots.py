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
    elif name == "standalone":
        standalone(lang)
    elif name == "transfer":
        transfer(lang)
    elif name == "inapp":
        c = phone("inapp", lang)
        H.go(c, BASE, "/", 1.0)
        shot(c, f"install-inapp-{lang}")


STANDALONE_IOS = ("Object.defineProperty(navigator, 'standalone', {value: true});"
                  "window.addEventListener('beforeinstallprompt', function (e) { e.stopImmediatePropagation(); }, true);")


def transfer(lang):
    """Safari makes a code in the iPhone guide; the home-screen app (another
    browser profile = its own cookies, as on iPhone) starts as a new guest,
    is asked for the code, and gets the same player."""
    a = phone("ios", lang, name="Safari Khalil")
    H.go(a, BASE, "/", 1.0)
    a.js("document.querySelector('.pwa-install .pwa-install-btn').click(); 1")
    time.sleep(1.5)
    code = a.js("document.querySelector('.pwa-code').textContent.replace(/\\D/g, '')")
    a.js("document.querySelector('#pwa-ios .pwa-sheet').scrollTop = 1e4; 1")
    shot(a, f"transfer-code-{lang}")
    me_a = a.js("fetch('/api/profile/prompt').then(r => r.json()).then(d => JSON.stringify(d)).catch(() => '')")
    b = H.browser(w=390, h=844, mobile=True)
    b.call("Emulation.setUserAgentOverride", userAgent=UA["ios"], platform="iPhone")
    b.call("Page.addScriptToEvaluateOnNewDocument", source=STANDALONE_IOS)
    b.call("Network.enable")
    b.call("Network.setCookie", name="chk_lang", value=lang, url=BASE)
    H.go(b, BASE, "/?source=pwa", 1.5)
    asked = b.js("!!document.getElementById('pwa-transfer-ask')")
    b.js("document.getElementById('pwa-code-input').value = %r; 1" % (code[:3] + " " + code[3:]))
    shot(b, f"transfer-ask-{lang}")
    b.js("document.querySelector('#pwa-transfer-ask .pwa-sheet-ok').click(); 1")
    time.sleep(3)
    same = b.js("document.cookie.length >= 0 && document.body.innerHTML.indexOf('Safari Khalil') >= 0")
    print(json.dumps({"transfer": lang, "code": bool(code) and len(code) == 6, "asked": asked,
                      "same_player": same, "url": b.js("location.pathname + location.search")}), flush=True)
    del me_a


INSETS = {"top": 59, "bottom": 34, "left": 0, "right": 0}     # iPhone 15/16 Pro, portrait


def mark_insets(path):
    """Shade the status bar and home indicator zones, so overlaps show."""
    from PIL import Image, ImageDraw
    im = Image.open(path).convert("RGBA")
    ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    w, h = im.size
    d.rectangle([0, 0, w, INSETS["top"] - 1], fill=(255, 0, 80, 70))
    d.rectangle([0, h - INSETS["bottom"], w, h], fill=(255, 0, 80, 70))
    d.rounded_rectangle([w // 2 - 62, 11, w // 2 + 62, 47], radius=18, fill=(0, 0, 0, 255))   # the island
    d.rounded_rectangle([w // 2 - 67, h - 13, w // 2 + 67, h - 8], radius=3, fill=(255, 255, 255, 200))
    Image.alpha_composite(im, ov).convert("RGB").save(path)


OFFENDERS = r"""(() => {
  const top = 59, bottom = innerHeight - 34, out = [];
  document.querySelectorAll('button, a, input, [role=button], h1, h2').forEach(e => {
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    if (!r.width || !r.height || cs.visibility === 'hidden' || cs.display === 'none') return;
    if (e.closest('[hidden]')) return;
    const fixedish = (() => { for (let x = e; x; x = x.parentElement) { const p = getComputedStyle(x).position; if (p === 'fixed' || p === 'sticky') return true; } return false; })();
    if (!fixedish && scrollY > 0) return;
    if (r.top < top && r.bottom > 0) out.push('top:' + (e.id || e.className || e.tagName).toString().slice(0, 40));
    if (r.bottom > bottom && r.top < innerHeight && fixedish) out.push('bottom:' + (e.id || e.className || e.tagName).toString().slice(0, 40));
  });
  return out;
})()"""


def standalone(lang):
    c = H.browser(w=390, h=844, mobile=True)
    c.call("Emulation.setUserAgentOverride", userAgent=UA["ios"], platform="iPhone")
    c.call("Page.addScriptToEvaluateOnNewDocument", source=STANDALONE_IOS)
    c.call("Emulation.setSafeAreaInsetsOverride", insets=INSETS)
    H.set_name(c, BASE, "Khalil")
    H.post(c, "/api/profile/locale", json.dumps({"locale": lang}))
    H.post(c, "/api/first_visit/dismiss")
    c.js("localStorage.setItem('chk_pwa', JSON.stringify({visits: 3, installed: 1, asked: 1}))")
    for name, path, setup in (("home", "/?source=pwa", None),
                              ("sound", "/", "document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}))"),
                              ("profile", "/profile", None),
                              ("sheet", "/", "document.querySelector('.m-tile[data-sheet=bots]').click()"),
                              ("game", "/", "document.getElementById('solo-form').submit()")):
        H.go(c, BASE, path, 1.2)
        if setup:
            c.js(setup + "; 1"); time.sleep(4 if name == "game" else 1.2)
        out = os.path.join(OUT, f"standalone-{name}-{lang}.png")
        time.sleep(0.5); c.shot(out); mark_insets(out)
        extra = {}
        if name == "sound":
            extra["chip"] = c.js("(function(e){return !!e && e.getClientRects().length > 0 && "
                                 "e.getBoundingClientRect().bottom <= innerHeight - 34})(document.querySelector('.sound-chip'))")
            c.js("var b = document.querySelector('.sound-chip-yes'); b && b.click(); 1"); time.sleep(0.5)
            extra["sound_on"] = c.js("!!window.ChkAudio && !ChkAudio.isMuted() && !ChkAudio.undecided()")
        print(json.dumps({"file": f"standalone-{name}-{lang}", "under_insets": c.js(OFFENDERS), **extra,
                          "standalone": c.js("ChkPwa.standalone()")}, ensure_ascii=False), flush=True)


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
