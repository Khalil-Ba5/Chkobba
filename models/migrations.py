"""Ordered, additive schema migrations.

Each migration runs once, inside one transaction, and is recorded in
``schema_migrations``. Migrations only add tables, columns, indexes or rows:
they never drop or delete player data. Add new ones at the end of MIGRATIONS
with the next number; never edit one that has shipped.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def _columns(cur, table: str) -> set[str]:
    from models.dbapi import table_columns
    return table_columns(cur.connection, table)


def _m0001_player_stats(cur: sqlite3.Cursor) -> None:
    """Per-player match history and running totals, split online / vs bots."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS player_matches (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            guest_id    TEXT    NOT NULL,
            match_key   TEXT    NOT NULL,          -- room id + match start; one row per player per match
            mode        TEXT    NOT NULL,          -- '1v1' | 'solo' | '2v2'
            category    TEXT    NOT NULL CHECK (category IN ('online', 'bot')),
            opponents   TEXT    NOT NULL DEFAULT '[]',   -- JSON list of display names
            my_score    INTEGER,
            opp_score   INTEGER,
            result      TEXT    NOT NULL CHECK (result IN ('W', 'L', 'D')),
            abandoned   INTEGER NOT NULL DEFAULT 0,      -- 1: this player left (counted as a loss)
            forfeit_win INTEGER NOT NULL DEFAULT 0,      -- 1: won because the opponent left
            duration_s  INTEGER,
            ended_at    TEXT    NOT NULL,
            UNIQUE (guest_id, match_key)
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_player_matches_guest ON player_matches(guest_id, ended_at DESC)")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS player_stats (
            guest_id       TEXT    NOT NULL,
            category       TEXT    NOT NULL CHECK (category IN ('online', 'bot')),
            games          INTEGER NOT NULL DEFAULT 0,
            wins           INTEGER NOT NULL DEFAULT 0,
            losses         INTEGER NOT NULL DEFAULT 0,
            draws          INTEGER NOT NULL DEFAULT 0,
            current_streak INTEGER NOT NULL DEFAULT 0,
            best_streak    INTEGER NOT NULL DEFAULT 0,
            updated_at     TEXT    NOT NULL,
            PRIMARY KEY (guest_id, category)
        )
    """)

    # Backfill from the existing match log (mp_matches is left untouched).
    from models.dbapi import table_exists
    if not table_exists(cur.connection, "mp_matches"):
        return
    from services.stats import apply_result
    totals: dict[tuple[str, str], dict] = {}
    rows = cur.execute(
        "SELECT room_id, mode, players_json, scores_json, winner, was_forfeit, ended_at "
        "FROM mp_matches ORDER BY id").fetchall()
    for room_id, mode, players_json, scores_json, winner, was_forfeit, ended_at in rows:
        try:
            players = json.loads(players_json or "[]")
            scores = json.loads(scores_json or "[]")
        except ValueError:
            continue
        category = "online" if mode == "1v1" else "bot"
        for p in players:
            gid = p.get("guest_id") or ""
            if not gid or gid == "bot":
                continue
            seat = int(p.get("seat") or 0)
            result = "D" if winner is None else ("W" if winner == gid else "L")
            others = [q.get("display_name") or "?" for q in players if q.get("guest_id") != gid]
            cur.execute(
                "INSERT INTO player_matches (guest_id, match_key, mode, category, opponents, "
                "my_score, opp_score, result, abandoned, forfeit_win, duration_s, ended_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, NULL, ?) ON CONFLICT DO NOTHING",
                (gid, "mp:" + room_id, mode, category, json.dumps(others),
                 scores[seat % 2] if len(scores) > 1 else None,
                 scores[(seat + 1) % 2] if len(scores) > 1 else None,
                 result, 1 if (was_forfeit and result == "W") else 0,
                 ended_at or datetime.now(timezone.utc).isoformat()))
            if cur.rowcount:
                key = (gid, category)
                totals[key] = apply_result(totals.get(key), result)
    now = datetime.now(timezone.utc).isoformat()
    for (gid, category), t in totals.items():
        cur.execute(
            "INSERT INTO player_stats (guest_id, category, games, wins, losses, draws, "
            "current_streak, best_streak, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (guest_id, category) DO UPDATE SET games = excluded.games, wins = excluded.wins, "
            "losses = excluded.losses, draws = excluded.draws, current_streak = excluded.current_streak, "
            "best_streak = excluded.best_streak, updated_at = excluded.updated_at",
            (gid, category, t["games"], t["wins"], t["losses"], t["draws"],
             t["current_streak"], t["best_streak"], now))
    logger.info("migration 0001: backfilled %d matches for %d player/category pairs", len(rows), len(totals))


def _m0002_guest_locale(cur: sqlite3.Cursor) -> None:
    """The player's chosen language (en, fr, ar-TN); NULL = not chosen yet."""
    cols = _columns(cur, "guests")
    if not cols:              # no guests table in this database (tests): nothing to add
        return
    if "locale" not in cols:
        cur.execute("ALTER TABLE guests ADD COLUMN locale TEXT")


