"""Builds the installable app's icons and iPhone splash screens from the
source logo (assets/brand/logo-1024.png) into ui/static/pwa/.

    python tools/make_pwa_icons.py [preview-folder]

The logo is a round illustration on a near-black square. Its background is
removed by a flood fill from the corners (so the tea glass that sticks out of
the circle stays), then the cut-out is placed on the deep green (#0f2a1e):
- icon-192.png, icon-512.png ("any"): the logo large, on green;
- icon-maskable-512.png: the logo inside the 80 % safe zone (a launcher may
  cut the icon to a circle or a squircle);
- apple-touch-icon-180.png: iOS rounds the corners itself;
- splash/<w>x<h>.png: iPhone startup images, the logo centred on green.
With a preview folder: the maskable icon under a circle and a squircle mask.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "assets" / "brand" / "logo-1024.png"
OUT = ROOT / "ui" / "static" / "pwa"
GREEN = (15, 42, 30)                       # #0f2a1e, services/brand.py THEME_COLOR

# iPhone portrait screens in device pixels (width, height, CSS width, CSS height, ratio).
SPLASH = [
    (1320, 2868, 440, 956, 3),   # 16 Pro Max
    (1206, 2622, 402, 874, 3),   # 16 Pro
    (1290, 2796, 430, 932, 3),   # 15 Pro Max, 15 Plus, 14 Pro Max, 16 Plus
    (1179, 2556, 393, 852, 3),   # 15, 15 Pro, 14 Pro, 16
    (1284, 2778, 428, 926, 3),   # 14 Plus, 13 Pro Max, 12 Pro Max
    (1170, 2532, 390, 844, 3),   # 14, 13, 13 Pro, 12, 12 Pro
    (1080, 2340, 360, 780, 3),   # 13 mini, 12 mini
    (1125, 2436, 375, 812, 3),   # X, XS, 11 Pro
    (1242, 2688, 414, 896, 3),   # XS Max, 11 Pro Max
    (828, 1792, 414, 896, 2),    # XR, 11
    (750, 1334, 375, 667, 2),    # SE 2nd/3rd gen, 8
]


def cutout() -> Image.Image:
    """The logo with its dark square background made transparent."""
    im = Image.open(SRC).convert("RGB")
    w, h = im.size
    mask = Image.new("L", (w, h), 255)
    work = im.copy()
    for corner in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        ImageDraw.floodfill(work, corner, (255, 0, 255), thresh=40)
    px, mp = work.load(), mask.load()
    for y in range(h):
        for x in range(w):
            if px[x, y] == (255, 0, 255):
                mp[x, y] = 0
    mask = mask.filter(ImageFilter.GaussianBlur(1.2))          # a soft edge, no dark fringe
    out = im.convert("RGBA")
    out.putalpha(mask)
    return out.crop(out.getbbox())


def place(logo: Image.Image, size: tuple[int, int], fill: float) -> Image.Image:
    """*logo* centred on green, its longer side *fill* of the shorter canvas side."""
    W, H = size
    canvas = Image.new("RGBA", size, GREEN + (255,))
    side = round(min(W, H) * fill)
    k = side / max(logo.size)
    lg = logo.resize((max(1, round(logo.width * k)), max(1, round(logo.height * k))), Image.LANCZOS)
    canvas.alpha_composite(lg, ((W - lg.width) // 2, (H - lg.height) // 2))
    return canvas.convert("RGB")


def squircle(n: int, power: float = 4.0) -> Image.Image:
    m = Image.new("L", (n, n), 0)
    px = m.load()
    r = n / 2
    for y in range(n):
        for x in range(n):
            if abs((x + .5 - r) / r) ** power + abs((y + .5 - r) / r) ** power <= 1:
                px[x, y] = 255
    return m


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "splash").mkdir(exist_ok=True)
    logo = cutout()
    place(logo, (192, 192), .94).save(OUT / "icon-192.png", optimize=True)
    place(logo, (512, 512), .94).save(OUT / "icon-512.png", optimize=True)
    maskable = place(logo, (512, 512), .76)                   # inside the 80 % safe circle
    maskable.save(OUT / "icon-maskable-512.png", optimize=True)
    place(logo, (180, 180), .90).save(OUT / "apple-touch-icon-180.png", optimize=True)
    for w, h, *_ in SPLASH:
        img = place(logo, (w, h), .46)
        img.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(
            OUT / "splash" / f"{w}x{h}.png", optimize=True)
    if len(sys.argv) > 1:                                      # the mask check
        prev = Path(sys.argv[1]); prev.mkdir(parents=True, exist_ok=True)
        sheet = Image.new("RGB", (512 * 3 + 40, 512), (40, 40, 40))
        circle = Image.new("L", (512, 512), 0); ImageDraw.Draw(circle).ellipse((0, 0, 511, 511), fill=255)
        for i, m in enumerate((None, circle, squircle(512))):
            tile = maskable.copy()
            if m is not None:
                bg = Image.new("RGB", (512, 512), (40, 40, 40)); bg.paste(tile, (0, 0), m); tile = bg
            sheet.paste(tile, (i * (512 + 20), 0))
        d = ImageDraw.Draw(sheet)
        d.ellipse((0 + 51, 51, 512 - 51, 512 - 51), outline=(255, 0, 0))   # the safe zone, on the plain one
        sheet.save(prev / "maskable-check.png")


if __name__ == "__main__":
    main()
