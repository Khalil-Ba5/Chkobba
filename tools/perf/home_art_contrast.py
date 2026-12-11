"""WCAG contrast of every text that sits over the home art (REPORT.md "Home art").

    venv/Scripts/python tools/perf/home_art_contrast.py [widthxheight ...]

For each size and language: opens the home as a returning player, hides all
text (colour transparent) so the real background shows, screenshots, then for
every text element touching the .home-art box compares its colour with the
pixels behind it (5th-percentile ratio: the worst realistic spot). AA needs
4.5, large text (>= 24 px, or >= 18.66 px bold) 3. Prints failures; exit 1 if any.
"""
import base64, io, json, os, sys, time

sys.path.insert(0, os.path.dirname(__file__))
import harness as H  # noqa: E402
from PIL import Image  # noqa: E402

SIZES = sys.argv[1:] or ["1920x1080", "1366x768", "1100x800", "390x844", "375x667"]
LANGS = ("fr", "ar-TN")
ENV = {"CHKOBBA_TEST_HOOKS": "1", "CHKOBBA_RATE_LIMITS": "0"}

COLLECT = r"""(() => {
  const art = document.querySelector('.home-art'); if (!art) return {err: 'no art'};
  const ar = art.getBoundingClientRect(); const out = [];
  const vis = e => { const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none' && +cs.opacity > 0; };
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const seen = new Set();
  while (w.nextNode()) {
    const n = w.currentNode, t = n.textContent.trim(); if (!t) continue;
    const e = n.parentElement; if (!e || seen.has(e) || e.closest('script,style,noscript,[hidden],.sr-only,.visually-hidden') || !vis(e)) continue;
    seen.add(e);
    const rg = document.createRange(); rg.selectNodeContents(n); const r = rg.getBoundingClientRect();
    if (!r.width || r.bottom < 0 || r.top > innerHeight) continue;
    const top = r.top + scrollY, abs = {l: r.left, t: r.top, r: r.right, b: r.bottom};
    if (r.right < ar.left || r.left > ar.right || top > ar.bottom + scrollY || r.bottom < ar.top) continue;
    const cs = getComputedStyle(e);
    out.push({text: t.slice(0, 30), cls: (e.className || e.tagName).toString().slice(0, 30), rect: abs,
              color: cs.color, size: parseFloat(cs.fontSize), weight: +cs.fontWeight});
  }
  return {items: out};
})()"""


def lum(c):
    v = []
    for x in c:
        x /= 255
        v.append(x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4)
    return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]


def main():
    port = H.free_port()
    srv = H.Server(port, extra_env=ENV).start()
    base = f"http://127.0.0.1:{port}"
    bad = 0
    try:
        for size in SIZES:
            w, h = (int(x) for x in size.split("x"))
            for lang in LANGS:
                c = H.browser(w=w, h=h, mobile=w <= 820)
                H.set_name(c, base, "Khalil")
                H.post(c, "/api/profile/locale", json.dumps({"locale": lang}))
                H.post(c, "/api/first_visit/dismiss")
                H.go(c, base, "/", 2.0)
                time.sleep(1.0)
                info = c.js(COLLECT)
                c.js("var s = document.createElement('style'); s.id = 'hide-text'; "
                     "s.textContent = '*{color:transparent!important;-webkit-text-fill-color:transparent!important;text-shadow:none!important}'; "
                     "document.head.appendChild(s); 1")
                time.sleep(0.4)
                im = Image.open(io.BytesIO(base64.b64decode(c.call("Page.captureScreenshot")["data"]))).convert("RGB")
                sx = im.width / w
                worst = []
                for it in info.get("items", []):
                    col = [float(x) for x in it["color"].replace("rgba(", "").replace("rgb(", "").replace(")", "").split(",")[:3]]
                    lt = lum(col)
                    r = it["rect"]
                    box = (max(0, int(r["l"] * sx)), max(0, int(r["t"] * sx)), min(im.width, int(r["r"] * sx)), min(im.height, int(r["b"] * sx)))
                    if box[2] <= box[0] or box[3] <= box[1]:
                        continue
                    crop = im.crop(box)
                    px = list(crop.getdata())[::max(1, len(list(crop.getdata())) // 400)]
                    ratios = sorted((max(lt, lum(p)) + .05) / (min(lt, lum(p)) + .05) for p in px)
                    rr = ratios[max(0, int(len(ratios) * .05))]
                    large = it["size"] >= 24 or (it["size"] >= 18.66 and it["weight"] >= 700)
                    need = 3 if large else 4.5
                    worst.append((rr, need, it))
                    if rr < need:
                        bad += 1
                        print(f"FAIL {size} {lang}: {rr:.1f} < {need} {it['cls']!r} {it['text']!r}")
                ok = [x for x in worst if x[0] >= x[1]]
                print(f"{size} {lang}: {len(worst)} texts touching the art, {len(ok)} pass" +
                      (f" (lowest {min(x[0] for x in worst):.1f})" if worst else ""), flush=True)
                H.cleanup(); H.PROCS.clear()
    finally:
        H.cleanup(); srv.stop()
        sys.stdout.flush()
        os._exit(1 if bad else 0)


if __name__ == "__main__":
    main()
