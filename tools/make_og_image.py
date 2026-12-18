"""Builds the Open Graph preview image (WhatsApp, Facebook, iMessage…).

    venv/Scripts/python tools/make_og_image.py

1200x630 JPEG from the home art (assets/brand/, services/brand.py HOME_ART:
Sidi Daoued on the right, the table's dark green on the left) with the game's
name, taken from services/brand.py (APP_NAME), set in the site's display
font (Cairo) on the empty left side. Written to ui/static/img/og/og-home.jpg;
commit it. Chrome draws the text, so the letters are the ones the site uses.
Change the name (BRAND_NAME) or the art, run this again, commit the file.
"""
import base64
import io
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools" / "perf"))
from services import brand  # noqa: E402
import harness as H  # noqa: E402
from PIL import Image  # noqa: E402

OUT = ROOT / "ui" / "static" / "img" / "og" / "og-home.jpg"
W, HH = 1200, 630


def b64(p: Path) -> str:
    return base64.b64encode(p.read_bytes()).decode()


def page() -> str:
    art = ROOT / "assets" / "brand" / brand.HOME_ART["desktop"]
    font = ROOT / "ui" / "static" / "fonts" / "cairo-latin-caa2f5.woff2"
    name = brand.APP_NAME.replace("&", "&amp;").replace("<", "&lt;")
    return f"""<!doctype html><meta charset="utf-8"><style>
@font-face {{ font-family: 'CairoOG'; font-weight: 600 800; src: url(data:font/woff2;base64,{b64(font)}) format('woff2'); }}
html, body {{ margin: 0; width: {W}px; height: {HH}px; overflow: hidden; background: #0f2a1e; }}
.art {{ position: absolute; inset: 0; background: url(data:image/png;base64,{b64(art)}) right bottom / auto 112% no-repeat; }}
.shade {{ position: absolute; inset: 0; background: linear-gradient(90deg, rgba(15,42,30,.88) 0, rgba(15,42,30,.55) 38%, rgba(15,42,30,0) 62%); }}
.name {{ position: absolute; inset-inline-start: 72px; top: 50%; transform: translateY(-50%); }}
h1 {{ margin: 0; font: 800 142px/1 'CairoOG', sans-serif; color: #f0c64a; letter-spacing: -1px;
     text-shadow: 0 6px 0 rgba(0,0,0,.28), 0 14px 40px rgba(0,0,0,.45); }}
.bar {{ width: 190px; height: 10px; margin-top: 22px; border-radius: 5px; background: #e8584a; box-shadow: 0 4px 14px rgba(0,0,0,.4); }}
</style><div class="art"></div><div class="shade"></div>
<div class="name"><h1>{name}</h1><div class="bar"></div></div>"""


def main():
    c = H.browser(w=W, h=HH)
    try:
        c.call("Emulation.setDeviceMetricsOverride", width=W, height=HH, deviceScaleFactor=1, mobile=False)
        tree = c.call("Page.getFrameTree")
        c.call("Page.setDocumentContent", frameId=tree["frameTree"]["frame"]["id"], html=page())
        time.sleep(1.5)
        c.js("document.fonts.ready.then(() => 1)")
        time.sleep(0.5)
        png = base64.b64decode(c.call("Page.captureScreenshot")["data"])
    finally:
        c.proc.kill()
    im = Image.open(io.BytesIO(png)).convert("RGB")
    assert im.size == (W, HH), im.size
    OUT.parent.mkdir(parents=True, exist_ok=True)
    im.save(OUT, "JPEG", quality=86, optimize=True, progressive=True)
    print(f"{OUT.relative_to(ROOT)}  {im.size[0]}x{im.size[1]}  {OUT.stat().st_size // 1024} KB")
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(2)
