"""E-mails as RFC 822 .eml files. Replies are linked by In-Reply-To, else by subject ('RE: ...')."""
from __future__ import annotations

import email
import re
from email import policy
from email.utils import getaddresses
from typing import Iterator

from ..context import Context
from ..schema import MessageEvent
from ..textutil import clean_text, fold, guess_lang, slug, strip_html
from ..timeparse import iso

_PREFIX = re.compile(r"^\s*((re|tr|fw|fwd|aw|wg|antw)\s*:\s*)+", re.I)


def _norm_subject(s: str) -> str:
    return fold(_PREFIX.sub("", s or ""))


def read(ctx: Context) -> Iterator[MessageEvent]:
    events: list[MessageEvent] = []
    by_msgid: dict[str, str] = {}
    for path in sorted((ctx.root / "email").glob("*.eml")):
        msg = email.message_from_bytes(path.read_bytes(), policy=policy.default)
        body_part = msg.get_body(preferencelist=("plain", "html"))
        body = ""
        if body_part is not None:
            body = body_part.get_content()
            if body_part.get_content_type() == "text/html":
                body = strip_html(body)
        attachments = [p.get_filename() for p in msg.iter_attachments() if p.get_filename()]
        sent = ctx.dt(msg.get("Date"))
        recipients = []
        for header, reach in (("To", "direct"), ("Cc", "cc"), ("Bcc", "cc")):
            for name, addr in getaddresses(msg.get_all(header, [])):
                raw = f"{name} <{addr}>" if name else addr
                recipients.append(ctx.roster.recipient(raw, reach))
        subject = str(msg.get("Subject") or "")
        text = clean_text(body)
        ev = MessageEvent(
            id=f"email/{slug(path.stem)}", source="email", kind="message", channel="Email",
            sent_at=iso(sent), time_quality="exact" if sent else "unknown",
            text=text, author=ctx.roster.resolve(str(msg.get("From") or "")),
            recipients=recipients, lang=guess_lang(subject + " " + text), title=subject,
            importance=msg.get("Importance") or msg.get("X-Priority"),
            locator={"file": path.relative_to(ctx.root).as_posix()},
            fields={"message_id": msg.get("Message-ID"), "in_reply_to": msg.get("In-Reply-To"),
                    "attachments": attachments},
        )
        if msg.get("Message-ID"):
            by_msgid[msg["Message-ID"].strip()] = ev.id
        events.append(ev)

    # Link replies: header first, then the latest earlier mail whose subject matches.
    events.sort(key=lambda e: e.sent_at or "")
    for i, ev in enumerate(events):
        irt = (ev.fields.get("in_reply_to") or "").strip()
        if irt in by_msgid:
            ev.reply_to = by_msgid[irt]
            continue
        if not _PREFIX.match(ev.title or ""):
            continue
        want = _norm_subject(ev.title)
        for prev in reversed(events[:i]):
            have = _norm_subject(prev.title)
            if have and (have.startswith(want) or want.startswith(have)):
                ev.reply_to = prev.id
                break
    yield from events
