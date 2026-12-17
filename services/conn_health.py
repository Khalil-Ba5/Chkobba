"""Connection health: how well sockets hold up on real phones (REPORT.md
"Connection hardening"). Counts and samples only: no player id, no IP, no
name is ever stored.

What is measured
----------------
- Counts per hour (``conn_counts``): socket connects; disconnects by reason
  (client closed, ping timeout, transport error, server shutdown, other
  server-side); in-game reconnects; moves rejected (by reason); client
  summaries and what they report (reconnects, taps made while offline).
- In-game reconnects (``conn_reconnects``): how long a seated player was away
  before their page rejoined the room.
- Finished games (``conn_games``): kind, disconnects, reconnects, whether a
  bot took a seat.
- Client summaries (``conn_clients``): the page's median round trip, its
  reconnect count, installed app (standalone) or browser, transport.
- Server samples, one a minute (``conn_samples``): event-loop lag (largest
  and 95th percentile of the minute), open sockets, memory (RSS), rooms
  waiting to be saved.

Nothing here touches the database on the game path: everything is kept in
memory and a background task writes it every FLUSH_EVERY seconds (and at
shutdown). Rows older than KEEP_DAYS are deleted.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

FLUSH_EVERY = 60.0          # seconds between two writes to the database (only when there is something)
QUIET_LAG_MS = 100.0        # an idle minute's sample is kept only if the event loop lagged this much
IDLE_CLOSE_S = 60.0         # a pooled database connection unused this long is closed
LAG_EVERY = 0.5             # the lag probe's sleep
KEEP_DAYS = 8

# Engine.IO's reasons -> ours.
REASONS = {
    "client disconnect": "client_closed",
    "transport close": "client_closed",
    "ping timeout": "ping_timeout",
    "transport error": "transport_error",
    "server disconnect": "server",
}
DISC_KEYS = ("client_closed", "ping_timeout", "transport_error", "server_shutdown", "server")
REJECT_KEYS = ("stale_turn", "not_possible", "not_your_turn", "not_in_room", "session_moved", "rate_limited")

_lock = threading.Lock()
_counts: dict[tuple[str, str], float] = {}
_reconnects: list[tuple[float, int, str]] = []
_games: list[tuple[float, str, int, int, int]] = []
_clients: list[tuple[float, int | None, int, int, str, int]] = []
_samples: list[tuple] = []
_lags: list[float] = []
_sockets = 0
_shutting_down = False
_started = False
_last_flush = float("-inf")   # monotonic: intervals only
_last_prune = float("-inf")
_pending_writes = None          # callable -> int: rooms waiting to be saved (services/game_store)


def _hour(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else time.time(), timezone.utc).strftime("%Y-%m-%dT%H")


def count(key: str, n: float = 1) -> None:
    k = (_hour(), key)
    with _lock:
        _counts[k] = _counts.get(k, 0) + n


def _crumb(message: str) -> None:
    """A Sentry breadcrumb (fixed text only: services/errors.py drops any data)."""
    if "sentry_sdk" not in sys.modules:
        return
    try:
        import sentry_sdk
        sentry_sdk.add_breadcrumb(category="socket", message=message, level="info")
    except Exception:
        pass


# ── Events from the socket code ─────────────────────────────────────────────

def socket_opened() -> None:
    global _sockets
    with _lock:
        _sockets += 1
    count("connect")
    _crumb("socket connected")


def socket_closed(reason, in_game: bool) -> str:
    """A socket closed. Returns our reason key."""
    global _sockets
    with _lock:
        _sockets = max(0, _sockets - 1)
    key = "server_shutdown" if _shutting_down else REASONS.get(str(reason or ""), "client_closed")
    count("disc." + key)
    if in_game:
        count("disc_in_game." + key)
    _crumb(f"socket disconnected: {key}")
    return key


def game_kind(blob: dict | None) -> str:
    """random | public | friends | computer | 2v2_online | 2v2_friends."""
    b = blob or {}
    if b.get("mode") == "2v2":
        return "2v2_online" if b.get("kind") == "online" else "2v2_friends"
    if (b.get("conn") or {}).get("kind"):
        return b["conn"]["kind"]
    if b.get("mode") == "1v1" or b.get("source"):
        return {"matchmaking": "random", "lobby": "public"}.get(b.get("source") or "", "friends")
    return "computer"


def seat_gone(blob: dict) -> None:
    """A seated player's socket closed during a game (call with the blob, before saving it)."""
    c = blob.setdefault("conn", {})
    c.setdefault("kind", game_kind(blob))
    c["d"] = int(c.get("d", 0)) + 1


