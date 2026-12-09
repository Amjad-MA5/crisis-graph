"""Structured forms exchanged with authorities (.docx with a key/value table)."""
from __future__ import annotations

import re
from typing import Iterator

from ..context import Context
from ..office import read_docx
from ..schema import MessageEvent, Party, Recipient
from ..textutil import clean_text, fold, guess_lang, slug
from ..timeparse import find_clock, iso, parse_clock

_ISSUER_KEYS = ("issuer", "organisation", "organization", "from", "sender")
_TIME_KEYS = ("time", "time of notification", "tijd", "heure")
_RECIPIENT_KEYS = ("partners", "to", "recipients", "addressees")


def read(ctx: Context) -> Iterator[MessageEvent]:
    for path in sorted((ctx.root / "forms").glob("*.docx")):
        doc = read_docx(path)
        paras = [p for p in (clean_text(x) for x in doc.paragraphs) if p]
        title = paras[0] if paras else path.stem
        fields: dict[str, str] = {}
        for table in doc.tables:
            for row in table:
                if len(row) >= 2 and row[0].strip():
                    fields[row[0].strip()] = clean_text(row[1])
        lower = {fold(k): v for k, v in fields.items()}
        clock = next((parse_clock(lower[k]) for k in _TIME_KEYS if k in lower and parse_clock(lower[k])), None)
        if clock is None:
            clock = find_clock(title)
        if clock is None:  # sample files start with HHMM_
            fm = re.match(r"^(\d{2})(\d{2})_", path.name)
            clock = parse_clock(f"{fm[1]}:{fm[2]}") if fm else None
        issuer_raw = next((lower[k] for k in _ISSUER_KEYS if k in lower), None)
        author = ctx.roster.resolve(issuer_raw) if issuer_raw else Party(raw="unknown")
        recipients: list[Recipient] = []
        for k in _RECIPIENT_KEYS:
            if k in lower:
                recipients += [ctx.roster.recipient(x.strip(), "direct") for x in re.split(r",|;", lower[k]) if x.strip()]
        if not recipients and "nccn" in fold(title) and author.org != "NCCN":
            recipients.append(ctx.roster.recipient("NCCN", "direct"))
        text = "\n".join([title] + [f"{k}: {v}" for k, v in fields.items()] + paras[1:])
        yield MessageEvent(
            id=f"form/{slug(path.stem)}", source="form", kind="form", channel="Forms",
            sent_at=iso(ctx.at(clock)) if clock else None, time_quality="minute" if clock else "unknown",
            text=text, author=author, recipients=recipients, lang=guess_lang(text), title=title,
            sensitivity=doc.sensitivity, locator={"file": path.relative_to(ctx.root).as_posix()},
            fields={"form_fields": fields, "tracked_changes": doc.tracked},
        )