def _m0003_guest_tokens(cur: sqlite3.Cursor) -> None:
    """Guest identity tokens for the chk_id cookie, stored hashed (models/identity.py).
    Existing guests get theirs on their next visit (exchanged from the old session)."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS guest_tokens (
            token_hash TEXT PRIMARY KEY,           -- SHA-256 of the cookie value
            guest_id   TEXT NOT NULL,
            created_at TEXT NOT NULL,
            renewed_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_guest_tokens_guest ON guest_tokens(guest_id)")


def _m0004_guest_gender(cur: sqlite3.Cursor) -> None:
    """Grammatical gender from the chosen picture: male / female / neutral.

    Existing players start neutral, except those who picked the woman's
    portrait. The man's portrait was everyone's default, so it says nothing.
    """
    cols = _columns(cur, "guests")
    if not cols:
        return
    if "gender" not in cols:
        cur.execute("ALTER TABLE guests ADD COLUMN gender TEXT NOT NULL DEFAULT 'neutral'")
    cur.execute("UPDATE guests SET gender = 'female' WHERE avatar_key = 'female'")


def _m0005_rules_banner(cur: sqlite3.Cursor) -> None:
    """First-visit banner ("Do you know how to play?"): 1 once dismissed.
    Players who already existed are not first-time visitors: theirs is done."""
    cols = _columns(cur, "guests")
    if not cols:
        return
    if "rules_banner_done" not in cols:
        cur.execute("ALTER TABLE guests ADD COLUMN rules_banner_done INTEGER NOT NULL DEFAULT 0")
        cur.execute("UPDATE guests SET rules_banner_done = 1")


def _m0006_partner_left(cur: sqlite3.Cursor) -> None:
    """2v2 history: 1 when this player's partner left the match (a bot took the seat)."""
    cols = _columns(cur, "player_matches")
    if cols and "partner_left" not in cols:
        cur.execute("ALTER TABLE player_matches ADD COLUMN partner_left INTEGER NOT NULL DEFAULT 0")


# ── Admin area (0007 onwards) ───────────────────────────────────────────────
# Written in SQL that SQLite and Postgres both accept: TEXT / INTEGER columns,
# ISO-8601 UTC times as TEXT (compared as strings), no SQLite-only functions.
# Only the auto-numbered id differs; _id_column() picks it per database.

def _is_sqlite(cur) -> bool:
    return isinstance(cur, sqlite3.Cursor)


def _id_column(cur) -> str:
    return "INTEGER PRIMARY KEY AUTOINCREMENT" if _is_sqlite(cur) else "BIGSERIAL PRIMARY KEY"