def seat_back(blob: dict, away_s: float | None) -> None:
    """A seated player's page rejoined a game it had dropped (*away_s* seconds later)."""
    c = blob.setdefault("conn", {})
    c.setdefault("kind", game_kind(blob))
    c["r"] = int(c.get("r", 0)) + 1
    count("reconnect")
    if away_s is not None and 0 <= away_s < 3600:
        with _lock:
            _reconnects.append((time.time(), int(away_s * 1000), c["kind"]))
    _crumb("player reconnected to a game")


def bot_took_seat(blob: dict) -> None:
    c = blob.setdefault("conn", {})
    c.setdefault("kind", game_kind(blob))
    c["bot"] = 1
    count("bot_took_seat")


def game_over(blob: dict | None) -> None:
    """A match ended (normally, or played out by a bot after someone left).
    Call once per match, then save the blob."""
    if not blob:
        return
    c = blob.pop("conn", None) or {}         # the next match (a rematch) starts from zero
    with _lock:
        _games.append((time.time(), game_kind(blob), int(c.get("d", 0)), int(c.get("r", 0)), int(c.get("bot", 0))))
    count("game_over")


def move_rejected(reason: str) -> None:
    count("reject." + (reason if reason in REJECT_KEYS else "other"))


def client_summary(data: dict) -> bool:
    """One page's summary (POST /api/conn/summary). False when it makes no sense."""
    if not isinstance(data, dict):
        return False

    def num(k, lo, hi):
        v = data.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        return int(v) if lo <= v <= hi else None

    rtt = num("rtt_ms", 0, 60000)
    rec = num("reconnects", 0, 1000) or 0
    taps = num("taps_blocked", 0, 1000) or 0
    transport = data.get("transport") if data.get("transport") in ("websocket", "polling") else "unknown"
    standalone = 1 if data.get("standalone") is True else 0
    with _lock:
        _clients.append((time.time(), rtt, rec, standalone, transport, taps))
    count("client.summary")
    count("client.reconnects", rec)
    count("client.taps_blocked", taps)
    return True


# ── Background: lag probe, samples and writes ───────────────────────────────

def rss_mb() -> float | None:
    """This process's resident memory, in MB."""
    try:
        if sys.platform.startswith("linux"):
            with open("/proc/self/statm") as f:
                pages = int(f.read().split()[1])
            return round(pages * os.sysconf("SC_PAGE_SIZE") / 1048576, 1)
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            pmc = PMC()
            pmc.cb = ctypes.sizeof(PMC)
            k = ctypes.WinDLL("kernel32")
            p = ctypes.WinDLL("psapi")
            k.GetCurrentProcess.restype = wintypes.HANDLE
            p.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
            if p.GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
                return round(pmc.WorkingSetSize / 1048576, 1)
        import resource
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    except Exception:
        return None


def _pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    return v[min(len(v) - 1, int(round(p / 100 * (len(v) - 1))))]


def lag_now() -> dict:
    """The current minute's lag so far (ms), for tests and the load tool."""
    with _lock:
        lags = list(_lags)
    return {"max": max(lags) if lags else None, "p95": _pct(lags, 95), "n": len(lags)}


def _take_sample() -> None:
    with _lock:
        lags, _lags[:] = list(_lags), []
        sockets = _sockets
    try:
        queue = int(_pending_writes()) if _pending_writes else 0
    except Exception:
        queue = 0
    try:
        from models.dbapi import close_idle
        close_idle(IDLE_CLOSE_S)             # pooled connections nobody used for a while
    except Exception:
        pass
    worst = max(lags) if lags else 0.0
    if not sockets and not queue and worst < QUIET_LAG_MS:
        return                               # nobody here, nothing slow: nothing worth a database write
    row = (time.time(), round(worst, 1) if lags else None, _pct(lags, 95), sockets, rss_mb(), queue)
    with _lock:
        _samples.append(row)


def _probe(sleep) -> None:
    """Background task: how late the event loop wakes a sleeping task."""
    minute = time.monotonic()
    while True:
        t0 = time.monotonic()
        sleep(LAG_EVERY)
        lag = max(0.0, (time.monotonic() - t0 - LAG_EVERY) * 1000)
        with _lock:
            _lags.append(lag)
        if time.monotonic() - minute >= 60:
            minute = time.monotonic()
            _take_sample()
        if time.monotonic() - _last_flush >= FLUSH_EVERY:
            flush()


