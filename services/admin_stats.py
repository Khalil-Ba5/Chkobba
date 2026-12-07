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


# ── Player metrics (last 30 days, from our own tables; test accounts left out) ──

METRIC_DAYS = 30
MODE_NAMES = {("1v1", "online"): "Online 1v1", ("2v2", "online"): "Online 2v2",
              ("solo", "bot"): "Vs bots 1v1", ("2v2", "bot"): "Vs bots 2v2"}


def _day(s: str) -> str:
    return (s or "")[:10]


def _shift(day: str, n: int) -> str:
    return (datetime.strptime(day, "%Y-%m-%d") + timedelta(days=n)).strftime("%Y-%m-%d")


def retention(new_by_day: dict[str, list[str]], active: dict[str, set[str]], today: str) -> list[dict]:
    """Per signup day: how many of its new players came back the next day
    (day 1) and 7 or more days later (day 7). None when that day has not come yet."""
    out = []
    for day in sorted(new_by_day):
        ids = new_by_day[day]
        n = len(ids)
        d1_day, d7_day = _shift(day, 1), _shift(day, 7)
        d1 = sum(1 for g in ids if d1_day in active.get(g, ())) if d1_day <= today else None
        d7 = sum(1 for g in ids if any(d >= d7_day for d in active.get(g, ()))) if d7_day <= today else None
        out.append({"day": day, "new": n, "d1": d1, "d7": d7,
                    "d1_pct": None if d1 is None or not n else round(100 * d1 / n),
                    "d7_pct": None if d7 is None or not n else round(100 * d7 / n)})
    return out


def metrics(days: int = METRIC_DAYS) -> dict:
    today_dt = _today()
    today = today_dt.strftime("%Y-%m-%d")
    first = (today_dt - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    keys = [_shift(first, i) for i in range(days)]
    conn = get_connection()
    try:
        dau = dict(conn.execute(
            "SELECT a.day, COUNT(*) FROM player_activity a JOIN guests g ON g.guest_id = a.guest_id "
            "WHERE g.is_test = 0 AND a.day >= ? GROUP BY a.day", (first,)).fetchall())
        new_rows = conn.execute(
            "SELECT guest_id, created_at FROM guests WHERE is_test = 0 AND deleted_at IS NULL AND created_at >= ?",
            (first,)).fetchall()
        new_by_day: dict[str, list[str]] = {}
        for gid, created in new_rows:
            new_by_day.setdefault(_day(created), []).append(gid)
        active: dict[str, set[str]] = {}
        for gid, day in conn.execute(
                "SELECT a.guest_id, a.day FROM player_activity a JOIN guests g ON g.guest_id = a.guest_id "
                "WHERE g.is_test = 0 AND g.created_at >= ? AND a.day >= ?", (first, first)).fetchall():
            active.setdefault(gid, set()).add(day)
        games = {d: (n, p) for d, n, p in conn.execute(
            "SELECT SUBSTR(pm.ended_at, 1, 10) AS d, COUNT(*), COUNT(DISTINCT pm.guest_id) FROM player_matches pm "
            "JOIN guests g ON g.guest_id = pm.guest_id WHERE g.is_test = 0 AND pm.ended_at >= ? "
            "GROUP BY SUBSTR(pm.ended_at, 1, 10)", (first,)).fetchall()}
        sess = {d: (s, secs) for d, s, secs in conn.execute(
            "SELECT ps.day, SUM(ps.sessions), SUM(ps.seconds) FROM player_sessions ps "
            "JOIN guests g ON g.guest_id = ps.guest_id WHERE g.is_test = 0 AND ps.day >= ? GROUP BY ps.day",
            (first,)).fetchall()}
        modes = conn.execute(
            "SELECT pm.mode, pm.category, COUNT(DISTINCT pm.match_key) FROM player_matches pm "
            "JOIN guests g ON g.guest_id = pm.guest_id WHERE g.is_test = 0 AND pm.ended_at >= ? "
            "GROUP BY pm.mode, pm.category", (first,)).fetchall()
    finally:
        conn.close()
    rows = []
    for d in keys:
        n_games, n_players = games.get(d, (0, 0))
        s_n, s_secs = sess.get(d, (0, 0))
        rows.append({"day": d, "dau": int(dau.get(d, 0)), "new": len(new_by_day.get(d, [])),
                     "games": int(n_games), "players": int(n_players),
                     "games_per_player": round(n_games / n_players, 1) if n_players else None,
                     "avg_session_min": round(s_secs / s_n / 60, 1) if s_n else None})
    by_mode: dict[str, int] = {name: 0 for name in MODE_NAMES.values()}
    for mode, cat, n in modes:
        name = MODE_NAMES.get((mode, cat), f"{mode} ({cat})")
        by_mode[name] = by_mode.get(name, 0) + int(n)
    total_games = sum(by_mode.values())
    all_sessions = sum(int(s) for s, _ in sess.values())
    all_seconds = sum(int(x) for _, x in sess.values())
    peak = max([r["dau"] for r in rows] + [0])
    return {
        "days": rows,
        "peak_dau": peak,
        "retention": retention(new_by_day, active, today),
        "by_mode": [(k, v, round(100 * v / total_games) if total_games else 0) for k, v in by_mode.items()],
        "total_games": total_games,
        "avg_session_min": round(all_seconds / all_sessions / 60, 1) if all_sessions else None,
        "games_per_player": (round(sum(r["games"] for r in rows) / max(1, sum(r["players"] for r in rows)), 1)
                             if any(r["players"] for r in rows) else None),
        "chart": dau_chart(rows),
    }


def dau_chart(rows: list[dict], w: int = 720, h: int = 180) -> dict:
    """Bars for the daily active players chart (SVG drawn by the template):
    one per day, a 2 px gap between them, the peak labeled."""
    pad_l, pad_b, pad_t = 32, 22, 16
    n = max(1, len(rows))
    peak = max([r["dau"] for r in rows] + [1])
    step = (w - pad_l) / n
    bw = max(2.0, min(step - 2, step * 0.7))
    ph = h - pad_b - pad_t
    bars = []
    labeled = False
    for i, r in enumerate(rows):
        bh = 0 if not r["dau"] else max(2.0, ph * r["dau"] / peak)
        bars.append({"x": round(pad_l + i * step + 1, 1), "y": round(pad_t + ph - bh, 1), "w": round(bw, 1),
                     "h": round(bh, 1), "day": r["day"], "n": r["dau"], "peak": not labeled and r["dau"] == peak and r["dau"] > 0,
                     "tick": (i % 7 == 0 and n - 1 - i >= 4) or i == n - 1})
        labeled = labeled or bars[-1]["peak"]
    return {"w": w, "h": h, "bars": bars, "peak": peak, "base": pad_t + ph, "top": pad_t, "left": pad_l}
