"""Cisco Jabber persistent chat exports: '[YYYY-MM-DD HH:MM:SS] <Name> text'.

Used as the backup channel when office IT (Teams, SharePoint) is down. A leading '!' marks
an urgent message, as in the Teams exports.
"""
from __future__ import annotations

import re
from typing import Iterator

from ..context import Context
from ..schema import MessageEvent
from ..textutil import clean_text, guess_lang, slug
from ..timeparse import iso

_ROOM = re.compile(r"room:\s*(?P<room>.+?)\s*(?:-\s*\[|$)")
_LINE = re.compile(r"^\[(?P<when>\d{4}-\d{2}-\d{2}[ T]\d{1,2}:\d{2}(?::\d{2})?)\]\s*<(?P<who>[^>]+)>\s?(?P<text>.*)$")


def read(ctx: Context) -> Iterator[MessageEvent]:
    for path in sorted((ctx.root / "jabber").glob("*.txt")):
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        room = path.stem
        entries: list[dict] = []
        for lineno, raw in enumerate(lines, start=1):
            if raw.startswith("#"):
                m = _ROOM.search(raw)
                if m:
                    room = m.group("room")
                continue
            m = _LINE.match(raw)
            if m:
                entries.append({"line": lineno, **m.groupdict()})
            elif entries and raw.strip():
                entries[-1]["text"] += "\n" + raw
        members = sorted({e["who"].strip() for e in entries})
        for e in entries:
            sent = ctx.dt(e["when"])
            text = clean_text(e["text"])
            urgent = text.startswith("!")
            yield MessageEvent(
                id=f"jabber/{slug(path.stem)}#L{e['line']}", source="jabber", kind="message",
                channel=f"Jabber: {room}", sent_at=iso(sent), time_quality="exact" if sent else "unknown",
                text=text, author=ctx.roster.resolve(e["who"]),
                recipients=ctx.channel_members(f"Jabber {room}", members, exclude=e["who"].strip()),
                lang=guess_lang(text), importance="high" if urgent else "normal",
                locator={"file": path.relative_to(ctx.root).as_posix(), "line": e["line"]},
                fields={"room": room},
            )
