"""Saved accounts: sign-in methods linked to a guest (docs/ACCOUNTS.md).

The guest stays the identity: linking the first method makes that guest a
saved account, and its name, stats, history and friends do not move. A
guest may have several methods: Google, Facebook (Apple later) and a
recovery code (services/recovery.py).

What is stored for a provider: its user id ("subject") and the e-mail it
gave (for recovery and account messages). Never its access token, the
person's real name or the photo's URL. The photo is stored only when the
player chooses it (player_photos: 128×128 WebP, served by us).

    methods(guest_id)            -> [{"method", "email", "created_at"}]
    is_saved(guest_id)           -> bool
    find(provider, subject)      -> guest_id | None
    link(guest_id, provider, subject, email)  -> "linked" | "already" | "taken"
    unlink(guest_id, method)     -> "ok" | "last_method" | "not_linked"
    merge(src, dst)              -> what moved (stats, history, friends combined)
    forget(conn, guest_id)       -> account deletion: links, code and photo go
"""
from __future__ import annotations

import base64
import io
import logging
import secrets
from datetime import datetime, timezone

from models.db import get_connection

logger = logging.getLogger(__name__)

PROVIDERS = ("google", "facebook", "apple")
RECOVERY = "recovery"
METHODS = PROVIDERS + (RECOVERY,)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _audit(action: str, guest_id: str, *, detail=None, conn=None, admin: str = "player") -> None:
    from models import admin as A
    A.audit(admin, action, target_type="player", target_id=guest_id, detail=detail, conn=conn)


def mask_email(email: str | None) -> str:
    """"k•••@gmail.com": enough for the player to recognise it, on their own page only."""
    if not email or "@" not in email:
        return ""
    user, _, domain = email.partition("@")
    return f"{user[:1]}•••@{domain}"


# ── Methods ──────────────────────────────────────────────────────────────────

def methods(guest_id: str) -> list[dict]:
    if not guest_id:
        return []
    conn = get_connection()
    try:
        rows = [{"method": r["provider"], "email": r["email"], "created_at": r["created_at"]}
                for r in conn.execute("SELECT provider, email, created_at FROM account_links "
                                      "WHERE guest_id = ? ORDER BY id", (guest_id,))]
        rc = conn.execute("SELECT created_at FROM recovery_codes WHERE guest_id = ?", (guest_id,)).fetchone()
        if rc:
            rows.append({"method": RECOVERY, "email": None, "created_at": rc["created_at"]})
        return rows
    finally:
        conn.close()


def method_names(guest_id: str) -> list[str]:
    return [m["method"] for m in methods(guest_id)]


def is_saved(guest_id: str) -> bool:
    return bool(guest_id) and bool(methods(guest_id))


# ── The reward for saving: +100 XP and the "Founder" frame ──────────────────

def grant_founder(conn, guest_id: str) -> bool:
    """In the transaction that adds a save method: the reward, once per account
    (player_goals' primary key; merge() keeps one). True when granted now."""
    from services.stats import FOUNDER
    cur = conn.execute("INSERT INTO player_goals (guest_id, goal, achieved_at) VALUES (?, ?, ?) "
                       "ON CONFLICT DO NOTHING", (guest_id, FOUNDER, _now()))
    if cur.rowcount:
        _audit("account_reward", guest_id, detail={"reward": FOUNDER}, conn=conn)
    return bool(cur.rowcount)


def has_founder(guest_id: str) -> bool:
    from services.stats import FOUNDER
    if not guest_id:
        return False
    conn = get_connection()
    try:
        return conn.execute("SELECT 1 FROM player_goals WHERE guest_id = ? AND goal = ?",
                            (guest_id, FOUNDER)).fetchone() is not None
    finally:
        conn.close()


def find(provider: str, subject: str) -> str | None:
    """The guest this provider account is linked to (a deleted one counts as none)."""
    if provider not in PROVIDERS or not subject:
        return None
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT l.guest_id FROM account_links l JOIN guests g ON g.guest_id = l.guest_id "
            "WHERE l.provider = ? AND l.subject = ? AND g.deleted_at IS NULL", (provider, str(subject))).fetchone()
        return row["guest_id"] if row else None
    finally:
        conn.close()


