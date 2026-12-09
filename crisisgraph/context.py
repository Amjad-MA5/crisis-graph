"""Scenario context shared by all adapters: folder, date, timezone, roster, warnings."""
from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from pathlib import Path

from .roster import Roster
from .schema import Recipient
from .timeparse import parse_datetime

DEFAULT_TZ = timezone(timedelta(hours=1))  # Europe/Brussels in winter (CET)


@dataclass
class Context:
    root: Path
    scenario: str
    date: date
    tz: tzinfo
    roster: Roster
    warnings: list[str] = field(default_factory=list)

    def at(self, t: time, day: date | None = None) -> datetime:
        return datetime.combine(day or self.date, t).replace(tzinfo=self.tz)

    def dt(self, value) -> datetime | None:
        return parse_datetime(value, self.tz, self.date)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def channel_members(self, channel_raw: str, members: list[str], exclude: str | None = None) -> list[Recipient]:
        """Recipients of a group post: the channel itself plus every known member except the author."""
        out = [Recipient(raw=channel_raw, kind="channel", reach="channel")]
        for m in members:
            if m != exclude:
                out.append(self.roster.recipient(m, "channel"))
        return out


def _first_timestamp(root: Path) -> datetime | None:
    for p in sorted((root / "teams").glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8-sig"))
            for m in d.get("messages", []):
                ts = m.get("createdDateTime")
                if ts:
                    return datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except (ValueError, OSError):
            continue
    for p in sorted((root / "social").glob("*.csv")):
        try:
            with p.open(encoding="utf-8-sig", newline="") as fh:
                for row in csv.DictReader(fh):
                    ts = row.get("timestamp")
                    if ts:
                        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except (ValueError, OSError):
            continue
    return None


def _scenario_id(root: Path) -> str:
    inc = root / "incident.json"
    if inc.exists():
        try:
            return json.loads(inc.read_text(encoding="utf-8"))["id"]
        except (ValueError, KeyError):
            pass
    readme = root / "README.md"
    if readme.exists():
        m = re.search(r"\b(SYN-\d{4}-[A-Z0-9]+)\b", readme.read_text(encoding="utf-8", errors="replace"))
        if m:
            return m.group(1)
    for p in root.rglob("*"):
        m = re.search(r"(SYN-\d{4}-[A-Z0-9]+)", p.name)
        if m:
            return m.group(1)
    return root.resolve().name


def build_context(root: Path, date_arg: str | None = None, utc_offset: str | None = None) -> Context:
    root = Path(root)
    inc = root / "incident.json"            # live incidents describe themselves
    if inc.exists():
        meta = json.loads(inc.read_text(encoding="utf-8"))
        date_arg = date_arg or meta.get("date")
        utc_offset = utc_offset or meta.get("utc_offset")
    first = _first_timestamp(root)
    if utc_offset:
        sign = -1 if utc_offset.startswith("-") else 1
        hh, mm = (utc_offset.lstrip("+-").split(":") + ["0"])[:2]
        tz: tzinfo = timezone(sign * timedelta(hours=int(hh), minutes=int(mm)))
    elif first is not None and first.tzinfo is not None:
        tz = first.tzinfo
    else:
        tz = DEFAULT_TZ
    if date_arg:
        day = date.fromisoformat(date_arg)
    elif first is not None:
        day = first.astimezone(tz).date()
    else:
        raise SystemExit("Could not infer the scenario date; pass --date YYYY-MM-DD")
    roster_path = next(iter(sorted(root.glob("roster*.csv"))), root / "roster.csv")
    ctx = Context(root=root, scenario=_scenario_id(root), date=day, tz=tz, roster=Roster.load(roster_path))
    if not ctx.roster.rows:
        ctx.warn(f"No roster found in {root}; senders will stay unresolved")
    return ctx
