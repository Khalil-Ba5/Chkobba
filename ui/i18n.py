"""Translations for the server-rendered pages.

The texts live in ``/locales/<lang>.json`` (one file per language, nested
keys). The browser uses the same files through i18next
(``static/js/i18n.js``), so both sides share one format:

* ``{{name}}`` is a parameter;
* plurals are separate keys with the CLDR category as a suffix
  (``key_zero``, ``key_one``, ``key_two``, ``key_few``, ``key_many``,
  ``key_other``), chosen from ``count``. Babel gives the CLDR rules here,
  ``Intl.PluralRules`` gives the same rules in the browser.

The server never builds sentences for the page. Game events and errors
travel as keys plus parameters, and the page translates them.
"""
from __future__ import annotations

import json
import logging
import hashlib
import os
import re
from pathlib import Path

from babel import Locale

logger = logging.getLogger(__name__)

LOCALES = ("en", "fr", "ar-TN")
DEFAULT_LOCALE = "en"
RTL_LOCALES = frozenset({"ar-TN"})
LOCALE_NAMES = {"en": "English", "fr": "Français", "ar-TN": "تونسي"}
LOCALES_DIR = Path(__file__).resolve().parent.parent / "locales"
COOKIE = "chk_lang"

_PARAM = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")
_cache: dict[str, tuple[float, dict, dict]] = {}
_babel: dict[str, Locale] = {}
_missing_logged: set[tuple[str, str]] = set()


def _flatten(tree: dict, prefix: str = "") -> dict:
    flat: dict[str, str] = {}
    for key, value in tree.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            flat.update(_flatten(value, path))
        else:
            flat[path] = value
    return flat


def _load(lang: str) -> tuple[dict, dict]:
    """(flat keys, raw tree) for *lang*, re-read when the file changes."""
    path = LOCALES_DIR / f"{lang}.json"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}, {}
    hit = _cache.get(lang)
    if hit and hit[0] == mtime:
        return hit[1], hit[2]
    with open(path, encoding="utf-8") as fh:
        tree = json.load(fh)
    flat = _flatten(tree)
    _cache[lang] = (mtime, flat, tree)
    return flat, tree


def resources(lang: str) -> dict:
    """The raw nested texts of *lang*, for the browser."""
    return _load(lang)[1]


_version_cache: tuple[tuple, str] | None = None


def version() -> str:
    """A hash of the locale files: the bundle URL changes exactly when a text
    does, so browsers may keep it for a year."""
    global _version_cache
    stamps = []
    for lang in LOCALES:
        try:
            st = os.stat(LOCALES_DIR / f"{lang}.json")
            stamps.append((lang, st.st_mtime, st.st_size))
        except OSError:
            stamps.append((lang, 0, 0))
    key = tuple(stamps)
    if _version_cache and _version_cache[0] == key:
        return _version_cache[1]
    h = hashlib.sha1()
    for lang in LOCALES:
        try:
            h.update(lang.encode()); h.update((LOCALES_DIR / f"{lang}.json").read_bytes())
        except OSError:
            pass
    _version_cache = (key, h.hexdigest()[:12])
    return _version_cache[1]


def normalize(lang: str | None) -> str | None:
    """Map any language tag to one we support, or None."""
    if not lang:
        return None
    tag = str(lang).strip().replace("_", "-").lower()
    if tag.startswith("fr"):
        return "fr"
    if tag.startswith("ar"):
        return "ar-TN"
    if tag.startswith("en"):
        return "en"
    return None


def negotiate(accept_languages) -> str:
    """First visit: the browser's languages, best first (fr → fr, ar → ar-TN, else en)."""
    for tag, _quality in accept_languages or []:
        lang = normalize(tag)
        if lang:
            return lang
    return DEFAULT_LOCALE


def plural_category(lang: str, count) -> str:
    loc = _babel.get(lang)
    if loc is None:
        loc = _babel[lang] = Locale.parse(lang.replace("-", "_"))
    try:
        return loc.plural_form(abs(count))
    except Exception:
        return "other"


def translate(lang: str, key: str, **params) -> str:
    """The text of *key* in *lang* (English if missing there), parameters filled in."""
    count = params.get("count")
    candidates = []
    if isinstance(count, (int, float)) and not isinstance(count, bool):
        candidates.append(f"{key}_{plural_category(lang, count)}")
        candidates.append(f"{key}_other")
    candidates.append(key)
    text = None
    for source in (lang, DEFAULT_LOCALE):
        flat = _load(source)[0]
        for cand in candidates:
            if cand in flat:
                text = flat[cand]
                break
        if text is not None:
            break
    if text is None:
        if (lang, key) not in _missing_logged:
            _missing_logged.add((lang, key))
            logger.warning("i18n: missing key %r (%s)", key, lang)
        return key
    if params:
        rtl = lang in RTL_LOCALES

        def fill(m):
            value = params.get(m.group(1))
            if value is None:
                return m.group(0)
            if rtl and isinstance(value, str) and value:
                # Keep a Latin name or a card code in its own direction.
                return "\u2068" + value + "\u2069"
            return str(value)

        text = _PARAM.sub(fill, text)
    return text


def text_dir(lang: str) -> str:
    return "rtl" if lang in RTL_LOCALES else "ltr"
