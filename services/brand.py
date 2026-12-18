"""The brand: ONE place for the app's name and colours (the name may change).

BRAND_NAME (environment) overrides the name; everything else follows it: the
page titles and header, the installed app's name (manifest), the iPhone
home-screen title. SHORT_NAME is what a phone shows under the icon.
"""
from __future__ import annotations

import os

APP_NAME = (os.environ.get("BRAND_NAME") or "Chkobba").strip()
SHORT_NAME = APP_NAME if len(APP_NAME) <= 12 else APP_NAME[:12].rstrip()
# How pages write the name in a language with its own script (the installed
# app's name stays APP_NAME: one value). A rename changes this file only.
LOCAL_NAMES = {"ar-TN": (os.environ.get("BRAND_NAME_AR") or "شكبّة").strip()} if APP_NAME == "Chkobba" else {}
# The installed app's theme and splash colour: the deep green of the design
# tokens (css/tokens.css --color-brand-deep), also the icons' background.
THEME_COLOR = "#0f2a1e"
BACKGROUND_COLOR = "#0f2a1e"


def display_name(lang: str | None) -> str:
    """The name as a page in *lang* writes it."""
    return LOCAL_NAMES.get(lang or "", APP_NAME)


# The home page's two illustrations (REPORT.md "Home art"): files in
# assets/brand/. To swap the art: change a name here (or overwrite the file),
# then run `python tools/make_home_art.py` and commit ui/static/img/home/.
HOME_ART = {"desktop": "home-desktop.png", "phone": "home-phone.png"}
# The tall phone scene is empty green below Sidi: only this top share of its
# height is served (the page fades it out into the background anyway).
HOME_ART_PHONE_KEEP = 0.43


# The words on the table's felt, faint under the cards: ONE value, "top|main"
# (FELT_TEXT in the environment overrides it). Change it here when the brand
# is final; the template (partials/felt_logo.html) draws whatever it says.
_FELT = (os.environ.get("FELT_TEXT") or "orchom|CHKOBBA").split("|")
FELT_TEXT = {"top": _FELT[0].strip(), "main": (_FELT[1] if len(_FELT) > 1 else "").strip()}
