"""Player avatar assets under ``ui/static/avatar/``."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

# Bot display name (normalized) → filename
_BOT_AVATAR_FILES: dict[str, str] = {
    "sidi daoued": "sidi-daoued.webp",
}

# Human avatar key → filename (under ui/static/avatar/). Neutral pictures
# first: a new guest gets the first one. The neutral ones are placeholders
# (SVG) until the final images replace them; keep the keys when they do.
PLAYER_AVATAR_FILES: dict[str, str] = {
    "diamond": "neutral/diamond.svg",    # gold ♦
    "jasmine": "neutral/jasmine.svg",
    "tea": "neutral/tea.svg",            # tea glass with mint
    "door": "neutral/door.svg",          # Sidi Bou Said door
    "olive": "neutral/olive.svg",
    "boat": "neutral/boat.svg",          # fishing boat (flouka)
    "male": "male.webp",
    "female": "wom.jpg",
}

PLAYER_AVATAR_LABELS: dict[str, str] = {k: k.title() for k in PLAYER_AVATAR_FILES}

# Grammatical gender stored with the player's choice of picture (for
# translations later): only the two portraits say anything about it.
AVATAR_GENDER: dict[str, str] = {"male": "male", "female": "female"}
GENDERS = ("male", "female", "neutral")

DEFAULT_PLAYER_AVATAR_KEY = "diamond"


def avatar_gender(key: str | None) -> str:
    """male / female / neutral for an avatar key (neutral for anything else)."""
    return AVATAR_GENDER.get(key or "", "neutral")


_STATIC_AVATAR_DIR = Path(__file__).resolve().parent.parent / "ui" / "static" / "avatar"


def _normalize_name(name: str) -> str:
    s = unicodedata.normalize("NFKD", name.strip().lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s)


def bot_avatar_filename(display_name: str) -> str | None:
    """Return the avatar filename for a bot display name, if configured."""
    return _BOT_AVATAR_FILES.get(_normalize_name(display_name))


def bot_avatar_static_path(display_name: str) -> str | None:
    rel = bot_avatar_filename(display_name)
    return f"avatar/{rel}" if rel else None


def bot_avatar_file_exists(display_name: str) -> bool:
    filename = bot_avatar_filename(display_name)
    if not filename:
        return False
    return (_STATIC_AVATAR_DIR / filename).is_file()


def is_valid_player_avatar_key(key: str | None) -> bool:
    if not key:
        return False
    filename = PLAYER_AVATAR_FILES.get(key)
    if not filename:
        return False
    return (_STATIC_AVATAR_DIR / filename).is_file()


def is_shown_avatar_key(key: str | None) -> bool:
    """A picture a player may be shown with: one of ours, or their own stored
    provider photo ("photo:<id>", services/accounts.py; served by the app)."""
    from services.accounts import is_photo_key
    return is_valid_player_avatar_key(key) or is_photo_key(key)


def photo_url_path(key: str | None) -> str | None:
    """"/avatar/p/<id>.webp" for a provider photo key, else None."""
    from services.accounts import PHOTO_KEY_PREFIX, is_photo_key
    return f"/avatar/p/{key[len(PHOTO_KEY_PREFIX):]}.webp" if is_photo_key(key) else None


def player_avatar_static_path(key: str | None) -> str | None:
    if not is_valid_player_avatar_key(key):
        return None
    assert key is not None
    return f"avatar/{PLAYER_AVATAR_FILES[key]}"


def list_player_avatar_keys() -> list[str]:
    return [k for k in PLAYER_AVATAR_FILES if is_valid_player_avatar_key(k)]
