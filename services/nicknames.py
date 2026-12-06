"""Nickname suggestions for the profile popup.

Gender-neutral only: a Tunisian place and a game word, sometimes with a
number ("Djerba Dinari", "Kairouan Karta 27", "Carthage Chkobba"). No
personal names and no gendered words (no King, Lion, Prince...). Every
suggestion goes through the same filter as typed names (services.names).

    suggest(lang, n=4) -> n distinct names in that language
"""
from __future__ import annotations

import random

from services.names import is_clean

MAX_LEN = 30

PLACES = {
    "en": ["Djerba", "Kairouan", "Carthage", "Sfax", "Tunis", "Sousse", "Bizerte", "Tozeur",
           "Mahdia", "Nabeul", "Monastir", "Hammamet", "Tabarka", "Gabès", "Kélibia", "Douz"],
    "fr": ["Djerba", "Kairouan", "Carthage", "Sfax", "Tunis", "Sousse", "Bizerte", "Tozeur",
           "Mahdia", "Nabeul", "Monastir", "Hammamet", "Tabarka", "Gabès", "Kélibia", "Douz"],
    "ar-TN": ["جربة", "القيروان", "قرطاج", "صفاقس", "تونس", "سوسة", "بنزرت", "توزر",
              "المهدية", "نابل", "المنستير", "الحمامات", "طبرقة", "قابس", "قليبية", "دوز"],
}
# The game's own words (locales/GLOSSARY.md): none of them is gendered.
TERMS = {
    "en": ["Chkobba", "7aya", "Dinari", "Karta", "Bermila"],
    "fr": ["Chkobba", "7aya", "Dinari", "Karta", "Bermila"],
    "ar-TN": ["شكبّة", "حيّة", "ديناري", "كارطة", "برميلة"],
}


def _compose(lang: str, place: str, term: str, number: int | None) -> str:
    # Derja puts the game word first ("ديناري جربة"), as in "Dinari of Djerba".
    name = f"{term} {place}" if lang == "ar-TN" else f"{place} {term}"
    return f"{name} {number}" if number is not None else name


def combinations(lang: str) -> int:
    """How many place + word pairs a language has (numbers not counted)."""
    lang = lang if lang in PLACES else "en"
    return len(PLACES[lang]) * len(TERMS[lang])


def suggest(lang: str, n: int = 4, rng: random.Random | None = None) -> list[str]:
    """*n* distinct, clean suggestions in *lang* (English if unknown)."""
    lang = lang if lang in PLACES else "en"
    rng = rng or random.SystemRandom()
    out: list[str] = []
    used_places: set[str] = set()
    for _ in range(200):
        if len(out) >= n:
            break
        place, term = rng.choice(PLACES[lang]), rng.choice(TERMS[lang])
        if place in used_places:           # four different places: more variety
            continue
        number = rng.randint(2, 99) if rng.random() < 0.35 else None
        name = _compose(lang, place, term, number)
        if len(name) > MAX_LEN or not is_clean(name) or name in out:
            continue
        out.append(name)
        used_places.add(place)
    return out
