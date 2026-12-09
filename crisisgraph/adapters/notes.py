"""Whiteboard notes, post-it exports and local logging copies.

A header line gives board, time and author: 'Board name — 2027-02-25 12:35 — Femke Jansen'.
Every later non-empty line is one item: '[post-it] ...', a bullet, or free handwriting.
Items are released at the export time; a clock at the start of a line ('11:25 SharePoint
down') is kept in fields.line_clock, because when the line was written is unknown.
"""
from __future__ import annotations

import re
from typing import Iterator

from ..context import Context
from ..schema import MessageEvent, Recipient
from ..textutil import SYNTHETIC_LABEL, clean_text, guess_lang, slug
from ..timeparse import iso, parse_clock

_HEADER = re.compile(r"^(?P<board>.+?)\s+[—–-]\s+(?P<when>\d{4}-\d{2}-\d{2}[ T]\d{1,2}:\d{2})\s+[—–-]\s+(?P<who>.+)$")
_TAGGED = re.compile(r"^\s*\[(?P<tag>[\w -]+)\]\s*(?P<text>.+)$")
_BULLET = re.compile(r"^\s*[-*•]\s+(?P<text>.+)$")
_LEADING_CLOCK = re.compile(r"^\s*(\d{1,2}[:hu]\d{2})\b")


def read(ctx: Context) -> Iterator[MessageEvent]:
    for path in sorted((ctx.root / "notes").glob("*.txt")):
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        board, when, who, header_line = path.stem, None, None, 0
        for i, ln in enumerate(lines[:5], start=1):
            m = _HEADER.match(clean_text(ln))
            if m:
                board, when, who, header_line = m.group("board"), ctx.dt(m.group("when")), m.group("who"), i
                break
        n = 0
        for lineno, ln in enumerate(lines, start=1):
            if lineno <= header_line or not ln.strip() or SYNTHETIC_LABEL.fullmatch(ln.strip()):
                continue
            tag = None
            m = _TAGGED.match(ln)
            if m and not m.group("tag").upper().startswith("SYNTHETIC"):
                tag, body = m.group("tag"), m.group("text")
            elif _BULLET.match(ln):
                body = _BULLET.match(ln).group("text")
            else:
                body = ln
            text = clean_text(body)
            if not text:
                continue
            n += 1
            cm = _LEADING_CLOCK.match(text)
            clock = parse_clock(cm.group(1)) if cm else None
            yield MessageEvent(
                id=f"notes/{slug(path.stem)}#L{lineno}", source="notes", kind="snapshot_section",
                channel=f"Board: {board}", sent_at=iso(when), time_quality="export" if when else "unknown",
                text=text, author=ctx.roster.resolve(who) if who else None,
                logged_by=ctx.roster.resolve(who) if who else None,
                recipients=[Recipient(raw=board, kind="group", reach="channel")],
                lang=guess_lang(text), title=board,
                locator={"file": path.relative_to(ctx.root).as_posix(), "line": lineno},
                fields={"board": board, "item_tag": tag, "item_index": n, "snapshot_at": iso(when),
                        "line_clock": iso(ctx.at(clock, when.date() if when else None)) if clock else None},
            )
