"""Microsoft Teams channel exports (one JSON file per channel, Graph API message shape)."""
from __future__ import annotations

import json
from typing import Iterator

from ..context import Context
from ..schema import MessageEvent
from ..textutil import clean_text, guess_lang, slug, strip_html
from ..timeparse import iso


def read(ctx: Context) -> Iterator[MessageEvent]:
    for path in sorted((ctx.root / "teams").glob("*.json")):
        d = json.loads(path.read_text(encoding="utf-8-sig"))
        messages = d.get("messages", []) if isinstance(d, dict) else d
        channel_full = (d.get("channel") if isinstance(d, dict) else None) or path.stem
        channel = channel_full.rsplit(" - ", 1)[-1] if " - " in channel_full else channel_full
        team = d.get("team") if isinstance(d, dict) else None

        def sender(m: dict) -> str:
            frm = m.get("from") or {}
            return ((frm.get("user") or frm.get("application") or {}).get("displayName")) or "unknown"

        members = sorted({sender(m) for m in messages} - {"unknown"})
        for i, m in enumerate(messages):
            mid = str(m.get("id") or i)
            body = m.get("body") or {}
            content = body.get("content") or ""
            if (body.get("contentType") or "").lower() == "html":
                content = strip_html(content)
            text = clean_text(content)
            who = sender(m)
            sent = ctx.dt(m.get("createdDateTime"))
            recipients = ctx.channel_members(f"Teams {channel_full}", members, exclude=who)
            for mention in m.get("mentions") or []:
                name = ((mention.get("mentioned") or {}).get("user") or {}).get("displayName")
                if name:
                    recipients.append(ctx.roster.recipient(name, "direct"))
            kind = "system" if m.get("messageType") not in (None, "message") else "message"
            reply = m.get("replyToId")
            yield MessageEvent(
                id=f"teams/{slug(channel)}#{mid}",
                source="teams", kind=kind, channel=f"Teams: {channel}",
                sent_at=iso(sent), time_quality="exact" if sent else "unknown",
                text=text, author=ctx.roster.resolve(who), recipients=recipients,
                lang=guess_lang(text), importance=m.get("importance"),
                reply_to=f"teams/{slug(channel)}#{reply}" if reply else None,
                locator={"file": path.relative_to(ctx.root).as_posix(), "message_id": mid, "index": i},
                fields={"team": team, "channel_full": channel_full,
                        "deleted": bool(m.get("deletedDateTime")),
                        "attachments": [a.get("name") for a in m.get("attachments") or []]},
            )
