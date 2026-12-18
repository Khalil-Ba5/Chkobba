"""Performance reports sent from the hidden overlay (js/perf.js, ?perf=1).

A report is a summary of numbers (FPS, dropped frames, longest frame, long
tasks, tap-to-answer, real against intended animation durations) and the kind
of device. No player id, name or IP is stored. Only the most recent KEEP
reports are kept. Admin → Performance reads them.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from models.db import get_connection

KEEP = 300
MAX_BYTES = 12000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean(v, depth: int = 0):
    """Numbers, short strings, booleans, small dicts: nothing else survives."""
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return v if abs(v) < 1e9 else None
    if isinstance(v, str):
        return " ".join(v.split())[:60]
    if isinstance(v, dict) and depth < 3:
        return {str(k)[:30]: _clean(x, depth + 1) for k, x in list(v.items())[:40]}
    return None


def add(report) -> bool:
    """Store one report. False when it makes no sense."""
    if not isinstance(report, dict) or not isinstance(report.get("env"), dict):
        return False
    clean = _clean(report)
    text = json.dumps(clean, separators=(",", ":"))
    if len(text) > MAX_BYTES:
        return False
    conn = get_connection()
    try:
        conn.execute("INSERT INTO perf_reports (created_at, data) VALUES (?, ?)", (_now(), text))
        conn.execute("DELETE FROM perf_reports WHERE id <= (SELECT MAX(id) FROM perf_reports) - ?", (KEEP,))
        conn.commit()
        return True
    finally:
        conn.close()


def recent(limit: int = 60) -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute("SELECT id, created_at, data FROM perf_reports ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        try:
            d = json.loads(r["data"])
        except (ValueError, TypeError):
            continue
        d["_id"], d["_at"] = r["id"], r["created_at"]
        out.append(d)
    return out
