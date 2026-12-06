"""Frames from rec.py -> GIFs.  usage: python gif.py <framesdir> <outdir>
Kept small for the repository: 12 fps for card clips, 4 fps for the reconnect
clips (mostly still), 64 colours from one palette per clip."""
import json, os, sys
from PIL import Image

src, dst = sys.argv[1], sys.argv[2]
os.makedirs(dst, exist_ok=True)
for name in sorted(os.listdir(src)):
    fj = os.path.join(src, name, "frames.json")
    if not os.path.exists(fj): continue
    frames = json.load(open(fj))
    if not frames: continue
    fps = 4 if name.startswith("reconnect") else 12
    step = 1.0 / fps
    t0 = frames[0][1]; out = []; nxt = t0
    for i, (fn, ts) in enumerate(frames):
        if ts + 1e-6 < nxt and i != len(frames) - 1: continue
        out.append((fn, ts)); nxt = ts + step
    imgs, durs = [], []
    rgb = [Image.open(os.path.join(src, name, os.path.basename(f))).convert("RGB") for f, _ in out]
    # One palette for the whole clip, so still areas stay identical between frames.
    pal = rgb[len(rgb) // 2].quantize(colors=64, method=Image.Quantize.MEDIANCUT)
    for i, (fn, ts) in enumerate(out):
        imgs.append(rgb[i].quantize(palette=pal, dither=Image.Dither.NONE))
        end = out[i + 1][1] if i + 1 < len(out) else ts + step
        durs.append(max(20, int(round((end - ts) * 1000))))
    durs[-1] = 1200       # hold the last frame
    path = os.path.join(dst, f"{name}.gif")
    imgs[0].save(path, save_all=True, append_images=imgs[1:], duration=durs, loop=0, optimize=True)
    print(name, len(imgs), "frames", round(os.path.getsize(path) / 1024), "KB")
