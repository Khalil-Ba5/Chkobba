"""Numbers for the admin dashboard. Test accounts are left out everywhere."""
from __future__ import annotations

import os
import subprocess
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from models.db import get_connection


def _today() -> datetime:
    n = datetime.now(timezone.utc)
    return n.replace(hour=0, minute=0, second=0, microsecond=0)


def test_ids(ids: list[str]) -> set[str]:
    if not ids:
        return set()
    conn = get_connection()
    try:
        out = set()
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            q = "SELECT guest_id FROM guests WHERE is_test = 1 AND guest_id IN (%s)" % ",".join("?" * len(chunk))
            out |= {r[0] for r in conn.execute(q, chunk)}
        return out
    finally:
        conn.close()


def online_now() -> int:
    from services.presence import online_ids
    ids = online_ids()
    return len(ids) - len(test_ids(ids))


def live_by_mode(games: list[dict]) -> dict[str, int]:
    from services.admin_games import MODE_LABELS, humans
    tests = test_ids([g for s in games for g in humans(s)])
    counts = {k: 0 for k in MODE_LABELS}
    for s in games:
        hs = humans(s)
        if hs and all(h in tests for h in hs):
            continue                                    # only test accounts at that table
        counts[s["mode"]] = counts.get(s["mode"], 0) + 1
    return counts


def finished_since(since: datetime) -> int:
    conn = get_connection()
    try:
        return conn.execute(
            "SELECT COUNT(DISTINCT pm.match_key) FROM player_matches pm JOIN guests g ON g.guest_id = pm.guest_id "
            "WHERE g.is_test = 0 AND pm.ended_at >= ?", (since.isoformat(),)).fetchone()[0]
    finally:
        conn.close()


def new_players_since(since: datetime) -> int:
    conn = get_connection()
    try:
        return conn.execute("SELECT COUNT(*) FROM guests WHERE is_test = 0 AND created_at >= ?",
                            (since.isoformat(),)).fetchone()[0]
    finally:
        conn.close()


def daily_active(days: int = 7) -> list[tuple[str, int]]:
    """[(YYYY-MM-DD, players)] for the last *days* days, oldest first (0 when nobody came)."""
    start = _today() - timedelta(days=days - 1)
    keys = [(start + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)]
    conn = get_connection()
    try:
        rows = dict(conn.execute(
            "SELECT a.day, COUNT(*) FROM player_activity a JOIN guests g ON g.guest_id = a.guest_id "
            "WHERE g.is_test = 0 AND a.day >= ? GROUP BY a.day", (keys[0],)).fetchall())
    finally:
        conn.close()
    return [(k, int(rows.get(k, 0))) for k in keys]


@lru_cache(maxsize=1)
def version() -> str:
    v = os.environ.get("RENDER_GIT_COMMIT") or os.environ.get("APP_VERSION")
    if v:
        return v[:12]
    try:
        root = Path(__file__).resolve().parent.parent
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root, capture_output=True,
                              text=True, timeout=3).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def uptime(started_at: float) -> str:
    s = int(time.time() - started_at)
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m = s // 60
    return (f"{d} d " if d else "") + f"{h} h {m:02d} min"


def _maintenance() -> dict:
    from services.notices import maintenance
    return maintenance()


def _open_reports() -> int:
    from services.reports import open_count
    return open_count()


def dashboard(started_at: float) -> dict:
    from services.admin_games import live_games
    games = live_games()
    today = _today()
    dau = daily_active(7)
    peak = max([n for _, n in dau] + [1])
    return {
        "online": online_now(),
        "by_mode": live_by_mode(games),
        "live_total": sum(live_by_mode(games).values()),
        "finished_today": finished_since(today),
        "finished_7d": finished_since(today - timedelta(days=6)),
        "new_today": new_players_since(today),
        "dau": [(d, n, round(100 * n / peak)) for d, n in dau],
        "open_reports": _open_reports(),
        "maintenance": _maintenance(),
        "version": version(),
        "uptime": uptime(started_at),
    }
