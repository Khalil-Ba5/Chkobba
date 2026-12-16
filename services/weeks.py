"""Days and weeks as players in Tunisia live them (Africa/Tunis, UTC+1, no
daylight saving since 2009). The daily reward's day and the leaderboard's
week (Monday 00:00 to Monday 00:00) both come from here, always from the
server's clock: a phone's clock or time zone never matters.

``now()`` is the one source of the current time, so tests can move it.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Africa/Tunis")
except Exception:                       # no time zone data on this machine: the same fixed offset
    TZ = timezone(timedelta(hours=1), "Africa/Tunis")


def now() -> datetime:
    return datetime.now(timezone.utc)


def local_day(t: datetime | None = None) -> date:
    """Today's date in Tunis (or the date of *t*, an aware time)."""
    return (t or now()).astimezone(TZ).date()


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def week_key(d: date | None = None) -> str:
    """The week a day belongs to, as its Monday: "2026-12-14"."""
    return monday(d or local_day()).isoformat()


def week_bounds(key: str | None = None) -> tuple[datetime, datetime]:
    """(start, end) of a week in UTC: Monday 00:00 Tunis to the next Monday."""
    m = date.fromisoformat(key) if key else monday(local_day())
    start = datetime.combine(m, time(0), TZ).astimezone(timezone.utc)
    return start, start + timedelta(days=7)


def previous_week(key: str | None = None) -> str:
    m = date.fromisoformat(key) if key else monday(local_day())
    return (m - timedelta(days=7)).isoformat()


def iso(t: datetime) -> str:
    """The form player_matches.ended_at is written in (UTC, isoformat)."""
    return t.astimezone(timezone.utc).isoformat()


def seconds_to_reset() -> int:
    return max(0, int((week_bounds()[1] - now()).total_seconds()))
