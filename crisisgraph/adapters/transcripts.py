"""Speech-to-text transcripts of crisis-room briefings: '[HH:MM:SS] Speaker: words'."""
from __future__ import annotations

import re
from typing import Iterator

from ..context import Context
from ..schema import MessageEvent, Party
from ..textutil import clean_text, guess_lang, slug
from ..timeparse import iso, parse_clock

_HEADER = re.compile(r"—\s*(?P<room>[^—]+?)\s*—\s*(?P<when>\d{4}-\d{2}-\d{2}[ T]\d{1,2}:\d{2})")
_TURN = re.compile(r"^\[(\d{1,2}:\d{2}(?::\d{2})?)\]\s*([^:]{1,80}?):\s*(.*)$")


def read(ctx: Context) -> Iterator[MessageEvent]:
    for path in sorted((ctx.root / "transcripts").glob("*.txt")):
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        room, start = "Crisis room", None
        for ln in lines[:5]:
            m = _HEADER.search(ln)
            if m:
                room, start = m.group("room").strip(), ctx.dt(m.group("when"))
                break
        day = start.date() if start else ctx.date
        turns: list[dict] = []
        for lineno, ln in enumerate(lines, start=1):
            m = _TURN.match(ln.strip())
            if m:
                turns.append({"line": lineno, "clock": m.group(1), "speaker": m.group(2).strip(), "text": m.group(3)})
            elif turns and ln.strip():
                turns[-1]["text"] += " " + ln.strip()
        speakers = sorted({t["speaker"] for t in turns})
        for n, t in enumerate(turns, start=1):
            clock = parse_clock(t["clock"])
            sent = ctx.at(clock, day) if clock else start
            text = clean_text(t["text"])
            yield MessageEvent(
                id=f"transcript/{slug(path.stem)}#T{n}", source="transcript", kind="message",
                channel=f"Briefing: {room}", sent_at=iso(sent),
                time_quality="exact" if clock and clock.second else "minute",
                text=text, author=ctx.roster.resolve(t["speaker"]),
                logged_by=Party(raw="speech-to-text", kind="system"),
                recipients=ctx.channel_members(f"Briefing {room}", speakers, exclude=t["speaker"]),
                lang=guess_lang(text),
                locator={"file": path.relative_to(ctx.root).as_posix(), "line": t["line"], "turn": n},
                fields={"round_start": iso(start), "room": room, "unedited_speech_to_text": True},
            )
