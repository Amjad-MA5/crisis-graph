"""Quarter-hour arithmetic. Internally UTC; shown in Europe/Brussels with full date.

Belgian offsets are whole hours (+01:00 / +02:00), so flooring to 15 minutes in UTC gives the same
quarter-hour as flooring in local time, also on daylight-saving days. Intervals are [start, end)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

BRU = ZoneInfo("Europe/Brussels")
QH = timedelta(minutes=15)


def utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("naive datetime: give a timezone")
    return dt.astimezone(timezone.utc)


def quarter_hour(now: datetime) -> tuple[datetime, datetime]:
    """The quarter-hour that contains `now`: inclusive start, exclusive end (both UTC)."""
    n = utc(now)
    start = n.replace(minute=n.minute - n.minute % 15, second=0, microsecond=0)
    return start, start + QH


def parse(s: str | None) -> datetime | None:
    if not s:
        return None
    return utc(datetime.fromisoformat(s.replace("Z", "+00:00")))


def iso(dt: datetime) -> str:
    return utc(dt).isoformat().replace("+00:00", "Z")


def local(dt: datetime, with_date: bool = True) -> str:
    """'Thu 10 Dec 2026, 13:00 (UTC+01:00)' — offset shown so the repeated hour in October is unambiguous."""
    d = utc(dt).astimezone(BRU)
    off = d.strftime("%z")
    off = f"UTC{off[:3]}:{off[3:]}"
    return (d.strftime("%a %d %b %Y, %H:%M") if with_date else d.strftime("%H:%M")) + f" ({off})"


def interval_label(start: datetime, end: datetime | None = None) -> str:
    end = end or start + QH
    a, b = utc(start).astimezone(BRU), utc(end).astimezone(BRU)
    return f"{a:%H:%M}–{b:%H:%M} · {a:%a %d %b %Y} (Europe/Brussels, UTC{a.strftime('%z')[:3]}:{a.strftime('%z')[3:]})"


def age_text(seconds: float) -> str:
    s = max(0, int(seconds))
    if s < 90:
        return f"{s} s"
    if s < 5400:
        return f"{s // 60} min"
    if s < 2 * 86400:
        return f"{s // 3600} h {s % 3600 // 60} min"
    return f"{s // 86400} days"
