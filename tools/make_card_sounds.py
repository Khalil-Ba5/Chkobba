"""Builds ui/static/assets/sounds/*.mp3 from Kenney's "Casino Audio" (CC0).

    venv/Scripts/python tools/make_card_sounds.py

Dev tool: needs `pip install soundfile numpy` (not in requirements.txt). The
originals are in assets/incoming/sounds/ (source.txt, License.txt), outside
ui/static so they are never served. Each event takes one Kenney file, mono,
trimmed of leading/trailing silence, a short fade out, set to the loudness of
the file it replaces (RMS, peak kept under -1 dBFS), MP3 44.1 kHz, which plays
in iPhone Safari.
"""
import os
import numpy as np
import soundfile as sf

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "assets", "incoming", "sounds")
OUT = os.path.join(ROOT, "ui", "static", "assets", "sounds")

# event -> (Kenney file, longest length in s, RMS in dBFS of the sound it replaces)
PICKS = {
    "card_play":  ("card-place-1.ogg", 0.60, -36.0),    # one card laid on the table
    "capture":    ("card-shove-1.ogg", 0.60, -32.4),    # cards pushed together and taken
    "deal":       ("card-slide-3.ogg", 0.50, -28.6),    # one card dealt
    "deal_start": ("card-shuffle.ogg", 3.10, -29.7),    # the deck shuffled before the deal
    "tap":        ("card-place-2.ogg", 0.16, -9.9),     # a button tap (short)
}
PEAK_MAX = 10 ** (-1.0 / 20)


def build(name, src, seconds, rms_db):
    d, sr = sf.read(os.path.join(SRC, src), always_2d=True)
    m = d.mean(1)
    loud = np.where(abs(m) > 10 ** (-48 / 20))[0]            # trim silence (-48 dBFS)
    a = max(0, loud[0] - int(0.004 * sr)); b = min(len(m), loud[-1] + int(0.02 * sr))
    m = m[a:b][: int(seconds * sr)]
    fade = min(len(m), int(0.04 * sr)); m[-fade:] *= np.linspace(1, 0, fade)
    now = 20 * np.log10(np.sqrt((m ** 2).mean()) + 1e-9)
    g = min(10 ** ((rms_db - now) / 20), PEAK_MAX / abs(m).max())
    m = m * g
    path = os.path.join(OUT, name + ".mp3")
    sf.write(path, m, sr, format="MP3", subtype="MPEG_LAYER_III", bitrate_mode="VARIABLE", compression_level=0.6)
    r, s = sf.read(path)
    print("%-11s %-18s %.2fs %6d bytes  rms %.1f (wanted %.1f)  peak %.1f dBFS"
          % (name, src, len(m) / sr, os.path.getsize(path), 20 * np.log10(np.sqrt((r ** 2).mean())), rms_db, 20 * np.log10(abs(r).max())))


if __name__ == "__main__":
    for n, (s, sec, db) in PICKS.items():
        build(n, s, sec, db)