def _add_column(cur, table: str, column: str, ddl: str) -> None:
    """Add a column if the table exists and lacks it (Postgres: IF NOT EXISTS)."""
    if not _is_sqlite(cur):
        cur.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {ddl}")
        return
    cols = _columns(cur, table)
    if cols and column not in cols:          # no table at all (tests): nothing to add
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def _m0007_admin_core(cur) -> None:
    """Admin sessions, the append-only audit log and admin settings."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS admin_sessions (
            token_hash   TEXT PRIMARY KEY,         -- SHA-256 of the chk_admin cookie
            username     TEXT NOT NULL,
            role         TEXT NOT NULL,            -- 'owner' (later: 'moderator')
            stage        TEXT NOT NULL,            -- 'pending' (password given) | 'active'
            password_ok  INTEGER NOT NULL DEFAULT 0,
            csrf         TEXT NOT NULL,
            created_at   TEXT NOT NULL,
            last_seen_at TEXT NOT NULL
        )
    """)
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS admin_audit (
            id          {_id_column(cur)},
            at          TEXT NOT NULL,
            admin       TEXT NOT NULL,             -- admin username, or the name tried at login
            action      TEXT NOT NULL,
            target_type TEXT,                      -- 'player' | 'game' | 'report' | 'setting' | ...
            target_id   TEXT,
            reason      TEXT,
            old_value   TEXT,
            new_value   TEXT,
            ip          TEXT,                      -- the admin's IP (players' IPs are never stored)
            detail      TEXT
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_admin_audit_at ON admin_audit(at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_admin_audit_target ON admin_audit(target_type, target_id)")
    if _is_sqlite(cur):
        # Append-only, enforced by the database itself.
        cur.execute("""
            CREATE TRIGGER IF NOT EXISTS admin_audit_no_update BEFORE UPDATE ON admin_audit
            BEGIN SELECT RAISE(ABORT, 'admin_audit is append-only'); END
        """)
        cur.execute("""
            CREATE TRIGGER IF NOT EXISTS admin_audit_no_delete BEFORE DELETE ON admin_audit
            BEGIN SELECT RAISE(ABORT, 'admin_audit is append-only'); END
        """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS admin_settings (
            key        TEXT PRIMARY KEY,
            value      TEXT NOT NULL,              -- JSON
            updated_at TEXT NOT NULL,
            updated_by TEXT
        )
    """)


def _m0008_player_activity(cur) -> None:
    """When players were last seen, which days they were active (no IPs, no
    times of day), and test accounts (left out of numbers and leaderboards)."""
    _add_column(cur, "guests", "last_seen_at", "TEXT")
    _add_column(cur, "guests", "is_test", "INTEGER NOT NULL DEFAULT 0")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS player_activity (
            day      TEXT NOT NULL,              -- YYYY-MM-DD (UTC)
            guest_id TEXT NOT NULL,
            PRIMARY KEY (day, guest_id)
        )
    """)


def _m0009_moderation(cur) -> None:
    """Bans and mutes, name changes, and deleted accounts (GDPR)."""
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS sanctions (
            id          {_id_column(cur)},
            guest_id    TEXT NOT NULL,
            kind        TEXT NOT NULL CHECK (kind IN ('ban', 'mute')),
            category    TEXT NOT NULL,             -- reason category shown to the player
            reason      TEXT NOT NULL,             -- the admin's note (admins only)
            starts_at   TEXT NOT NULL,
            ends_at     TEXT,                      -- NULL: permanent
            created_by  TEXT NOT NULL,
            created_at  TEXT NOT NULL,
            lifted_at   TEXT,
            lifted_by   TEXT,
            lift_reason TEXT
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_sanctions_guest ON sanctions(guest_id, kind)")
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS name_history (
            id         {_id_column(cur)},
            guest_id   TEXT NOT NULL,
            old_name   TEXT,
            new_name   TEXT NOT NULL,
            changed_by TEXT,                        -- NULL: the player; else the admin's name
            changed_at TEXT NOT NULL
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_name_history_guest ON name_history(guest_id, changed_at)")
    _add_column(cur, "guests", "deleted_at", "TEXT")


def _m0010_reports(cur) -> None:
    """Reports by players about players. ``evidence`` (the reported name and
    the game's last chat lines, JSON) is emptied 90 days after the report."""
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS reports (
            id              {_id_column(cur)},
            reporter_id     TEXT NOT NULL,
            reported_id     TEXT NOT NULL,
            reason          TEXT NOT NULL CHECK (reason IN
                                ('offensive_name', 'abusive_chat', 'cheating', 'leaving', 'other')),
            text            TEXT,
            game_id         TEXT,
            evidence        TEXT,
            evidence_until  TEXT,
            status          TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved', 'dismissed')),
            created_at      TEXT NOT NULL,
            resolved_at     TEXT,
            resolved_by     TEXT,
            resolution      TEXT,
            action          TEXT
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_reports_status ON reports(status, id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_reports_reported ON reports(reported_id, status)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_reports_reporter ON reports(reporter_id, created_at)")


def _m0011_announcements(cur) -> None:
    """Banners for every player (text per language), shown between starts_at and ends_at."""
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS announcements (
            id          {_id_column(cur)},
            text_en     TEXT NOT NULL,
            text_fr     TEXT NOT NULL,
            text_ar     TEXT NOT NULL,
            kind        TEXT NOT NULL CHECK (kind IN ('info', 'warning')),
            starts_at   TEXT NOT NULL,
            ends_at     TEXT,                       -- NULL: until ended by an admin
            created_by  TEXT NOT NULL,
            created_at  TEXT NOT NULL,
            ended_at    TEXT,
            ended_by    TEXT
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_announcements_live ON announcements(ended_at, starts_at)")


def _m0012_postgres_audit_guard(cur) -> None:
    """Postgres: the audit log is append-only there too (SQLite got its triggers in 0007)."""
    if _is_sqlite(cur):
        return
    cur.execute("""
        CREATE OR REPLACE FUNCTION admin_audit_append_only() RETURNS trigger AS $$
        BEGIN RAISE EXCEPTION 'admin_audit is append-only'; END
        $$ LANGUAGE plpgsql
    """)
    cur.execute("DROP TRIGGER IF EXISTS admin_audit_no_change ON admin_audit")
    cur.execute("""
        CREATE TRIGGER admin_audit_no_change BEFORE UPDATE OR DELETE ON admin_audit
        FOR EACH ROW EXECUTE FUNCTION admin_audit_append_only()
    """)


def _m0013_game_rooms(cur) -> None:
    """Running games, saved after every change so they survive a server restart
    (services/game_store.py, PersistentGameStore). One JSON blob per room."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS game_rooms (
            room_id     TEXT PRIMARY KEY,
            blob        TEXT NOT NULL,
            saved_at    DOUBLE PRECISION NOT NULL,
            expires_at  DOUBLE PRECISION NOT NULL
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_game_rooms_expires ON game_rooms(expires_at)")


def _m0014_goals_feats_prefs(cur) -> None:
    """Home page "first goals", Chkobba stats per match, and per-player settings.

    - player_matches gets chkobbas / haya (rounds this player took the 7 of
      dinari) / bermilas (rounds their side won the bermila). NULL on games
      recorded before this migration: those numbers were never stored.
    - player_goals: one row per goal reached ('win', 'chkobba', 'haya').
      Wins already on record count at once; the other two can't be known for
      old games, so they start from now.
    - player_prefs: small per-player settings (key/value), e.g. the "How to
      score" panel.
    """
    for col in ("chkobbas", "haya", "bermilas"):
        _add_column(cur, "player_matches", col, "INTEGER")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS player_goals (
            guest_id    TEXT NOT NULL,
            goal        TEXT NOT NULL,             -- 'win' | 'chkobba' | 'haya'
            achieved_at TEXT NOT NULL,
            PRIMARY KEY (guest_id, goal)
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS player_prefs (
            guest_id   TEXT NOT NULL,
            key        TEXT NOT NULL,
            value      TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (guest_id, key)
        )
    """)
    if not _is_sqlite(cur) or _columns(cur, "player_matches"):
        cur.execute("""
            INSERT INTO player_goals (guest_id, goal, achieved_at)
            SELECT guest_id, 'win', MIN(ended_at) FROM player_matches
            WHERE result = 'W' GROUP BY guest_id
            ON CONFLICT DO NOTHING
        """)


def _recompute_stats(cur, guest_id: str, category: str) -> None:
    """player_stats for one player and category, rebuilt from player_matches
    (the rows that count, oldest first). The match rows are not touched."""
    from services.stats import apply_result
    t = None
    for (result,) in cur.execute(
            "SELECT result FROM player_matches WHERE guest_id = ? AND category = ? AND uncounted = 0 "
            "ORDER BY ended_at, id", (guest_id, category)).fetchall():
        t = apply_result(t, result)
    t = t or {"games": 0, "wins": 0, "losses": 0, "draws": 0, "current_streak": 0, "best_streak": 0}
    cur.execute(
        "INSERT INTO player_stats (guest_id, category, games, wins, losses, draws, "
        "current_streak, best_streak, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (guest_id, category) DO UPDATE SET games = excluded.games, wins = excluded.wins, "
        "losses = excluded.losses, draws = excluded.draws, current_streak = excluded.current_streak, "
        "best_streak = excluded.best_streak, updated_at = excluded.updated_at",
        (guest_id, category, t["games"], t["wins"], t["losses"], t["draws"],
         t["current_streak"], t["best_streak"], datetime.now(timezone.utc).isoformat()))


def _m0015_early_abandon(cur) -> None:
    """Bot games left before the first round ended stay in the history as
    "Abandoned" but no longer count (games, wins, losses, win rate, streaks).

    Such a game is a bot game the player left with both scores still 0: every
    finished round gives at least one point (the 7aya always goes to someone).
    Online forfeits are not touched. The rows stay; only player_stats of the
    players concerned is recomputed from them.
    """
    _add_column(cur, "player_matches", "uncounted", "INTEGER NOT NULL DEFAULT 0")
    if _is_sqlite(cur) and not _columns(cur, "player_matches"):
        return
    cur.execute("UPDATE player_matches SET uncounted = 1 WHERE category = 'bot' AND abandoned = 1 "
                "AND COALESCE(my_score, 0) = 0 AND COALESCE(opp_score, 0) = 0")
    gids = [r[0] for r in cur.execute(
        "SELECT DISTINCT guest_id FROM player_matches WHERE uncounted = 1").fetchall()]
    for gid in gids:
        _recompute_stats(cur, gid, "bot")
    if gids:
        logger.info("0015: bot stats recomputed for %d player(s)", len(gids))


def _m0016_player_sessions(cur) -> None:
    """Play time per player and day, for the admin dashboard (services/sessions.py).
    Totals only: no time of day, no IP."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS player_sessions (
            day      TEXT    NOT NULL,           -- YYYY-MM-DD (UTC) the session started
            guest_id TEXT    NOT NULL,
            sessions INTEGER NOT NULL DEFAULT 0,
            seconds  INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (day, guest_id)
        )
    """)


def _m0017_feedback(cur) -> None:
    """Feedback and bug reports from players (services/feedback.py)."""
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS feedback (
            id          {_id_column(cur)},
            created_at  TEXT NOT NULL,
            guest_id    TEXT,                       -- NULL: no guest yet, or the account was deleted
            kind        TEXT NOT NULL,              -- bug | idea | other
            message     TEXT NOT NULL,
            email       TEXT,                       -- optional, given by the player
            page        TEXT,
            browser     TEXT,
            screen      TEXT,
            lang        TEXT,
            app_version TEXT,
            game_id     TEXT,
            status      TEXT NOT NULL DEFAULT 'new', -- new | done
            done_by     TEXT,
            done_at     TEXT
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_feedback_status ON feedback(status, id)")


def _m0018_opponent_bots(cur) -> None:
    """Which opponents of a recorded game were bots (a 🤖 next to their names).

    A JSON list of 0/1, in the order of ``opponents``. Rows recorded before stay
    NULL: services/stats.py infers them from the mode (``_opp_bots``).
    """
    _add_column(cur, "player_matches", "opp_bots", "TEXT")


def _m0019_accounts(cur) -> None:
    """Saved accounts (services/accounts.py): the guest stays the identity.

    - account_links: Google / Facebook (Apple later) linked to a guest; only
      the provider's user id and e-mail, never a token, name or photo URL.
    - recovery_codes: one per guest; HMAC for sign-in, encrypted to show again.
    - player_photos: the provider photo, only when the player chose it
      (128×128 WebP, base64), served by us.
    - account_events: prompt shown / dismissed / linked, by moment (no guest).
    - data_deletions: Facebook data deletion requests and their status.
    - guests.merged_into: the saved account a guest was merged into.
    """
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS account_links (
            id            {_id_column(cur)},
            guest_id      TEXT NOT NULL,
            provider      TEXT NOT NULL,             -- google | facebook | apple
            subject       TEXT NOT NULL,             -- the provider's user id
            email         TEXT,
            created_at    TEXT NOT NULL,
            last_login_at TEXT,
            UNIQUE (provider, subject)
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_account_links_guest ON account_links(guest_id)")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS recovery_codes (
            guest_id   TEXT PRIMARY KEY,
            code_hash  TEXT NOT NULL UNIQUE,
            code_enc   TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS player_photos (
            guest_id   TEXT PRIMARY KEY,
            photo_id   TEXT NOT NULL UNIQUE,
            provider   TEXT NOT NULL,
            webp_b64   TEXT NOT NULL,
            prev_avatar_key TEXT,
            created_at TEXT NOT NULL
        )
    """)
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS account_events (
            id     {_id_column(cur)},
            at     TEXT NOT NULL,
            event  TEXT NOT NULL,                    -- prompt_shown | prompt_dismissed | linked
            moment TEXT NOT NULL DEFAULT ''
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS data_deletions (
            code       TEXT PRIMARY KEY,
            provider   TEXT NOT NULL,
            status     TEXT NOT NULL,                -- done | not_found
            created_at TEXT NOT NULL
        )
    """)
    _add_column(cur, "guests", "merged_into", "TEXT")



def _m0020_hidden_photos(cur) -> None:
    """Turning the provider photo off now deletes it (services/accounts.py
    use_photo). Photos turned off before that were kept, hidden: they go now,
    as the player asked. A photo still shown (guests.avatar_key is
    'photo:<photo_id>') stays. The operator decided this on 2026-12-09."""
    if "avatar_key" not in _columns(cur, "guests"):
        return                      # a new database: no guests, no photos yet
    cur.execute("""
        DELETE FROM player_photos
        WHERE NOT EXISTS (
            SELECT 1 FROM guests g
            WHERE g.guest_id = player_photos.guest_id
              AND g.avatar_key = 'photo:' || player_photos.photo_id
        )
    """)



def _m0021_founder(cur) -> None:
    """The reward for saving progress (+100 XP, the "Founder" frame) is a
    player_goals row 'founder'. Accounts saved before it existed get it too:
    they saved already (services/accounts.py grant_founder)."""
    if "avatar_key" not in _columns(cur, "guests"):
        return                      # a new database: nobody saved yet
    now = datetime.now(timezone.utc).isoformat()
    for table in ("account_links", "recovery_codes"):
        cur.execute(f"INSERT INTO player_goals (guest_id, goal, achieved_at) "
                    f"SELECT DISTINCT guest_id, 'founder', ? FROM {table} WHERE guest_id IS NOT NULL "
                    f"ON CONFLICT DO NOTHING", (now,))


def _m0022_player_numbers(cur) -> None:
    """Public player numbers (services/player_numbers.py): 8 random digits per
    guest, unique, never reused (rows are never deleted; retired_at is set when
    the account is deleted). Every existing guest gets one here."""
    import secrets
    cur.execute("""
        CREATE TABLE IF NOT EXISTS player_numbers (
            number     INTEGER PRIMARY KEY,          -- 10000000 to 99999999, random
            guest_id   TEXT UNIQUE,
            created_at TEXT NOT NULL,
            retired_at TEXT                          -- the account was deleted
        )
    """)
    from models.dbapi import table_exists
    if not table_exists(cur.connection, "guests"):
        return
    now = datetime.now(timezone.utc).isoformat()
    taken = {r[0] for r in cur.execute("SELECT number FROM player_numbers").fetchall()}
    have = {r[0] for r in cur.execute("SELECT guest_id FROM player_numbers").fetchall()}
    for gid in [r[0] for r in cur.execute("SELECT guest_id FROM guests ORDER BY guest_id").fetchall()]:
        if gid in have:
            continue
        n = 10_000_000 + secrets.randbelow(90_000_000)
        while n in taken:
            n = 10_000_000 + secrets.randbelow(90_000_000)
        taken.add(n)
        cur.execute("INSERT INTO player_numbers (number, guest_id, created_at) VALUES (?, ?, ?)", (n, gid, now))
    if "deleted_at" in _columns(cur, "guests"):
        cur.execute("UPDATE player_numbers SET retired_at = ? WHERE guest_id IN "
                    "(SELECT guest_id FROM guests WHERE deleted_at IS NOT NULL)", (now,))


def _m0023_player_blocks(cur) -> None:
    """Blocked players (services/blocks.py): one row per blocker and blocked
    player; guests too. The second index finds who blocked a chat sender."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS player_blocks (
            blocker_id TEXT NOT NULL,
            blocked_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (blocker_id, blocked_id)
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_player_blocks_blocked ON player_blocks(blocked_id)")


def _m0024_retired_numbers(cur) -> None:
    """Retired player numbers keep no link to the deleted account: the bare
    number moves to retired_numbers (so it is never given again) and its
    player_numbers row, with the player id and dates, is deleted. Also covers
    accounts deleted without their number being retired."""
    cur.execute("CREATE TABLE IF NOT EXISTS retired_numbers (number INTEGER PRIMARY KEY)")
    from models.dbapi import table_exists
    if not table_exists(cur.connection, "player_numbers"):
        return
    gone = "retired_at IS NOT NULL"
    if table_exists(cur.connection, "guests") and "deleted_at" in _columns(cur, "guests"):
        gone += " OR guest_id IN (SELECT guest_id FROM guests WHERE deleted_at IS NOT NULL)"
    cur.execute(f"INSERT INTO retired_numbers (number) SELECT number FROM player_numbers WHERE {gone} "
                "ON CONFLICT DO NOTHING")
    cur.execute(f"DELETE FROM player_numbers WHERE {gone}")


def _m0025_avatar_set(cur) -> None:
    """The illustrated avatar set (services/avatars.py AVATAR_SET) replaces
    the first pictures. Every player without their own provider photo gets
    a random picture of the whole set (the stored gender is not used: no
    player chose it, migration 0026). Also the picture saved to come back to
    when a provider photo is turned off. Deleted accounts are left alone."""
    import secrets
    from models.dbapi import table_exists
    from services.avatars import AVATAR_SET
    if not table_exists(cur.connection, "guests") or "avatar_key" not in _columns(cur, "guests"):
        return
    keys = {k for k, _ in AVATAR_SET}
    every = [k for k, _ in AVATAR_SET]

    def pick(_gender: str | None) -> str:
        return secrets.choice(every)

    cols = _columns(cur, "guests")
    gender_col = "gender" if "gender" in cols else "NULL"
    where = "(avatar_key IS NULL OR avatar_key NOT LIKE 'photo:%')"
    if "deleted_at" in cols:
        where += " AND deleted_at IS NULL"
    def assign(table: str, column: str, rows) -> None:
        # One UPDATE per picture (not per player), in chunks.
        chosen: dict[str, list[str]] = {}
        for r in rows:
            if r[1] not in keys:
                chosen.setdefault(pick(r[2]), []).append(r[0])
        for key, gids in chosen.items():
            for i in range(0, len(gids), 500):
                part = gids[i:i + 500]
                cur.execute(f"UPDATE {table} SET {column} = ? WHERE guest_id IN ({','.join('?' * len(part))})",
                            (key, *part))

    assign("guests", "avatar_key",
           cur.execute(f"SELECT guest_id, avatar_key, {gender_col} FROM guests WHERE {where}").fetchall())
    if table_exists(cur.connection, "player_photos"):
        assign("player_photos", "prev_avatar_key", cur.execute(
            "SELECT p.guest_id, p.prev_avatar_key, g.gender FROM player_photos p "
            "JOIN guests g ON g.guest_id = p.guest_id" if "gender" in cols else
            "SELECT guest_id, prev_avatar_key, NULL FROM player_photos").fetchall())


def _m0026_avatar_chosen(cur) -> None:
    """guests.avatar_chosen: 1 once the player picks a picture of the set
    themselves. Migration 0025 matched pictures to the stored gender, which
    no player ever chose (it was read from the picture they had picked):
    every player who has not picked a picture of the set gets a random one
    from the whole set instead. Provider photos are kept (and the picture
    saved behind them is re-drawn too); gender itself is kept as it was.
    Deleted accounts are left alone. Nobody has the flag yet, so this is
    everyone without a photo."""
    import secrets
    from models.dbapi import table_exists
    from services.avatars import AVATAR_SET
    cols = _columns(cur, "guests")
    if not cols or "avatar_key" not in cols:
        return
    if "avatar_chosen" not in cols:
        cur.execute("ALTER TABLE guests ADD COLUMN avatar_chosen INTEGER NOT NULL DEFAULT 0")
    every = [k for k, _ in AVATAR_SET]
    alive = " AND deleted_at IS NULL" if "deleted_at" in cols else ""

    def assign(table: str, column: str, gids) -> None:
        # One UPDATE per picture (not per player), in chunks.
        chosen: dict[str, list[str]] = {}
        for gid in gids:
            chosen.setdefault(secrets.choice(every), []).append(gid)
        for key, ids in chosen.items():
            for i in range(0, len(ids), 500):
                part = ids[i:i + 500]
                cur.execute(f"UPDATE {table} SET {column} = ? WHERE guest_id IN ({','.join('?' * len(part))})",
                            (key, *part))

    assign("guests", "avatar_key", [r[0] for r in cur.execute(
        "SELECT guest_id FROM guests WHERE avatar_chosen = 0 "
        f"AND (avatar_key IS NULL OR avatar_key NOT LIKE 'photo:%'){alive}").fetchall()])
    if table_exists(cur.connection, "player_photos"):
        assign("player_photos", "prev_avatar_key", [r[0] for r in cur.execute(
            "SELECT p.guest_id FROM player_photos p JOIN guests g ON g.guest_id = p.guest_id "
            f"WHERE g.avatar_chosen = 0{alive.replace('deleted_at', 'g.deleted_at')}").fetchall()])


def _m0027_pwa_daily(cur) -> None:
    """The installable app's numbers per day (services/pwa_metrics.py): install
    prompt shown / dismissed / installed, sessions in the app vs a browser tab.
    Counts only: no player, no IP."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS pwa_daily (
            day      TEXT    NOT NULL,           -- YYYY-MM-DD (UTC)
            event    TEXT    NOT NULL,           -- see services/pwa_metrics.EVENTS
            platform TEXT    NOT NULL,           -- android | ios | desktop | other
            n        INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (day, event, platform)
        )
    """)


def _m0028_transfer_codes(cur) -> None:
    """One-time codes from Safari to the iPhone home-screen app
    (services/transfer.py): an HMAC of the code, never the code."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS transfer_codes (
            code_hash  TEXT PRIMARY KEY,
            guest_id   TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            used_at    TEXT
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_transfer_codes_guest ON transfer_codes(guest_id)")


def _m0029_daily_rewards(cur) -> None:
    """The daily reward (services/daily.py): one row per player per claimed
    day (Tunis day). The streak is worked out from these rows."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS daily_claims (
            guest_id   TEXT    NOT NULL,
            day        TEXT    NOT NULL,         -- YYYY-MM-DD (Africa/Tunis)
            xp         INTEGER NOT NULL,
            claimed_at TEXT    NOT NULL,
            PRIMARY KEY (guest_id, day)
        )
    """)


def _m0030_weekly_leaderboard(cur) -> None:
    """The weekly leaderboard (services/leaderboard.py).
    - player_matches.ranked: 1 for a game that scores (online, real players,
      not a friends table); opp_ids: the opponents' guest ids (JSON), for the
      "3 games against the same opponent" rule. Older rows stay 0 / NULL.
    - leaderboard_exclusions: a player an admin took out of one week.
    - leaderboard_weeks: the weeks already closed (awards given once).
    - weekly_awards: each closed week's top 10 (badges, last week's podium)."""
    _add_column(cur, "player_matches", "ranked", "INTEGER NOT NULL DEFAULT 0")
    _add_column(cur, "player_matches", "opp_ids", "TEXT")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_player_matches_ranked ON player_matches(ranked, ended_at)")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS leaderboard_exclusions (
            week       TEXT NOT NULL,             -- the Monday, YYYY-MM-DD
            guest_id   TEXT NOT NULL,
            admin      TEXT,
            reason     TEXT,
            created_at TEXT NOT NULL,
            PRIMARY KEY (week, guest_id)
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS leaderboard_weeks (
            week      TEXT PRIMARY KEY,
            closed_at TEXT NOT NULL
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS weekly_awards (
            week     TEXT    NOT NULL,
            guest_id TEXT    NOT NULL,
            rank     INTEGER NOT NULL,
            points   INTEGER NOT NULL,
            games    INTEGER NOT NULL,
            PRIMARY KEY (week, guest_id)
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_weekly_awards_guest ON weekly_awards(guest_id)")


def _m0031_player_city(cur) -> None:
    """The city a player may choose (services/cities.py): one of the 24
    governorates or "diaspora"; optional, shown on the leaderboard, cleared
    when the account is deleted. city_changed_at: the last change (one a week)."""
    _add_column(cur, "guests", "city", "TEXT")
    _add_column(cur, "guests", "city_changed_at", "TEXT")


def _m0032_connection_health(cur) -> None:
    """Connection health (services/conn_health.py, admin "Connection health"):
    counts per hour, in-game reconnect times, finished games, the pages'
    summaries and one server sample a minute. No player, no IP: counts and
    timings only. Rows older than 8 days are deleted."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS conn_counts (
            hour  TEXT NOT NULL,                 -- YYYY-MM-DDTHH (UTC)
            key   TEXT NOT NULL,                 -- connect, disc.<reason>, reconnect, reject.<reason>, ...
            n     DOUBLE PRECISION NOT NULL DEFAULT 0,
            PRIMARY KEY (hour, key)
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS conn_reconnects (
            ts    DOUBLE PRECISION NOT NULL,
            ms    INTEGER NOT NULL,              -- time away before the page rejoined the game
            kind  TEXT NOT NULL                  -- random | public | friends | computer | 2v2_online | 2v2_friends
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS conn_games (
            ts          DOUBLE PRECISION NOT NULL,
            kind        TEXT NOT NULL,
            disconnects INTEGER NOT NULL DEFAULT 0,
            reconnects  INTEGER NOT NULL DEFAULT 0,
            bot_took    INTEGER NOT NULL DEFAULT 0
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS conn_clients (
            ts           DOUBLE PRECISION NOT NULL,
            rtt_ms       INTEGER,
            reconnects   INTEGER NOT NULL DEFAULT 0,
            standalone   INTEGER NOT NULL DEFAULT 0,
            transport    TEXT NOT NULL,
            taps_blocked INTEGER NOT NULL DEFAULT 0
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS conn_samples (
            ts          DOUBLE PRECISION NOT NULL,
            lag_max_ms  DOUBLE PRECISION,
            lag_p95_ms  DOUBLE PRECISION,
            sockets     INTEGER,
            rss_mb      DOUBLE PRECISION,
            write_queue INTEGER
        )
    """)
    for t in ("conn_reconnects", "conn_games", "conn_clients", "conn_samples"):
        cur.execute(f"CREATE INDEX IF NOT EXISTS idx_{t}_ts ON {t}(ts)")


def _m0033_room_versions(cur) -> None:
    """A version per saved room (services/game_store.PersistentGameStore): a
    save only replaces an older copy, so a stale instance during a deploy can
    never overwrite newer state."""
    _add_column(cur, "game_rooms", "version", "BIGINT NOT NULL DEFAULT 0")


def _m0034_room_lease(cur) -> None:
    """Which instance holds a saved room, and until when (the deploy handoff,
    services/game_store.PersistentGameStore): a new instance takes a room
    only once the old one released it or its lease ran out."""
    _add_column(cur, "game_rooms", "owner", "TEXT")
    _add_column(cur, "game_rooms", "lease_until", "DOUBLE PRECISION NOT NULL DEFAULT 0")


def _m0035_room_handoff(cur) -> None:
    """A new instance asks the old one for a room (the handoff on demand,
    services/game_store.PersistentGameStore): when it asked (0: nobody) and who."""
    _add_column(cur, "game_rooms", "wanted_at", "DOUBLE PRECISION NOT NULL DEFAULT 0")
    _add_column(cur, "game_rooms", "wanted_by", "TEXT")


def _m0036_name_asks(cur) -> None:
    """The "Choose your name" sheet (ui/app.py NAME_ASK_*): how many times the
    player said "Later" (at most 3 asks) and when it may ask again (3 days
    later, ISO UTC). A chosen name ends the asks (profile_setup_done = 1)."""
    _add_column(cur, "guests", "name_asks", "INTEGER NOT NULL DEFAULT 0")
    _add_column(cur, "guests", "name_ask_after", "TEXT")


def _m0037_perf_reports(cur) -> None:
    """Performance reports from the hidden overlay (services/perf_reports.py,
    admin "Performance"): a JSON summary of numbers and the kind of device.
    No player id, no IP."""
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS perf_reports (
            id          {_id_column(cur)},
            created_at  TEXT NOT NULL,
            data        TEXT NOT NULL
        )
    """)


def _m0038_daily_missions(cur) -> None:
    """Daily missions and the weekly chest (services/missions.py).
    - player_matches gets what the missions need to read from finished games:
      bot_level (easy / medium / hard, games against the computer), friends
      (1 for a friends table), kartas / dinaris (rounds this player's side won
      the most cards / the most diamonds). NULL / 0 on older games.
    - daily_missions: the 3 missions of a player for a Tunis day (slot 0-2);
      done_at when reached, seen_at when the player saw it done, claimed_at and
      xp when the reward was taken (once: the primary key).
    - mission_chests: one weekly chest per player and week (Monday, Tunis), once."""
    for col, ddl in (("bot_level", "TEXT"), ("friends", "INTEGER NOT NULL DEFAULT 0"),
                     ("kartas", "INTEGER"), ("dinaris", "INTEGER")):
        _add_column(cur, "player_matches", col, ddl)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS daily_missions (
            guest_id   TEXT NOT NULL,
            day        TEXT NOT NULL,            -- YYYY-MM-DD (Africa/Tunis)
            slot       INTEGER NOT NULL,
            mission    TEXT NOT NULL,
            changed    INTEGER NOT NULL DEFAULT 0,
            done_at    TEXT,
            seen_at    TEXT,
            claimed_at TEXT,
            xp         INTEGER NOT NULL DEFAULT 0,
            closed     INTEGER NOT NULL DEFAULT 0,   -- 1 once the day was over when it was last checked
            PRIMARY KEY (guest_id, day, slot)
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS mission_chests (
            guest_id  TEXT NOT NULL,
            week      TEXT NOT NULL,             -- the Monday, YYYY-MM-DD
            xp        INTEGER NOT NULL,
            item      TEXT NOT NULL,
            opened_at TEXT NOT NULL,
            PRIMARY KEY (guest_id, week)
        )
    """)


MIGRATIONS = [
    ("0001_player_stats", _m0001_player_stats),
    ("0002_guest_locale", _m0002_guest_locale),
    ("0003_guest_tokens", _m0003_guest_tokens),
    ("0004_guest_gender", _m0004_guest_gender),
    ("0005_rules_banner", _m0005_rules_banner),
    ("0006_partner_left", _m0006_partner_left),
    ("0007_admin_core", _m0007_admin_core),
    ("0008_player_activity", _m0008_player_activity),
    ("0009_moderation", _m0009_moderation),
    ("0010_reports", _m0010_reports),
    ("0011_announcements", _m0011_announcements),
    ("0012_postgres_audit_guard", _m0012_postgres_audit_guard),
    ("0013_game_rooms", _m0013_game_rooms),
    ("0014_goals_feats_prefs", _m0014_goals_feats_prefs),
    ("0015_early_abandon", _m0015_early_abandon),
    ("0016_player_sessions", _m0016_player_sessions),
    ("0017_feedback", _m0017_feedback),
    ("0018_opponent_bots", _m0018_opponent_bots),
    ("0019_accounts", _m0019_accounts),
    ("0020_hidden_photos", _m0020_hidden_photos),
    ("0021_founder", _m0021_founder),
    ("0022_player_numbers", _m0022_player_numbers),
    ("0023_player_blocks", _m0023_player_blocks),
    ("0024_retired_numbers", _m0024_retired_numbers),
    ("0025_avatar_set", _m0025_avatar_set),
    ("0026_avatar_chosen", _m0026_avatar_chosen),
    ("0027_pwa_daily", _m0027_pwa_daily),
    ("0028_transfer_codes", _m0028_transfer_codes),
    ("0029_daily_rewards", _m0029_daily_rewards),
    ("0030_weekly_leaderboard", _m0030_weekly_leaderboard),
    ("0031_player_city", _m0031_player_city),
    ("0032_connection_health", _m0032_connection_health),
    ("0033_room_versions", _m0033_room_versions),
    ("0034_room_lease", _m0034_room_lease),
    ("0035_room_handoff", _m0035_room_handoff),
    ("0036_name_asks", _m0036_name_asks),
    ("0037_perf_reports", _m0037_perf_reports),
    ("0038_daily_missions", _m0038_daily_missions),
]


MIGRATION_LOCK = 0x43686B62   # any constant: the Postgres advisory lock taken while migrating


def run_migrations(conn: sqlite3.Connection) -> list[str]:
    """Apply every migration not yet recorded. Returns the ids applied now."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            id         TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL
        )
    """)
    conn.commit()
    done = {r[0] for r in conn.execute("SELECT id FROM schema_migrations")}
    applied = []
    for mid, fn in MIGRATIONS:
        if mid in done:
            continue
        cur = conn.cursor()
        try:
            cur.execute("BEGIN IMMEDIATE")
            if not _is_sqlite(cur):
                # One deploy at a time: a second process waits here, then sees the row below.
                cur.execute("SELECT pg_advisory_xact_lock(?)", (MIGRATION_LOCK,))
            # Another process may have applied it while we waited for the lock.
            if cur.execute("SELECT 1 FROM schema_migrations WHERE id = ?", (mid,)).fetchone():
                conn.rollback()
                continue
            fn(cur)
            cur.execute("INSERT INTO schema_migrations (id, applied_at) VALUES (?, ?)",
                        (mid, datetime.now(timezone.utc).isoformat()))
            conn.commit()
            applied.append(mid)
            logger.info("migration applied: %s", mid)
        except Exception:
            conn.rollback()
            logger.exception("migration failed: %s", mid)
            raise
    return applied
