"""Parse the many time formats found in crisis data into timezone-aware datetimes.

Seen in the sample data: '07u42' (Dutch), '08h45' (French), '09:20', '[08:00:17]',
Excel day fractions (0.3319444), ISO 8601, RFC 2822 email dates,
WhatsApp '11/02/2027, 07:56', EECOMM 'Thursday, 11 February 2027 08:45:00'.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, tzinfo
from email.utils import parsedate_to_datetime

_CLOCK = re.compile(r"^\s*(\d{1,2})\s*[:hHuU.]\s*(\d{2})(?:\s*:\s*(\d{2}))?\s*$")
_HOUR_ONLY = re.compile(r"^\s*(\d{1,2})\s*[hHuU]\s*$")
_CLOCK_IN_TEXT = re.compile(r"(?<![\d.,])(\d{1,2})\s*[:hHuU]\s*(\d{2})(?![\d.,])")

_STRPTIME_FORMATS = (
    "%d/%m/%Y, %H:%M", "%d/%m/%Y, %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S",
    "%d/%m/%y, %H:%M", "%d/%m/%y %H:%M",
    "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S",
    "%A, %d %B %Y %H:%M:%S", "%A, %d %B %Y %H:%M", "%d %B %Y %H:%M",
    "%d.%m.%Y %H:%M", "%d-%m-%Y %H:%M",
)


def excel_fraction_to_time(value: float) -> time | None:
    """Excel stores a time of day as a fraction of 24 h: 0.5 = 12:00."""
    if not 0 <= value < 1:
        return None
    secs = min(round(value * 86400), 86399)
    return time(secs // 3600, secs % 3600 // 60, secs % 60)


def excel_serial_to_datetime(value: float) -> datetime:
    """Excel serial date-time (days since 1899-12-30, Windows epoch)."""
    return datetime(1899, 12, 30) + timedelta(days=value)


def parse_clock(value) -> time | None:
    """A time of day from '07u42', '08h45', '09:20', '07:42:10', '8h', or an Excel fraction."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return excel_fraction_to_time(float(value))
    s = str(value).strip()
    if not s:
        return None
    m = _CLOCK.match(s)
    if m:
        h, mi, se = int(m[1]), int(m[2]), int(m[3] or 0)
        return time(h, mi, se) if h < 24 and mi < 60 and se < 60 else None
    m = _HOUR_ONLY.match(s)
    if m and int(m[1]) < 24:
        return time(int(m[1]), 0)
    try:
        return excel_fraction_to_time(float(s.replace(",", ".")))
    except ValueError:
        return None


def find_clock(text: str) -> time | None:
    """First clock time mentioned inside free text ('closed 08:31', 'Mise à jour 10h40')."""
    for m in _CLOCK_IN_TEXT.finditer(text or ""):
        h, mi = int(m[1]), int(m[2])
        if h < 24 and mi < 60:
            return time(h, mi)
    return None


def parse_datetime(value, tz: tzinfo, default_date: date | None = None) -> datetime | None:
    """Any full date-time string we have seen. Naive results get the scenario timezone."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        s = " ".join(str(value).split())
        if not s:
            return None
        dt = None
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            pass
        if dt is None:
            try:
                dt = parsedate_to_datetime(s)
            except (TypeError, ValueError, IndexError):
                dt = None
        if dt is None:
            for fmt in _STRPTIME_FORMATS:
                try:
                    dt = datetime.strptime(s, fmt)
                    break
                except ValueError:
                    continue
        if dt is None and default_date is not None:
            t = parse_clock(s)
            if t is not None:
                dt = datetime.combine(default_date, t)
        if dt is None:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat(timespec="seconds") if dt else None
