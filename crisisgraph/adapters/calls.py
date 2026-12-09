"""Call notes written by secretaries: header (From / To / Medium / Logged by), then the note."""
from __future__ import annotations

import re
from typing import Iterator

from ..context import Context
from ..schema import MessageEvent
from ..textutil import clean_text, guess_lang, slug
from ..timeparse import iso

_HEADER = re.compile(r"^(From|To|Cc|Medium|Logged by)\s*:\s*(.*)$", re.I)
_WHEN = re.compile(r"(\d{4}-\d{2}-\d{2}[ T]\d{1,2}:\d{2}(?::\d{2})?)")


def _name(spec: str) -> str:
    """'Kapt. Dirk Stevens (Officer on duty (OVD), HVZ ...)' -> 'Kapt. Dirk Stevens'."""
    return spec.split(" (", 1)[0].strip()


def read(ctx: Context) -> Iterator[MessageEvent]:
    for path in sorted((ctx.root / "calls").glob("*.txt")):
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        header: dict[str, str] = {}
        sent = None
        body_start = None
        for i, ln in enumerate(lines):
            if sent is None and _WHEN.search(ln):
                sent = ctx.dt(_WHEN.search(ln).group(1))
            m = _HEADER.match(ln.strip())
            if m:
                header[m.group(1).lower()] = m.group(2).strip()
            elif re.match(r"^\s*-{5,}\s*$", ln):
                body_start = i + 1
                break
        if body_start is None:  # no separator: body = everything after the last header line
            body_start = max((i for i, ln in enumerate(lines) if _HEADER.match(ln.strip())), default=-1) + 1
        text = clean_text("\n".join(lines[body_start:]))
        if sent is None:
            ctx.warn(f"{path.name}: no call time found")
        recipients = [ctx.roster.recipient(_name(x), "direct") for x in re.split(r";", header.get("to", "")) if x.strip()]
        recipients += [ctx.roster.recipient(_name(x), "cc") for x in re.split(r";", header.get("cc", "")) if x.strip()]
        yield MessageEvent(
            id=f"call/{slug(path.stem)}", source="call", kind="message",
            channel=f"Call ({header.get('medium', 'phone')})",
            sent_at=iso(sent), time_quality="minute" if sent else "unknown",
            text=text, author=ctx.roster.resolve(_name(header.get("from", ""))),
            logged_by=ctx.roster.resolve(header["logged by"]) if header.get("logged by") else None,
            recipients=recipients, lang=guess_lang(text),
            locator={"file": path.relative_to(ctx.root).as_posix(), "line": body_start + 1},
            fields={"medium": header.get("medium"), "from_spec": header.get("from"), "to_spec": header.get("to")},
        )
