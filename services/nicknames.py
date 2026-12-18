"""Nickname suggestions for the profile popup.

Gender-neutral only: a Tunisian place and a card or café word, sometimes
with a number ("Djerba Dinari", "Kairouan Karta 27", "Sousse Kahwa",
"Carthage Bambalouni"), or the 7aya with a number only ("7aya 27"). No
personal names and no gendered words (no King, Lion, Prince...). Every
suggestion goes through the same filter as typed names (services.names).

    suggest(lang, n=4) -> n distinct names in that language
    with_first_name(names, first) -> the provider's first name first (only
        the first word; never the full name), when the filters allow it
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
# The game's own words (locales/GLOSSARY.md) and the café's (coffee, tea,
# the bambalouni doughnut): none of them is gendered, none is a person.
TERMS = {
    "en": ["Chkobba", "7aya", "Dinari", "Karta", "Bermila", "Kahwa", "Tey", "Bambalouni"],
    "fr": ["Chkobba", "7aya", "Dinari", "Karta", "Bermila", "Kahwa", "Tey", "Bambalouni"],
    "ar-TN": ["شكبّة", "حيّة", "ديناري", "كارطة", "برميلة", "قهوة", "تاي", "بمبالوني"],
}


# The 7aya (7♦) never goes with a place ("7aya Sfax" reads badly): it only
# takes a number, "7aya 27" / "حيّة 27".
NUMBER_ONLY = {"en": "7aya", "fr": "7aya", "ar-TN": "حيّة"}


def _compose(lang: str, place: str, term: str, number: int | None) -> str:
    if term == NUMBER_ONLY[lang]:
        return f"{term} {number if number is not None else 7}"
    # Derja puts the game word first ("ديناري جربة"), as in "Dinari of Djerba".
    name = f"{term} {place}" if lang == "ar-TN" else f"{place} {term}"
    return f"{name} {number}" if number is not None else name


def combinations(lang: str) -> int:
    """How many place + word pairs a language has (numbers and the 7aya not counted)."""
    lang = lang if lang in PLACES else "en"
    return len(PLACES[lang]) * (len(TERMS[lang]) - 1)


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
        number_only = term == NUMBER_ONLY[lang]
        if number_only and any(n.startswith(term + " ") for n in out):
            continue                       # one 7aya at most
        if not number_only and place in used_places:   # four different places: more variety
            continue
        if number_only:
            number = rng.randint(2, 99)
        else:
            number = rng.randint(2, 99) if rng.random() < 0.35 else None
        name = _compose(lang, place, term, number)
        if len(name) > MAX_LEN or not is_clean(name) or name in out:
            continue
        out.append(name)
        if not number_only:
            used_places.add(place)
    return out


def with_first_name(names: list[str], first_name: str | None) -> list[str]:
    """Put the first name the provider gave (Google, Facebook) first among the
    suggestions: its first word only, never the full name, and only when the
    name filter and the bots' reserved names allow it. The list keeps its length."""
    from services.names import is_reserved
    word = (first_name or "").strip().split()[0][:MAX_LEN] if (first_name or "").strip() else ""
    if not word or not is_clean(word) or is_reserved(word) or word in names:
        return names
    return [word] + names[:max(0, len(names) - 1)]
