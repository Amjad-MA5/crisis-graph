"""WhatsApp group exports (Android 'dd/mm/yyyy, HH:MM - Name: text' and iOS '[dd/mm/yyyy, HH:MM:SS] Name: text')."""
from __future__ import annotations

import re
from datetime import date, datetime, time
from typing import Iterator

from ..context import Context
from ..schema import MessageEvent, Party
from ..textutil import clean_text, guess_lang, slug
from ..timeparse import iso

_ANDROID = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2,4}),? (\d{1,2}):(\d{2})(?::(\d{2}))? - (.*)$")
_IOS = re.compile(r"^‎?\[(\d{1,2})/(\d{1,2})/(\d{2,4}),? (\d{1,2}):(\d{2})(?::(\d{2}))?\] (.*)$")
_CREATED = re.compile(r'created group "(.+?)"')
_ADDED = re.compile(r"\badded (.+)$")
_SKIP = ("end-to-end encrypted",)


def _parse(path) -> tuple[str | None, list[dict]]:
    group = None
    entries: list[dict] = []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        m = _ANDROID.match(raw) or _IOS.match(raw)
        if not m:
            if entries and raw.strip():
                entries[-1]["text"] += "\n" + raw  # continuation of a multi-line message
            continue
        d, mo, y, h, mi, s, rest = m.groups()
        year = int(y) + (2000 if len(y) == 2 else 0)
        when = datetime.combine(date(year, int(mo), int(d)), time(int(h), int(mi), int(s or 0)))
        sender, sep, text = rest.partition(": ")
        if not sep or len(sender) > 80:
            if any(k in rest for k in _SKIP):
                continue
            cm = _CREATED.search(rest)
            if cm:
                group = cm.group(1)
            entries.append({"line": lineno, "when": when, "sender": None, "text": rest, "seconds": bool(s)})
        else:
            entries.append({"line": lineno, "when": when, "sender": sender.strip(), "text": text, "seconds": bool(s)})
    return group, entries


def read(ctx: Context) -> Iterator[MessageEvent]:
    for path in sorted((ctx.root / "whatsapp").glob("*.txt")):
        group, entries = _parse(path)
        stem = re.sub(r"^WhatsApp Chat (?:- |with )", "", path.stem)
        group = group or stem
        members = sorted({e["sender"] for e in entries if e["sender"]})
        for e in entries:
            am = _ADDED.search(e["text"]) if e["sender"] is None else None
            if am:
                members.extend(x.strip() for x in re.split(r",| and ", am.group(1)) if x.strip())
        members = sorted(set(members))
        for e in entries:
            sent = e["when"].replace(tzinfo=ctx.tz)
            text = clean_text(e["text"])
            is_system = e["sender"] is None
            author = Party(raw="WhatsApp", kind="system") if is_system else ctx.roster.resolve(e["sender"])
            yield MessageEvent(
                id=f"whatsapp/{slug(stem)}#L{e['line']}",
                source="whatsapp", kind="system" if is_system else "message",
                channel=f"WhatsApp: {group}", sent_at=iso(sent),
                time_quality="exact" if e["seconds"] else "minute",
                text=text, author=author,
                recipients=ctx.channel_members(f"WhatsApp {group}", members, exclude=e["sender"]),
                lang=guess_lang(text),
                locator={"file": path.relative_to(ctx.root).as_posix(), "line": e["line"]},
                fields={"group": group},
            )