def link(guest_id: str, provider: str, subject: str, email: str | None) -> str:
    """Link a provider account to *guest_id*.

    "linked": done (the first method makes the guest a saved account);
    "already": it was already linked to this guest (the e-mail is refreshed);
    "taken": it belongs to another saved account (sign in to that one instead).
    """
    if provider not in PROVIDERS or not subject or not guest_id:
        raise ValueError("bad link")
    subject, email = str(subject)[:255], (email or None) and str(email)[:255]
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT guest_id FROM account_links WHERE provider = ? AND subject = ?",
                           (provider, subject)).fetchone()
        if row and row["guest_id"] != guest_id:
            conn.rollback()
            return "taken"
        if row:
            conn.execute("UPDATE account_links SET email = ?, last_login_at = ? WHERE provider = ? AND subject = ?",
                         (email, _now(), provider, subject))
            conn.commit()
            return "already"
        # One account per provider per guest: a second Google replaces nothing, it is refused.
        if conn.execute("SELECT 1 FROM account_links WHERE guest_id = ? AND provider = ?",
                        (guest_id, provider)).fetchone():
            conn.rollback()
            return "other_linked"
        conn.execute("INSERT INTO account_links (guest_id, provider, subject, email, created_at, last_login_at) "
                     "VALUES (?, ?, ?, ?, ?, ?)", (guest_id, provider, subject, email, _now(), _now()))
        _audit("account_link", guest_id, detail={"method": provider}, conn=conn)
        grant_founder(conn, guest_id)
        conn.commit()
        logger.info("[account] %.8s linked %s", guest_id, provider)
        return "linked"
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def touch_login(provider: str, subject: str) -> None:
    conn = get_connection()
    try:
        conn.execute("UPDATE account_links SET last_login_at = ? WHERE provider = ? AND subject = ?",
                     (_now(), provider, str(subject)))
        conn.commit()
    finally:
        conn.close()


def unlink(guest_id: str, method: str, *, by: str = "player") -> str:
    """Remove one method, only when another remains. The photo taken from that
    provider goes with it, and so does the email stored with it (each method
    keeps its own). *by*: who asked, for the audit log ("facebook": its data
    deletion request)."""
    if method not in METHODS:
        return "not_linked"
    have = method_names(guest_id)
    if method not in have:
        return "not_linked"
    if len(have) < 2:
        return "last_method"
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        if method == RECOVERY:
            conn.execute("DELETE FROM recovery_codes WHERE guest_id = ?", (guest_id,))
        else:
            conn.execute("DELETE FROM account_links WHERE guest_id = ? AND provider = ?", (guest_id, method))
            row = conn.execute("SELECT provider FROM player_photos WHERE guest_id = ?", (guest_id,)).fetchone()
            if row and row["provider"] == method:
                _delete_photo(conn, guest_id)
        _audit("account_unlink", guest_id, detail={"method": method}, conn=conn, admin=by)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    logger.info("[account] %.8s unlinked %s", guest_id, method)
    return "ok"


def forget(conn, guest_id: str) -> None:
    """Account deletion (services/moderation.delete_account), in its transaction."""
    conn.execute("DELETE FROM account_links WHERE guest_id = ?", (guest_id,))
    conn.execute("DELETE FROM recovery_codes WHERE guest_id = ?", (guest_id,))
    conn.execute("DELETE FROM player_photos WHERE guest_id = ?", (guest_id,))
    from services import transfer
    transfer.forget(conn, guest_id)


# ── Provider photo (only when chosen) ────────────────────────────────────────

PHOTO_KEY_PREFIX = "photo:"
PHOTO_SIZE = 128
PHOTO_MAX_BYTES = 5 * 1024 * 1024
# Where a provider's photo may be downloaded from (https only): no other host,
# so a forged URL cannot make the server fetch anything else.
PHOTO_HOSTS = (".googleusercontent.com", ".fbcdn.net", ".fbsbx.com", "graph.facebook.com")


def is_photo_key(key: str | None) -> bool:
    return bool(key) and key.startswith(PHOTO_KEY_PREFIX) and len(key) == len(PHOTO_KEY_PREFIX) + 16 \
        and all(c in "0123456789abcdef" for c in key[len(PHOTO_KEY_PREFIX):])


def photo_host_ok(url: str) -> bool:
    from urllib.parse import urlsplit
    try:
        u = urlsplit(url or "")
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    return u.scheme == "https" and bool(host) and any(
        host == h.lstrip(".") or host.endswith(h) if h.startswith(".") else host == h for h in PHOTO_HOSTS)


def fetch_photo(url: str, http=None) -> bytes | None:
    """Download the provider photo once (allowed hosts only, 5 MB at most)."""
    if not photo_host_ok(url):
        return None
    from services import oauth
    try:
        status, body = (http or oauth.http_get_bytes)(url, PHOTO_MAX_BYTES)
    except Exception:
        logger.warning("[account] photo download failed")
        return None
    return body if status == 200 and body else None


