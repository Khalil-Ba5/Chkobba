"""Versioned static files: every URL carries a hash of what it serves.

- ``version(path)``: a short hash of the file's content (cached until the
  file's mtime or size changes). For a CSS file it is the hash of the CSS as
  served, with every ``url(/static/...)`` inside rewritten to its own
  versioned URL, so a changed image changes the stylesheet's URL too.
- ``css_text(path)``: that rewritten CSS (the static route serves it).
- ``url(path)``: ``/static/<path>?v=<hash>``.

A request whose ``v`` matches the current hash may be cached for a year
(``immutable``); anything else is revalidated (see ``ui/app.py``).
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parent / "static"
# Font files carry a hash of their content in their name (fonts/cairo-latin-caa2f5.woff2).
HASHED_FONT = re.compile(r"fonts/[\w-]+-[0-9a-f]{6}\.woff2")
_CSS_URL = re.compile(r"""url\(\s*(['"]?)(/static/([^'")?#\s]+))\1\s*\)""")
_cache: dict[str, tuple[float, int, str]] = {}          # path -> (mtime, size, version)
# CSS: path -> (mtime, size, {referenced path: its version}, version, served text)
_css_cache: dict[str, tuple[float, int, dict[str, str | None], str, str]] = {}


def _stamp(path: str) -> tuple[float, int] | None:
    try:
        st = (STATIC_DIR / path).stat()
    except OSError:
        return None
    return st.st_mtime, st.st_size


def _hash(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()[:12]


def _css(path: str, stamp: tuple[float, int]) -> tuple[str, str]:
    hit = _css_cache.get(path)
    if hit and (hit[0], hit[1]) == stamp and all(version(r) == v for r, v in hit[2].items()):
        return hit[3], hit[4]
    raw = (STATIC_DIR / path).read_text(encoding="utf-8")
    refs = {m.group(3) for m in _CSS_URL.finditer(raw)}
    css = _CSS_URL.sub(lambda m: "url('%s')" % url(m.group(3)), raw)
    v = _hash(css.encode("utf-8"))
    _css_cache[path] = (*stamp, {r: version(r) for r in refs}, v, css)
    return v, css


def _entry(path: str) -> tuple[str, str | None] | None:
    stamp = _stamp(path)
    if stamp is None:
        return None
    if path.endswith(".css"):
        return _css(path, stamp)
    hit = _cache.get(path)
    if hit and (hit[0], hit[1]) == stamp:
        return hit[2], None
    v = _hash((STATIC_DIR / path).read_bytes())
    _cache[path] = (*stamp, v)
    return v, None


def version(path: str) -> str | None:
    e = _entry(path)
    return e[0] if e else None


def css_text(path: str) -> str | None:
    e = _entry(path)
    return e[1] if e else None


def url(path: str) -> str:
    v = version(path)
    return f"/static/{path}" if v is None else f"/static/{path}?v={v}"


def dir_version(directory: Path, pattern: str) -> str:
    """One hash over several files (e.g. the locale files of the i18n bundle)."""
    h = hashlib.sha1()
    for p in sorted(directory.glob(pattern)):
        h.update(p.name.encode()); h.update(p.read_bytes())
    return h.hexdigest()[:12]


# Picture cards, built by js/chkobba-anim.js from rank and suit.
COURT_FILES = [f"img/court/{r}{s}.webp" for r in "KQJ" for s in "SHDC"]
# Handed to page scripts (window.CHK_ASSET_URLS): the picture cards, plus the
# card back, which ChkAnim.prepare() decodes before the first deal (it takes
# the table texture from the stylesheet, which picks one per screen size).
PAGE_ASSET_FILES = COURT_FILES + ["card-back.svg"]


def home_art() -> dict | None:
    """The home page's two illustrations (services/brand.py HOME_ART, built by
    tools/make_home_art.py): {"desktop": {srcset, src, w, h}, "phone": {...}},
    every URL versioned. None when the art has not been built."""
    import json
    try:
        manifest = json.loads((STATIC_DIR / "img" / "home" / "art.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    out = {}
    for kind, variants in manifest.items():
        if not variants:
            return None
        big = max(variants, key=lambda v: v["w"])
        out[kind] = {"srcset": ", ".join(f"{url(v['file'])} {v['w']}w" for v in variants),
                     "src": url(big["file"]), "w": big["w"], "h": big["h"]}
    return out if {"desktop", "phone"} <= set(out) else None
