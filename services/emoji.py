"""The 3D icons of the game areas (Fluent Emoji by Microsoft, MIT licence):
ui/static/img/emoji/<key>.webp, 128 px. Only the files listed here are in
the repository; the licence is ui/static/img/emoji/LICENSE.md and the credit
is on the legal notice page. Utility actions (close, back, settings, copy,
edit) keep the line icons of partials/icons.html.

Templates: {% from 'partials/emoji.html' import emoji %}{{ emoji('trophy', 32) }}.
Scripts: window.CHK_EMOJI[key] (partials/game_ui_head.html), a versioned URL.
"""
from __future__ import annotations

# key → what it stands for (Fluent Emoji name in brackets)
EMOJI: dict[str, str] = {
    "zap": "play online (High voltage)",
    "friends": "friends, the friends tile and button (Handshake)",
    "bots": "games against bots (Robot)",
    "trophy": "a win, the first goal (Trophy)",
    "chkobba": "a Chkobba: the table swept (Broom)",
    "haya": "the 7aya, the seven of diamonds (Diamond suit)",
    "xp": "XP (Glowing star)",
    "streak": "a winning streak (Fire)",
    "goals": "goals (Bullseye)",
    "cafe": "the Café regular badge (Hot beverage)",
    "founder": "the Founder reward (Crown)",
    "sound-on": "sound on (Speaker high volume)",
    "sound-off": "sound off (Muted speaker)",
    "games": "games played (Video game)",
    "winrate": "win rate (Chart increasing)",
    "medal": "best streak (Sports medal)",
    "calendar": "member since (Calendar)",
    "party": "level up, the reward moment (Party popper)",
    "pensive": "a loss (Pensive face)",
    "gift": "rewards to claim (Wrapped gift)",
    "bermila": "bermilas: the most cards (Joker)",
}


def path(key: str) -> str:
    """The static path of an icon ("img/emoji/trophy.webp")."""
    if key not in EMOJI:
        raise KeyError(f"unknown emoji {key!r}")
    return f"img/emoji/{key}.webp"
