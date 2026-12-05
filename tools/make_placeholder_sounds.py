"""Build the placeholder sounds in ui/static/assets/sounds/.

Placeholders only: replace any file with a real recording of the same name.

    python tools/make_placeholder_sounds.py

Needs numpy and lameenc
(pip install lameenc); neither is needed to run the game.
"""
import os
import shutil
import wave

import numpy as np
import lameenc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "ui", "static", "assets", "sounds")
SR = 44100


def mp3(name, x, sr=SR):
    x = np.clip(x, -1, 1)
    enc = lameenc.Encoder()
    enc.set_bit_rate(96)
    enc.set_in_sample_rate(sr)
    enc.set_channels(1)
    enc.set_quality(2)
    data = enc.encode((x * 32000).astype(np.int16).tobytes()) + enc.flush()
    with open(os.path.join(OUT, name), "wb") as f:
        f.write(data)


def tone(freq, dur, amp=0.4, decay=6.0, harmonics=(1, .5, .25)):
    t = np.arange(int(SR * dur)) / SR
    s = sum(a * np.sin(2 * np.pi * freq * (i + 1) * t) for i, a in enumerate(harmonics))
    env = np.minimum(1, t / 0.005) * np.exp(-decay * t)
    return amp * s * env


def mix(parts, dur):
    out = np.zeros(int(SR * dur))
    for start, x in parts:
        i = int(SR * start)
        out[i:i + len(x)] += x[:len(out) - i]
    return out / max(1, np.abs(out).max() / 0.9)


def read_wav(path):
    with wave.open(path) as w:
        sr, n = w.getframerate(), w.getnframes()
        x = np.frombuffer(w.readframes(n), np.int16).astype(float) / 32768
        if w.getnchannels() == 2:
            x = x[::2]
    nz = np.nonzero(np.abs(x) > 0.02)[0]          # trim silence
    if len(nz):
        x = x[max(0, nz[0] - 200):nz[-1] + 2000]
    return x / max(1e-6, np.abs(x).max()) * 0.9, sr


def main():
    os.makedirs(OUT, exist_ok=True)

    # Chkobba and 7aya use a recorded thud (ui/static/sounds/background/
    # playzz-thud-491559.mp3); nothing is generated for them.

    # Card sounds: one-time move of the old recordings (ui/static/sounds/cards,
    # since removed) to their new names. Skipped when the old files are gone.
    old = os.path.join(ROOT, "ui", "static", "sounds", "cards")
    for new, name in (("card_play.mp3", "play-card.mp3"), ("capture.mp3", "capture.mp3"),
                      ("deal_start.mp3", "dealing-start.mp3"), ("deal.mp3", "dealing-middle.mp3")):
        if os.path.exists(os.path.join(old, name)):
            shutil.copyfile(os.path.join(old, name), os.path.join(OUT, new))
    tak = os.path.join(ROOT, "ui", "static", "sounds", "tak.wav")
    if os.path.exists(tak):
        x, sr = read_wav(tak)
        mp3("tap.mp3", x, sr)
    print(sorted(os.listdir(OUT)))


if __name__ == "__main__":
    main()
