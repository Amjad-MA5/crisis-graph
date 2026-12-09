"""One adapter per channel. Each exposes read(ctx) -> iterator of MessageEvent.

To support a new channel: add a module with a read(ctx) function and register it here.
Adapters find their files by folder name under the scenario root (teams/, whatsapp/, ...),
the layout of Elia's sample dataset, which our own datasets copy.
"""
from __future__ import annotations

from typing import Callable, Iterator

from ..context import Context
from ..schema import MessageEvent
from . import (api_jsonl, calls, eecomm, email_eml, forms, jabber, logging_xlsx, notes, press, social, teams,
               transcripts, whatsapp)

ADAPTERS: dict[str, Callable[[Context], Iterator[MessageEvent]]] = {
    "teams": teams.read,
    "jabber": jabber.read,
    "whatsapp": whatsapp.read,
    "email": email_eml.read,
    "calls": calls.read,
    "transcripts": transcripts.read,
    "social": social.read,
    "eecomm": eecomm.read,
    "logging": logging_xlsx.read,
    "press": press.read,
    "forms": forms.read,
    "notes": notes.read,
    "api": api_jsonl.read,       # live inbox (ingest API / connectors)
}
