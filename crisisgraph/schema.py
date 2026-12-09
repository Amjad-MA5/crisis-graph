"""The one event format every adapter produces.

Every input (a Teams post, a call note, a spreadsheet row, a section of an
EECOMM export, a tweet...) becomes a MessageEvent. Downstream stages (claim
extraction, the graph, the replay engine) only ever see MessageEvents, so
adding a channel means adding one adapter and nothing else.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

# Where the event came from (one adapter each).
SOURCES = (
    "teams", "jabber", "whatsapp", "email", "call", "transcript", "social", "sms",
    "eecomm", "logging", "press", "form", "notes", "api",
)

# What kind of record it is.
#   message          something a person said or wrote to others
#   system           channel bookkeeping (group created, member added)
#   publication      public output: press release, news article, official post
#   snapshot_section part of a document that overwrites itself (EECOMM, post-its, overview tab)
#   log_entry        a row in a logging workbook
#   form             a structured form exchanged between organisations
KINDS = ("message", "system", "publication", "snapshot_section", "log_entry", "form")

# How much to trust sent_at.
#   exact      timestamp with seconds from the source system
#   minute     clock time to the minute (most sources)
#   inherited  row had no time; took the previous row's time
#   export     no time at all; set to the export/snapshot time of the document
#   unknown    could not be determined
TIME_QUALITY = ("exact", "minute", "inherited", "export", "unknown")

# How a recipient was reached.
#   direct     named recipient (call, email To, form addressee)
#   cc         email Cc
#   channel    member of the Teams channel / WhatsApp group / meeting: probably saw it
#   broadcast  mass SMS or alert to a defined audience
#   public     anyone (social media, press, public alert)
REACH = ("direct", "cc", "channel", "broadcast", "public")

# What a Party is.
PARTY_KINDS = ("person", "cell", "org", "channel", "group", "public", "system", "unknown")


@dataclass
class Party:
    """A sender or receiver, as written in the source plus what the roster resolved it to."""

    raw: str
    kind: str = "unknown"
    person: str | None = None
    role: str | None = None
    cell: str | None = None
    org: str | None = None


@dataclass
class Recipient(Party):
    reach: str = "direct"


@dataclass
class MessageEvent:
    id: str                      # stable, human-readable: "<source>/<file-slug>#<locator>"
    source: str                  # one of SOURCES
    kind: str                    # one of KINDS
    channel: str                 # human-readable channel name, e.g. "Teams: General"
    sent_at: str | None          # ISO 8601 with UTC offset: when this entered the record
    time_quality: str            # one of TIME_QUALITY
    text: str                    # cleaned text, exercise label removed
    author: Party | None = None
    logged_by: Party | None = None   # secretary / speech-to-text / tool that wrote it down
    recipients: list[Recipient] = field(default_factory=list)
    lang: str | None = None
    title: str | None = None         # email subject, press headline, logging tab name
    reply_to: str | None = None      # id of the event this one answers, when known
    importance: str | None = None
    sensitivity: str | None = None   # e.g. "Restricted" from a Microsoft sensitivity label
    locator: dict[str, Any] = field(default_factory=dict)  # file + line/row/page/section
    fields: dict[str, Any] = field(default_factory=dict)   # source-specific structured extras
    scenario: str | None = None      # e.g. "SYN-2027-S2"; ids are unique within a scenario

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
