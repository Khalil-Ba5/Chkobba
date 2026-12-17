"""How long a player who lost the connection keeps their seat: one setting.

- a game with strangers (random 1v1, a public lobby table, an online 2v2): 30 s;
- a game with friends (an invite link, a friends 2v2 table): 90 s.

Until then the others see the time left and the turn clock waits.  When the
window runs out the computer takes the seat, and only then does the game count
as left (leaver 0, the other side 3: services/leaderboard).  A player back in
time is never scored as a forfeit.

The pages get the window from the server (``player_disconnected`` and the
2v2 view carry the seconds left; the "Quitter" confirmation reads
``window_for``), so no text hard-codes a number.

CHKOBBA_RECONNECT_RANDOM_S / CHKOBBA_RECONNECT_FRIENDS_S override the two
values (chaos tests use short windows).
"""
from __future__ import annotations

import os

RANDOM_S = int(os.environ.get("CHKOBBA_RECONNECT_RANDOM_S", "30"))
FRIENDS_S = int(os.environ.get("CHKOBBA_RECONNECT_FRIENDS_S", "90"))


def is_friends(blob: dict | None) -> bool:
    """A table the players set up together (an invite), not one they were matched to."""
    if not blob:
        return False
    if blob.get("mode") == "2v2":
        return blob.get("kind") == "friends"
    return blob.get("source", "friends") == "friends"


def window(blob: dict | None) -> int:
    """Seconds a disconnected player keeps their seat in this room."""
    return FRIENDS_S if is_friends(blob) else RANDOM_S


def windows() -> dict:
    """Both values, for the pages (the "Quitter" confirmation, the help)."""
    return {"random": RANDOM_S, "friends": FRIENDS_S}
