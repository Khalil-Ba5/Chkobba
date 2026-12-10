"""Player avatar assets under ``ui/static/avatar/``."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

# Bot display name (normalized) → filename
_BOT_AVATAR_FILES: dict[str, str] = {
    "sidi daoued": "sidi-daoued.webp",
}

# The avatar set: one entry per picture, in ui/static/avatar/set/<key>.svg.
# Placeholders (flat SVG) until the final illustrated set replaces them:
# swap the files and this list, nothing else. Gender is the grammatical
# gender stored with the player's choice (for translations).
AVATAR_SET: list[tuple[str, str]] = [
    ("sami", "male"),       # young man
    ("leila", "female"),    # woman
    ("hedi", "male"),       # older man, moustache
    ("zohra", "female"),    # older woman, glasses
    ("mokhtar", "male"),    # red chechia
    ("amira", "female"),    # headscarf
    ("karim", "male"),      # beard
    ("ines", "female"),     # curly hair
    ("yassine", "male"),    # teen with a cap
    ("salma", "female"),    # glasses
    ("taoufik", "male"),    # bald, glasses
    ("nour", "female"),     # girl, ponytail
]
AVATAR_SET_DIR = "set"

# Pictures of the first versions: still drawn if a row holds one (migration
# 0025 moved every player to the set), never offered in the picker.
_LEGACY_AVATAR_FILES: dict[str, str] = {
    "diamond": "neutral/diamond.svg",
    "jasmine": "neutral/jasmine.svg",
    "tea": "neutral/tea.svg",
    "door": "neutral/door.svg",
    "olive": "neutral/olive.svg",
    "boat": "neutral/boat.svg",
    "male": "male.webp",
    "female": "wom.jpg",
}

# Human avatar key → filename (under ui/static/avatar/).
PLAYER_AVATAR_FILES: dict[str, str] = {
    **{k: f"{AVATAR_SET_DIR}/{k}.svg" for k, _ in AVATAR_SET},
    **_LEGACY_AVATAR_FILES,
}

PLAYER_AVATAR_LABELS: dict[str, str] = {k: k.title() for k in PLAYER_AVATAR_FILES}

AVATAR_GENDER: dict[str, str] = {**{k: g for k, g in AVATAR_SET}, "male": "male", "female": "female"}
GENDERS = ("male", "female", "neutral")

# The fallback when nothing else is known (a missing or broken key).
DEFAULT_PLAYER_AVATAR_KEY = AVATAR_SET[0][0]


def random_avatar_key(gender: str | None = None) -> str:
    """A random picture of the set (of that gender, for male / female)."""
    import secrets
    keys = [k for k, g in AVATAR_SET if gender not in ("male", "female") or g == gender]
    return secrets.choice(keys)


def avatar_for_name(name: str) -> str:
    """A fixed picture of the set for a name (bots without their own file)."""
    import zlib
    keys = [k for k, _ in AVATAR_SET]
    return keys[zlib.crc32(_normalize_name(name or "").encode("utf-8")) % len(keys)]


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
    """The pictures a player can choose: the set."""
    return [k for k, _ in AVATAR_SET if is_valid_player_avatar_key(k)]