def start(socketio, pending_writes=None) -> None:
    """Start the lag probe (once per process). *pending_writes*: a callable
    giving the number of rooms waiting to be saved."""
    global _started, _pending_writes, _last_flush
    _pending_writes = pending_writes
    if _started or os.environ.get("CHKOBBA_CONN_HEALTH", "1") == "0":
        return
    _started = True
    _last_flush = time.monotonic()
    socketio.start_background_task(_probe, socketio.sleep)


def sockets() -> int:
    """Sockets connected to this instance now."""
    return _sockets


def shutting_down() -> None:
    """From now on, closed sockets count as "server shutdown"."""
    global _shutting_down
    _shutting_down = True


def flush() -> bool:
    """Write what was gathered since the last flush. Never raises."""
    global _last_flush, _last_prune
    _last_flush = time.monotonic()
    with _lock:
        counts = dict(_counts)
        _counts.clear()
        rec, _reconnects[:] = list(_reconnects), []
        games, _games[:] = list(_games), []
        clients, _clients[:] = list(_clients), []
        samples, _samples[:] = list(_samples), []
    if not (counts or rec or games or clients or samples):
        return True                          # nothing to write (old rows are pruned with the next write)
    from models.db import get_connection
    try:
        conn = get_connection()
    except Exception:
        logger.warning("conn_health: no database, %d counts kept for later", len(counts))
        _put_back(counts, rec, games, clients, samples)
        return False
    try:
        for (hour, key), n in counts.items():
            conn.execute("INSERT INTO conn_counts (hour, key, n) VALUES (?, ?, ?) "
                         "ON CONFLICT (hour, key) DO UPDATE SET n = conn_counts.n + excluded.n", (hour, key, n))
        for r in rec:
            conn.execute("INSERT INTO conn_reconnects (ts, ms, kind) VALUES (?, ?, ?)", r)
        for r in games:
            conn.execute("INSERT INTO conn_games (ts, kind, disconnects, reconnects, bot_took) "
                         "VALUES (?, ?, ?, ?, ?)", r)
        for r in clients:
            conn.execute("INSERT INTO conn_clients (ts, rtt_ms, reconnects, standalone, transport, taps_blocked) "
                         "VALUES (?, ?, ?, ?, ?, ?)", r)
        for r in samples:
            conn.execute("INSERT INTO conn_samples (ts, lag_max_ms, lag_p95_ms, sockets, rss_mb, write_queue) "
                         "VALUES (?, ?, ?, ?, ?, ?)", r)
        if time.monotonic() - _last_prune >= 3600:
            _last_prune = time.monotonic()
            cut = time.time() - KEEP_DAYS * 86400
            for t in ("conn_reconnects", "conn_games", "conn_clients", "conn_samples"):
                conn.execute(f"DELETE FROM {t} WHERE ts < ?", (cut,))
            conn.execute("DELETE FROM conn_counts WHERE hour < ?", (_hour(cut),))
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        logger.exception("conn_health: could not save the counts")
        _put_back(counts, rec, games, clients, samples)
        return False
    finally:
        conn.close()


def _put_back(counts, rec, games, clients, samples) -> None:
    """Keep what could not be written for the next flush (bounded)."""
    with _lock:
        for k, n in counts.items():
            _counts[k] = _counts.get(k, 0) + n
        for src, dst in ((rec, _reconnects), (games, _games), (clients, _clients), (samples, _samples)):
            dst[:0] = src
            del dst[:-5000]


def reset() -> None:
    """Tests: forget everything in memory."""
    global _sockets, _shutting_down
    with _lock:
        _counts.clear()
        _reconnects.clear()
        _games.clear()
        _clients.clear()
        _samples.clear()
        _lags.clear()
        _sockets = 0
        _shutting_down = False


# ── The admin panel ─────────────────────────────────────────────────────────

def _median(values: list) -> float | None:
    v = sorted(x for x in values if x is not None)
    if not v:
        return None
    m = len(v) // 2
    return v[m] if len(v) % 2 else (v[m - 1] + v[m]) / 2


