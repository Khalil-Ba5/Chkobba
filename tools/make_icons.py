"""Builds ui/static/img/icons.svg: one SVG sprite of filled monochrome icons
(currentColor). Phosphor fill icons (MIT) + three drawn here."""
import math, re, sys, pathlib
# usage: python tools/make_icons.py <folder of Phosphor *-fill.svg, renamed without -fill> ui/static/img/icons.svg
PH = pathlib.Path(sys.argv[1]); OUT = pathlib.Path(sys.argv[2])

def rrect(cx, cy, w, h, r, ang, n=6):
    """A rounded rectangle as a convex polygon, rotated by ang degrees."""
    pts = []
    for (sx, sy, a0) in ((1, -1, -90), (1, 1, 0), (-1, 1, 90), (-1, -1, 180)):
        ccx, ccy = sx * (w / 2 - r), sy * (h / 2 - r)
        for i in range(n + 1):
            a = math.radians(a0 + 90 * i / n)
            pts.append((ccx + r * math.cos(a), ccy + r * math.sin(a)))
    t = math.radians(ang)
    return [(cx + x * math.cos(t) - y * math.sin(t), cy + x * math.sin(t) + y * math.cos(t)) for x, y in pts]

def clip(poly, a, b, keep_left=True):
    """Sutherland–Hodgman against the line a→b (keep the left side, or right)."""
    def side(p):
        v = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
        return v >= 0 if keep_left else v <= 0
    def inter(p, q):
        x1, y1, x2, y2 = *p, *q; x3, y3, x4, y4 = *a, *b
        d = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
        t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / d
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))
    out = []
    for i, p in enumerate(poly):
        q = poly[(i + 1) % len(poly)]
        if side(q):
            if not side(p): out.append(inter(p, q))
            out.append(q)
        elif side(p):
            out.append(inter(p, q))
    return out

def area(poly):
    return sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(poly, poly[1:] + poly[:1])) / 2

def minus(A, B):
    """A minus convex B, as disjoint convex pieces. B is clockwise in screen coords (area > 0)."""
    pieces, rest = [], A
    for i in range(len(B)):
        a, b = B[i], B[(i + 1) % len(B)]
        out = clip(rest, a, b, keep_left=False)   # outside this edge
        if len(out) > 2 and abs(area(out)) > 1: pieces.append(out)
        rest = clip(rest, a, b, keep_left=True)
        if len(rest) < 3: break
    return pieces

def d(poly, rev=False):
    pts = poly[::-1] if rev else poly
    return "M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + "Z"

def oriented(poly, cw=True):
    return poly if (area(poly) > 0) == cw else poly[::-1]

def gear(cx, cy, r_out, r_in, teeth=8):
    pts = []
    for i in range(teeth * 4):
        a = 2 * math.pi * i / (teeth * 4) - math.pi / 2
        r = r_out if i % 4 in (0, 1) else r_in
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts

def circle(cx, cy, r, n=28):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]

def diamond(cx, cy, w, h):
    return [(cx, cy - h / 2), (cx + w / 2, cy), (cx, cy + h / 2), (cx - w / 2, cy)]

# Online: two crossed playing cards; a diamond pip cut out of the front one.
back = oriented(rrect(104, 132, 108, 156, 16, -16), cw=True)
front = oriented(rrect(152, 124, 108, 156, 16, 14), cw=True)
gap = oriented(rrect(152, 124, 108 + 24, 156 + 24, 28, 14), cw=True)
online = "".join(d(oriented(p, True)) for p in minus(back, gap))
online += d(front) + d(oriented(diamond(152, 124, 46, 64), False))       # pip: opposite winding = a hole
# Bots: a simple robot head (antenna, ears, two eyes and a mouth cut out).
head = oriented(rrect(128, 148, 160, 124, 30, 0), cw=True)
bots = (d(head)
        + d(oriented(circle(96, 140, 15), False)) + d(oriented(circle(160, 140, 15), False))   # eyes: holes
        + d(oriented(rrect(128, 182, 64, 14, 7, 0), False))                                   # mouth: a hole
        + d(oriented(rrect(128, 72, 12, 32, 5, 0), True)) + d(oriented(circle(128, 48, 15), True))   # antenna
        + d(oriented(rrect(38, 148, 20, 48, 8, 0), True)) + d(oriented(rrect(218, 148, 20, 48, 8, 0), True)))  # ears

def ph(name):
    s = (PH / f"{name}.svg").read_text()
    return "".join(f'<path d="{m}"/>' for m in re.findall(r' d="([^"]+)"', s))

ICONS = {   # key (services/emoji.py keys) → content of a 0 0 256 256 symbol
    "zap": f'<path d="{online}"/>',
    "friends": ph("users"),
    "bots": f'<path d="{bots}"/>',
    "trophy": ph("trophy"), "chkobba": ph("broom"), "haya": ph("diamond"), "xp": ph("star"),
    "streak": ph("flame"), "goals": ph("target"), "cafe": ph("coffee"), "founder": ph("crown-simple"),
    "sound-on": ph("speaker-high"), "sound-off": ph("speaker-slash"), "games": ph("cards"),
    "winrate": ph("chart-line-up"), "medal": ph("medal"), "calendar": ph("calendar-blank"),
    "bermila": ph("cards-three"), "gift": ph("star"),
}
body = "".join(f'<symbol id="i-{k}" viewBox="0 0 256 256" fill="currentColor">{v}</symbol>' for k, v in ICONS.items())
OUT.write_text('<svg xmlns="http://www.w3.org/2000/svg" fill="currentColor">'
               '<!-- Filled UI icons (currentColor). Phosphor Icons fill set, MIT licence '
               '(img/icons-LICENSE.md); zap (crossed cards) and bots (a robot head) '
               'drawn for this site. Built by tools/make_icons.py. -->' + body + '</svg>\n', encoding="utf-8")
# Preview sheet
prev = "".join(f'<div style="display:inline-block;margin:8px;text-align:center;color:#d4af37"><svg width="48" height="48"><use href="icons.svg#i-{k}"/></svg><br><small style="color:#f3ead7">{k}</small></div>' for k in ICONS)
(OUT.parent / "_preview.html").write_text(f'<body style="background:#1a2f25;font:12px sans-serif">{prev}</body>', encoding="utf-8")
print(OUT.stat().st_size)
