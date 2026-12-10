"""The operator's details for the legal pages (/impressum, /privacy, /terms).

They come from the environment, never from the code:

    LEGAL_NAME     the operator's full name
    LEGAL_ADDRESS  postal address; several lines (real line breaks, or "\\n"
                   or "|" between lines, for one-line dashboards)
    LEGAL_EMAIL    contact e-mail address

When one is missing, the pages show a visible "not configured" notice and,
in production, the admin dashboard shows a warning. The app still starts.
The facts the pages state are in docs/LEGAL-FACTS.md.
"""
from __future__ import annotations

import os
import re
from datetime import date

# The date the texts were last changed (shown as "Last updated").
LAST_UPDATED = date(2026, 12, 10)
VARS = ("LEGAL_NAME", "LEGAL_ADDRESS", "LEGAL_EMAIL")
KINDS = ("impressum", "privacy", "terms")
# The texts' languages: Arabic pages are in Modern Standard Arabic (the site's
# ar-TN interface around them stays in Derja).
TEXT_LANG = {"en": "en", "fr": "fr", "ar-TN": "ar"}


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def missing() -> list[str]:
    return [v for v in VARS if not _env(v)]


def operator() -> dict:
    lines = [ln.strip() for ln in re.split(r"\r?\n|\\n|\|", _env("LEGAL_ADDRESS")) if ln.strip()]
    return {"name": _env("LEGAL_NAME"), "address": lines, "email": _env("LEGAL_EMAIL"),
            "missing": missing(), "configured": not missing()}


def dashboard_warning() -> list[str] | None:
    """The variables to set, for the admin dashboard (production only)."""
    if not os.environ.get("RENDER"):
        return None
    return missing() or None