def make_webp(raw: bytes) -> bytes | None:
    """Centre square, 128×128, WebP. None when it is not a usable picture."""
    try:
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = 25_000_000
        with Image.open(io.BytesIO(raw)) as im:
            if im.format not in ("JPEG", "PNG", "WEBP", "GIF"):
                return None
            im = im.convert("RGB")
            w, h = im.size
            side = min(w, h)
            im = im.crop(((w - side) // 2, (h - side) // 2, (w - side) // 2 + side, (h - side) // 2 + side))
            im = im.resize((PHOTO_SIZE, PHOTO_SIZE), Image.LANCZOS)
            out = io.BytesIO()
            im.save(out, "WEBP", quality=82, method=4)
            return out.getvalue()
    except Exception:
        logger.info("[account] not a usable picture")
        return None


def is_initials_picture(data: bytes) -> bool:
    """A provider's own "no photo" picture: a letter in white on a flat colour
    (Google gives one to every account without a photo). Such a picture is
    never shown: a drawn one takes its place (ui/app.py player_photo). True
    only when nearly every pixel lies between one flat colour and white, the
    colour fills most of it and the white a small part: a real photo does not."""
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            px = list(im.convert("RGB").resize((64, 64), Image.NEAREST).getdata())
        buckets: dict = {}
        for p in px:
            buckets.setdefault((p[0] >> 4, p[1] >> 4, p[2] >> 4), []).append(p)
        main = max(buckets.values(), key=len)
        bg = [sum(c) / len(main) for c in zip(*main)]
        to_white = [255 - c for c in bg]
        length = sum(d * d for d in to_white)
        if length < 60 ** 2:                              # the flat colour is nearly white
            return False
        flat = white = between = 0
        for p in px:
            t = max(0.0, min(1.0, sum((v - b) * d for v, b, d in zip(p, bg, to_white)) / length))
            if sum((v - b - t * d) ** 2 for v, b, d in zip(p, bg, to_white)) <= 30 ** 2:
                between += 1
                flat += t < .1
                white += t > .85
        n = len(px)
        return between >= .98 * n and flat >= .55 * n and .03 * n <= white <= .35 * n
    except Exception:
        return False


def save_photo(guest_id: str, provider: str, webp: bytes) -> str:
    """Store the photo and show it (the current picture is kept to go back to)."""
    photo_id = secrets.token_hex(8)
    key = PHOTO_KEY_PREFIX + photo_id
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        g = conn.execute("SELECT avatar_key FROM guests WHERE guest_id = ?", (guest_id,)).fetchone()
        prev = g["avatar_key"] if g and not is_photo_key(g["avatar_key"]) else None
        old = conn.execute("SELECT prev_avatar_key FROM player_photos WHERE guest_id = ?", (guest_id,)).fetchone()
        if old and not prev:
            prev = old["prev_avatar_key"]
        conn.execute("DELETE FROM player_photos WHERE guest_id = ?", (guest_id,))
        conn.execute("INSERT INTO player_photos (guest_id, photo_id, provider, webp_b64, prev_avatar_key, created_at) "
                     "VALUES (?, ?, ?, ?, ?, ?)",
                     (guest_id, photo_id, provider, base64.b64encode(webp).decode("ascii"), prev, _now()))
        conn.execute("UPDATE guests SET avatar_key = ?, gender = 'neutral' WHERE guest_id = ?", (key, guest_id))
        _audit("account_photo_on", guest_id, detail={"provider": provider}, conn=conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return key


def photo(guest_id: str) -> dict | None:
    """{photo_id, provider, key, in_use} for the player's stored photo, or None."""
    conn = get_connection()
    try:
        row = conn.execute("SELECT p.photo_id, p.provider, g.avatar_key FROM player_photos p "
                           "JOIN guests g ON g.guest_id = p.guest_id WHERE p.guest_id = ?", (guest_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    key = PHOTO_KEY_PREFIX + row["photo_id"]
    return {"photo_id": row["photo_id"], "provider": row["provider"], "key": key, "in_use": row["avatar_key"] == key}


def photo_bytes(photo_id: str, viewer: str | None = None) -> tuple[bytes, bool] | None:
    """(the WebP, shown to everyone?). A stored photo that isn't shown (only
    photos turned off before turning off deleted them) is served to that
    player only, to no one else."""
    if not photo_id or len(photo_id) != 16:
        return None
    conn = get_connection()
    try:
        row = conn.execute("SELECT p.webp_b64, p.guest_id, g.avatar_key FROM player_photos p "
                           "JOIN guests g ON g.guest_id = p.guest_id WHERE p.photo_id = ?", (photo_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    shown = row["avatar_key"] == PHOTO_KEY_PREFIX + photo_id
    if not shown and viewer != row["guest_id"]:
        return None
    return base64.b64decode(row["webp_b64"]), shown


def use_photo(guest_id: str, on: bool) -> str | None:
    """Show the stored photo, or turn it off: then the stored copy is deleted
    at once and the picture chosen before comes back (to use the photo again,
    the player signs in with the provider again). Returns the avatar key now
    shown (None when there is no stored photo)."""
    p = photo(guest_id)
    if not p:
        return None
    conn = get_connection()
    try:
        if on:
            key = p["key"]
            conn.execute("UPDATE guests SET avatar_key = ? WHERE guest_id = ?", (key, guest_id))
        else:
            conn.execute("BEGIN IMMEDIATE")
            _delete_photo(conn, guest_id)
            _audit("account_photo_off", guest_id, detail={"provider": p["provider"]}, conn=conn)
            row = conn.execute("SELECT avatar_key FROM guests WHERE guest_id = ?", (guest_id,)).fetchone()
            key = row["avatar_key"] if row else None
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return key


def _delete_photo(conn, guest_id: str) -> None:
    from services.avatars import DEFAULT_PLAYER_AVATAR_KEY
    row = conn.execute("SELECT photo_id, prev_avatar_key FROM player_photos WHERE guest_id = ?", (guest_id,)).fetchone()
    if not row:
        return
    conn.execute("DELETE FROM player_photos WHERE guest_id = ?", (guest_id,))
    conn.execute("UPDATE guests SET avatar_key = ? WHERE guest_id = ? AND avatar_key = ?",
                 (row["prev_avatar_key"] or DEFAULT_PLAYER_AVATAR_KEY, guest_id, PHOTO_KEY_PREFIX + row["photo_id"]))


def delete_photo(guest_id: str, *, conn=None) -> None:
    """The photo goes (unlink, admin "reset name and picture", account deletion,
    another picture chosen in the name popup)."""
    own = conn is None
    c = conn or get_connection()
    try:
        _delete_photo(c, guest_id)
        if own:
            c.commit()
    finally:
        if own:
            c.close()


# ── Merge: a guest's progress into a saved account ──────────────────────────

def merge(src: str, dst: str) -> dict:
    """Combine *src* (this browser's guest) into *dst* (the saved account).

    Moved: finished games (a game both played stays with *src*), first goals,
    friends and friend requests, settings *dst* had not set. The totals of
    *dst* are counted again from its whole history. Kept from *dst*: name and
    picture. *src* is left empty, marked merged_into = dst, and signed out.
    """
    from services.stats import CATEGORIES, apply_result
    if not src or not dst or src == dst:
        raise ValueError("bad merge")
    now = _now()
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        moved = conn.execute(
            "UPDATE player_matches SET guest_id = ? WHERE guest_id = ? AND match_key NOT IN "
            "(SELECT match_key FROM player_matches WHERE guest_id = ?)", (dst, src, dst)).rowcount
        # Totals again from the combined history, oldest first (as record_game counted them).
        conn.execute("DELETE FROM player_stats WHERE guest_id IN (?, ?)", (src, dst))
        for cat in CATEGORIES:
            t = None
            for r in conn.execute("SELECT result FROM player_matches WHERE guest_id = ? AND category = ? "
                                  "AND COALESCE(uncounted, 0) = 0 ORDER BY ended_at, id", (dst, cat)).fetchall():
                t = apply_result(t, r["result"])
            if t:
                conn.execute(
                    "INSERT INTO player_stats (guest_id, category, games, wins, losses, draws, current_streak, "
                    "best_streak, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (dst, cat, t["games"], t["wins"], t["losses"], t["draws"], t["current_streak"],
                     t["best_streak"], now))
        conn.execute("INSERT INTO player_goals (guest_id, goal, achieved_at) SELECT ?, goal, achieved_at "
                     "FROM player_goals WHERE guest_id = ? ON CONFLICT DO NOTHING", (dst, src))
        conn.execute("DELETE FROM player_goals WHERE guest_id = ?", (src,))
        conn.execute("INSERT INTO daily_claims (guest_id, day, xp, claimed_at) SELECT ?, day, xp, claimed_at "
                     "FROM daily_claims WHERE guest_id = ? ON CONFLICT DO NOTHING", (dst, src))
        conn.execute("DELETE FROM daily_claims WHERE guest_id = ?", (src,))
        from services import missions
        missions.merge(conn, src, dst)
        friends = [r[0] for r in conn.execute("SELECT friend_guest_id FROM guest_friends WHERE guest_id = ?", (src,))]
        for f in friends:
            if f in (src, dst):
                continue
            for a, b in ((dst, f), (f, dst)):
                conn.execute("INSERT INTO guest_friends (guest_id, friend_guest_id, created_at) VALUES (?, ?, ?) "
                             "ON CONFLICT DO NOTHING", (a, b, now))
        conn.execute("DELETE FROM guest_friends WHERE guest_id = ? OR friend_guest_id = ?", (src, src))
        for r in conn.execute("SELECT id, from_guest_id, to_guest_id FROM guest_friend_requests "
                              "WHERE (from_guest_id = ? OR to_guest_id = ?) AND status = 'pending'",
                              (src, src)).fetchall():
            a = dst if r["from_guest_id"] == src else r["from_guest_id"]
            b = dst if r["to_guest_id"] == src else r["to_guest_id"]
            if a != b and not conn.execute(
                    "SELECT 1 FROM guest_friends WHERE guest_id = ? AND friend_guest_id = ?", (a, b)).fetchone():
                conn.execute("INSERT INTO guest_friend_requests (from_guest_id, to_guest_id, status, created_at) "
                             "VALUES (?, ?, 'pending', ?) ON CONFLICT DO NOTHING", (a, b, now))
        conn.execute("DELETE FROM guest_friend_requests WHERE from_guest_id = ? OR to_guest_id = ?", (src, src))
        # Blocks (services/blocks.py): the ones src made, and the ones against src, now hold for dst.
        conn.execute("INSERT INTO player_blocks (blocker_id, blocked_id, created_at) SELECT ?, blocked_id, created_at "
                     "FROM player_blocks WHERE blocker_id = ? AND blocked_id <> ? ON CONFLICT DO NOTHING", (dst, src, dst))
        conn.execute("INSERT INTO player_blocks (blocker_id, blocked_id, created_at) SELECT blocker_id, ?, created_at "
                     "FROM player_blocks WHERE blocked_id = ? AND blocker_id <> ? ON CONFLICT DO NOTHING", (dst, src, dst))
        conn.execute("DELETE FROM player_blocks WHERE blocker_id = ? OR blocked_id = ?", (src, src))
        for sql in ("DELETE FROM guest_friends WHERE guest_id = ? AND friend_guest_id IN "
                    "(SELECT blocked_id FROM player_blocks WHERE blocker_id = ? UNION "
                    "SELECT blocker_id FROM player_blocks WHERE blocked_id = ?)",
                    "DELETE FROM guest_friends WHERE friend_guest_id = ? AND guest_id IN "
                    "(SELECT blocked_id FROM player_blocks WHERE blocker_id = ? UNION "
                    "SELECT blocker_id FROM player_blocks WHERE blocked_id = ?)",
                    "DELETE FROM guest_friend_requests WHERE (from_guest_id = ? AND to_guest_id IN "
                    "(SELECT blocker_id FROM player_blocks WHERE blocked_id = ?)) OR (to_guest_id = ? AND from_guest_id IN "
                    "(SELECT blocked_id FROM player_blocks WHERE blocker_id = ?))"):
            conn.execute(sql, (dst, dst, dst) if sql.count("?") == 3 else (dst, dst, dst, dst))
        conn.execute("INSERT INTO player_prefs (guest_id, key, value, updated_at) SELECT ?, key, value, updated_at "
                     "FROM player_prefs WHERE guest_id = ? ON CONFLICT DO NOTHING", (dst, src))
        conn.execute("DELETE FROM player_prefs WHERE guest_id = ?", (src,))
        conn.execute("UPDATE guests SET merged_into = ? WHERE guest_id = ?", (dst, src))
        conn.execute("DELETE FROM guest_tokens WHERE guest_id = ?", (src,))
        from models import identity
        identity.forget_guest(src)
        out = {"games": moved, "friends": len([f for f in friends if f not in (src, dst)])}
        from models import admin as A
        A.audit("player", "account_merge", target_type="player", target_id=dst,
                detail={"from": src, **out}, conn=conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    logger.info("[account] %.8s merged into %.8s (%d games)", src, dst, out["games"])
    return out
