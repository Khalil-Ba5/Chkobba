"""Legal pages screenshots: /impressum, /privacy, /terms, one full-page image
each (the viewport's width, the page's whole height), plus the first screen.

usage: python legalshots.py <port> <outdir> [sizes] [langs]
  sizes: 390x844     langs: en,ar   (fr works too)
The server it starts has example operator details (clearly fake) so the
pages look as they will once LEGAL_* are set. Prints {file, checks} lines.
"""
import base64, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness as H  # noqa: E402

PORT = int(sys.argv[1]); OUT = os.path.abspath(sys.argv[2]); os.makedirs(OUT, exist_ok=True)
SIZES = (sys.argv[3] if len(sys.argv) > 3 else "390x844").split(",")
LANGS = (sys.argv[4] if len(sys.argv) > 4 else "en,ar").split(",")
BASE = f"http://127.0.0.1:{PORT}"
ENV = {"LEGAL_NAME": "Vorname Nachname (example)", "LEGAL_ADDRESS": "Beispielstraße 1|12345 Beispielstadt|Germany",
       "LEGAL_EMAIL": "contact@example.org"}

CHECKS = r"""(() => {
  const a = document.querySelector('article.legal-page');
  const small = Array.from(document.querySelectorAll('article.legal-page a'))
    .filter(e => { const b = e.getBoundingClientRect(); return b.width && b.height < 24; }).length;
  return JSON.stringify({ overflowX: document.documentElement.scrollWidth > innerWidth + 1,
    dir: a && a.dir, lang: a && a.lang, h2: a ? a.querySelectorAll('h2').length : 0,
    verify: document.querySelectorAll('.legal-verify').length, missing: !!document.getElementById('legal-missing'),
    pageH: document.documentElement.scrollHeight, smallLinks: small,
    fonts: [...new Set([...document.fonts].filter(f => f.status === 'loaded').map(f => f.family))],
    hosts: [...new Set(performance.getEntriesByType('resource').map(e => new URL(e.name).host))] });
})()"""


def full_page(c, path, w):
    h = int(c.js("document.documentElement.scrollHeight"))
    shot = c.call("Page.captureScreenshot", captureBeyondViewport=True,
                  clip={"x": 0, "y": 0, "width": w, "height": h, "scale": 1})
    open(path, "wb").write(base64.b64decode(shot["data"]))


def main():
    srv = H.Server(PORT, extra_env=ENV).start()
    try:
        for size in SIZES:
            w, h = (int(x) for x in size.split("x"))
            for lang in LANGS:
                c = H.browser(w=w, h=h, mobile=w <= 820)
                for kind in ("impressum", "privacy", "terms"):
                    H.go(c, BASE, f"/{kind}?lang={lang}", 1.2)
                    c.js("document.fonts.ready.then(() => true)")
                    name = f"{kind}_{lang}_{size}"
                    c.shot(os.path.join(OUT, name + "_top.png"))
                    full_page(c, os.path.join(OUT, name + "_full.png"), w)
                    print(json.dumps({"file": name, "checks": json.loads(c.js(CHECKS)), "log": c.log[-3:]}), flush=True)
                H.cleanup(); H.PROCS.clear()
    except BaseException:
        import traceback
        traceback.print_exc()
    finally:
        H.cleanup(); srv.stop(); os._exit(0)


if __name__ == "__main__":
    main()
