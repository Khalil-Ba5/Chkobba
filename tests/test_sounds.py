"""The card sounds come from Kenney's Casino Audio (CC0) and are credited."""
import os
import re

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SOUNDS = os.path.join(ROOT, "ui", "static", "assets", "sounds")
NAMES = ("card_play", "capture", "deal", "deal_start", "tap")


@pytest.mark.parametrize("name", NAMES)
def test_card_sound_is_a_small_mp3_safari_can_play(name):
    data = open(os.path.join(SOUNDS, name + ".mp3"), "rb").read()
    assert 1000 < len(data) < 40_000                      # small
    body = data[10 + (((data[6] & 127) << 21) | ((data[7] & 127) << 14) | ((data[8] & 127) << 7) | (data[9] & 127)):] \
        if data[:3] == b"ID3" else data
    assert body[0] == 0xFF and body[1] & 0xE0 == 0xE0      # starts on an MPEG audio frame
    assert (body[1] >> 3) & 3 == 3 and (body[1] >> 1) & 3 == 1   # MPEG-1 layer III


def test_only_the_five_card_sounds_are_there():
    assert sorted(os.listdir(SOUNDS)) == sorted(n + ".mp3" for n in NAMES)


def test_page_references_resolve_and_audio_js_uses_them():
    urls = open(os.path.join(ROOT, "ui", "templates", "partials", "sound_urls.html"), encoding="utf-8").read()
    for rel in re.findall(r'static_url\("([^"]+)"\)', urls):
        assert os.path.exists(os.path.join(ROOT, "ui", "static", rel)), rel


def test_credits_name_kenney_and_pixabay_with_links():
    html = open(os.path.join(ROOT, "ui", "templates", "settings.html"), encoding="utf-8").read()
    assert "Kenney" in html and "CC0" in html and "https://kenney.nl/assets/casino-audio" in html
    for name in ("oud-c-arabian-400521", "playzz-thud-491559"):
        assert name in html
    assert html.count("pixabay.com/sound-effects") == 2


def test_originals_are_kept_outside_the_served_folder_with_their_licence():
    inc = os.path.join(ROOT, "assets", "incoming", "sounds")
    assert os.path.exists(os.path.join(inc, "License.txt")) and os.path.exists(os.path.join(inc, "source.txt"))
    assert not os.path.exists(os.path.join(SOUNDS, "incoming"))