def panel(hours: int) -> dict:
    """Everything the admin "Connection health" page shows for the last *hours*."""
    flush()
    since = time.time() - hours * 3600
    from models.db import get_connection
    conn = get_connection()
    try:
        counts: dict[str, float] = {}
        by_day: dict[str, dict[str, float]] = {}
        for r in conn.execute("SELECT hour, key, n FROM conn_counts WHERE hour >= ?", (_hour(since),)):
            counts[r["key"]] = counts.get(r["key"], 0) + float(r["n"] or 0)
            d = by_day.setdefault(r["hour"][:10], {})
            d[r["key"]] = d.get(r["key"], 0) + float(r["n"] or 0)
        rec = [r["ms"] for r in conn.execute("SELECT ms FROM conn_reconnects WHERE ts >= ?", (since,))]
        games = [dict(r) for r in conn.execute(
            "SELECT kind, disconnects, reconnects, bot_took FROM conn_games WHERE ts >= ?", (since,))]
        clients = [dict(r) for r in conn.execute(
            "SELECT rtt_ms, reconnects, standalone, transport, taps_blocked FROM conn_clients WHERE ts >= ?", (since,))]
        samples = [dict(r) for r in conn.execute(
            "SELECT ts, lag_max_ms, lag_p95_ms, sockets, rss_mb, write_queue FROM conn_samples WHERE ts >= ? "
            "ORDER BY ts", (since,))]
    finally:
        conn.close()

    kinds: dict[str, dict] = {}
    for gm in games:
        k = kinds.setdefault(gm["kind"], {"games": 0, "disc": 0, "reco": 0, "with_disc": 0, "bot": 0})
        k["games"] += 1
        k["disc"] += gm["disconnects"]
        k["reco"] += gm["reconnects"]
        k["with_disc"] += 1 if gm["disconnects"] else 0
        k["bot"] += gm["bot_took"]
    total = {"games": 0, "disc": 0, "reco": 0, "with_disc": 0, "bot": 0}
    for k in kinds.values():
        for f in total:
            total[f] += k[f]

    def per_game(k):
        g = k["games"]
        return dict(k, disc_per_game=round(k["disc"] / g, 2) if g else None,
                    reco_per_game=round(k["reco"] / g, 2) if g else None,
                    pct_disc=round(100 * k["with_disc"] / g, 1) if g else None)

    # Memory and lag per hour (largest of the hour), for the trend table.
    trend: dict[str, dict] = {}
    for s in samples:
        h = _hour(s["ts"])
        t = trend.setdefault(h, {"hour": h, "lag_max": 0.0, "rss_max": 0.0, "sockets_max": 0, "queue_max": 0})
        t["lag_max"] = max(t["lag_max"], s["lag_max_ms"] or 0)
        t["rss_max"] = max(t["rss_max"], s["rss_mb"] or 0)
        t["sockets_max"] = max(t["sockets_max"], s["sockets"] or 0)
        t["queue_max"] = max(t["queue_max"], s["write_queue"] or 0)
    lag_max = [s["lag_max_ms"] for s in samples if s["lag_max_ms"] is not None]
    lag_p95 = [s["lag_p95_ms"] for s in samples if s["lag_p95_ms"] is not None]
    rtts = [c["rtt_ms"] for c in clients if c["rtt_ms"] is not None]
    n_cl = len(clients)
    days = sorted(by_day)
    return {
        "hours": hours,
        "counts": counts,
        "disc_keys": DISC_KEYS,
        "reject_keys": REJECT_KEYS + ("other",),
        "days": [{"day": d, **{k: int(v) for k, v in by_day[d].items()}} for d in days],
        "kinds": {k: per_game(v) for k, v in sorted(kinds.items())},
        "total": per_game(total),
        "reconnect": {"n": len(rec), "median_ms": _median(rec), "p95_ms": _pct(rec, 95)},
        "lag": {"worst_ms": max(lag_max) if lag_max else None, "p95_median_ms": _median(lag_p95)},
        "rss": {"first": samples[0]["rss_mb"] if samples else None, "last": samples[-1]["rss_mb"] if samples else None,
                "max": max((s["rss_mb"] or 0) for s in samples) if samples else None},
        "sockets_max": max((s["sockets"] or 0) for s in samples) if samples else None,
        "queue_max": max((s["write_queue"] or 0) for s in samples) if samples else None,
        "trend": [trend[h] for h in sorted(trend)][-48:],
        "clients": {"n": n_cl, "rtt_median": _median(rtts),
                    "standalone_pct": round(100 * sum(c["standalone"] for c in clients) / n_cl, 1) if n_cl else None,
                    "polling_pct": round(100 * sum(c["transport"] == "polling" for c in clients) / n_cl, 1) if n_cl else None,
                    "reconnects": sum(c["reconnects"] for c in clients),
                    "taps_blocked": sum(c["taps_blocked"] for c in clients)},
        "live": {"sockets": _sockets, "rss_mb": rss_mb(), "lag": lag_now()},
    }
