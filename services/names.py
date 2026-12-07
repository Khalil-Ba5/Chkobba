"""services/names.py — Default display names and guest-avatar helpers.

Public surface
--------------
    format_player_number(n: int) -> str
        Formats a stable numeric player id (e.g. "#1042").

    ensure_default_display_name(guest_id: str) -> str
        Ensures the guest row exists and returns its default numeric name.

    avatar_color(guest_id: str) -> str
        Stable hex colour from guest_id.

    is_clean(name: str) -> bool
        Minimal profanity check for custom names.
"""

from __future__ import annotations

import hashlib
import re


def format_player_number(player_number: int) -> str:
    """Format a sequential player id for display (4+ digits when under 10k)."""
    n = int(player_number)
    if n < 1:
        n = 1
    return f"#{n:04d}" if n < 10000 else f"#{n}"


def random_guest_name() -> str:
    """A new guest's display name: "#" and 4 random digits (e.g. "#4821").

    Random, never sequential, and not unique (the guest id is the identity).
    """
    import secrets
    return f"#{secrets.randbelow(10000):04d}"


def ensure_default_display_name(guest_id: str, *, profile_setup_done: int = 1,
                                display_name: str | None = None) -> str:
    """Create guest if missing (named *display_name*, or "#" + 4 random digits); return display_name."""
    from models.guests import ensure_guest  # local import avoids app↔models cycles

    return ensure_guest(guest_id, display_name or random_guest_name(),
                        profile_setup_done=profile_setup_done)


def generate_display_name() -> str:
    """Deprecated: names are assigned per guest in the database. Use ensure_default_display_name."""
    raise RuntimeError(
        "generate_display_name() is obsolete; call ensure_default_display_name(guest_id) instead."
    )


# ---------------------------------------------------------------------------
# Avatar colour
# ---------------------------------------------------------------------------

# Every colour keeps white initials at 5:1 or better (WCAG AA).
_AVATAR_PALETTE: list[str] = [
    "#c0392b",
    "#b34700",
    "#8a6a00",
    "#1e7d45",
    "#0f7563",
    "#236fa0",
    "#8e44ad",
    "#2c3e50",
]


def avatar_color(guest_id: str) -> str:
    """Return a stable hex colour for *guest_id* (deterministic, 8-colour palette)."""
    digest = int(hashlib.md5(guest_id.encode(), usedforsecurity=False).hexdigest()[:8], 16)
    return _AVATAR_PALETTE[digest % len(_AVATAR_PALETTE)]


# ---------------------------------------------------------------------------
# Profanity filter  (intentionally minimal)
# ---------------------------------------------------------------------------

_BLOCKED: frozenset[str] = frozenset({
    "fuck", "shit", "ass", "bitch", "cunt", "dick", "pussy",
    "cock", "whore", "slut", "nigger", "faggot",
})


def is_clean(name: str) -> bool:
    """Return True when *name* is free of blocked words and HTML brackets.

    Words are matched whole, so names like "Hassan" are allowed.
    """
    if "<" in name or ">" in name:
        return False
    words = re.findall(r"[a-z]+", name.lower())
    if any(w in _BLOCKED for w in words):
        return False
    # Words the admin added (services/settings.py), any script, whole words.
    from services.settings import blocklist
    extra = set(blocklist())
    return not extra or not any(w in extra for w in re.findall(r"\w+", name.lower()))
