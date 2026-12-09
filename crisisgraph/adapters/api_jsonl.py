"""Live inbox: messages pushed through the ingest API (or written by a connector) as JSON Lines.

File: <incident>/api/*.jsonl, one message per line:
    {"id": "optional-stable-id", "source": "teams|whatsapp|email|call|sms|social|jabber|logging|eecomm|...",
     "channel": "Teams: General", "sent_at": "2027-02-11T07:47:00+01:00", "author": "Michiel De Smet",
     "recipients": ["Ann Lemmens"], "reach": "channel", "text": "...", "title": null, "lang": null}
Names are resolved through the incident's roster like every other channel. Malformed lines are
reported as warnings and skipped; they never stop the rest of the inbox.
"""
from __future__ import annotations

import json
from typing import Iterator

from ..context import Context
from ..schema import KINDS, SOURCES, MessageEvent
from ..textutil import clean_text, guess_lang

KIND_OF = {"logging": "log_entry", "eecomm": "snapshot_section", "notes": "snapshot_section", "press": "publication",
           "form": "form"}


def read(ctx: Context) -> Iterator[MessageEvent]:
    for path in sorted((ctx.root / "api").glob("*.jsonl")):
        rel = path.relative_to(ctx.root).as_posix()
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
                text = clean_text(str(r["text"]))
                when = ctx.dt(r["sent_at"])
                if not text or when is None:
                    raise ValueError("missing text or time")
            except Exception as exc:  # report, never drop silently
                ctx.warn(f"{rel} line {n}: {type(exc).__name__}: {exc}")
                continue
            source = r.get("source") if r.get("source") in SOURCES else "teams"
            kind = r.get("kind") if r.get("kind") in KINDS else KIND_OF.get(source, "message")
            reach = r.get("reach") or ("public" if source in ("social", "press") else "channel")
            recips = [ctx.roster.recipient(x, reach) for x in (r.get("recipients") or []) if isinstance(x, str)]
            author = r.get("author")
            yield MessageEvent(
                id=f"api/{r.get('id') or f'{path.stem}#L{n}'}", source=source, kind=kind,
                channel=str(r.get("channel") or f"Live: {source}"), sent_at=when.isoformat(),
                time_quality="exact" if r.get("seconds") else "minute", text=text,
                author=ctx.roster.resolve_account(author) if isinstance(author, str) and author.startswith("@")
                else ctx.roster.resolve(author if isinstance(author, str) else None),
                recipients=recips, lang=r.get("lang") or guess_lang(text), title=r.get("title"),
                locator={"file": rel, "line": n, "origin": r.get("origin")},
                fields={k: v for k, v in (r.get("fields") or {}).items()} if isinstance(r.get("fields"), dict) else {})
