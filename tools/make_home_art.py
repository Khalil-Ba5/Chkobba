"""Builds the home page's art (WebP, two sizes each) from assets/brand/.

    venv/Scripts/python tools/make_home_art.py

Reads the file names from services/brand.py (HOME_ART), writes
ui/static/img/home/<name>-<width>.webp and art.json (sizes, for the page).
The originals stay untouched in assets/brand/. The tall phone scene keeps
only its top HOME_ART_PHONE_KEEP of the height.
"""
import json
import os
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from services import brand  # noqa: E402

SRC = ROOT / "assets" / "brand"
OUT = ROOT / "ui" / "static" / "img" / "home"
WIDTHS = {"desktop": (960, 1671), "phone": (640, 941)}      # small, full (never upscaled)
QUALITY = 80
BUDGET_KB = {"desktop": 250, "phone": 180}


def build() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for kind, name in brand.HOME_ART.items():
        im = Image.open(SRC / name).convert("RGB")
        if kind == "phone":
            im = im.crop((0, 0, im.width, round(im.height * brand.HOME_ART_PHONE_KEEP)))
        stem = Path(name).stem
        variants = []
        for w in sorted({min(w, im.width) for w in WIDTHS[kind]}):
            h = round(im.height * w / im.width)
            path = OUT / f"{stem}-{w}.webp"
            im.resize((w, h), Image.LANCZOS).save(path, "WEBP", quality=QUALITY, method=6)
            kb = os.path.getsize(path) / 1024
            print(f"{path.name}: {w}x{h}, {kb:.0f} KB (budget {BUDGET_KB[kind]})")
            if kb > BUDGET_KB[kind]:
                raise SystemExit(f"{path.name} is over its {BUDGET_KB[kind]} KB budget")
            variants.append({"file": f"img/home/{path.name}", "w": w, "h": h})
        manifest[kind] = variants
    (OUT / "art.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n")
    return manifest


if __name__ == "__main__":
    build()
