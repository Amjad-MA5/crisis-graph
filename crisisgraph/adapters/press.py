"""Press releases (.docx) and news articles (.html).

A news article that was updated later ('Mise à jour 10h40: ...') is split: the original at its
publication time, each update paragraph at its own time. Otherwise the replay would show
information before it existed.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Iterator

from ..context import Context
from ..office import read_docx
from ..schema import MessageEvent, Party, Recipient
from ..textutil import clean_text, guess_lang, slug
from ..timeparse import iso, parse_clock

_RELEASE_HEADER = re.compile(r"^(?P<org>.+?)\s+[—–-]\s+(?P<when>\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}[:hu]\d{2})")
_LANG = re.compile(r"^(?:Language|Langue|Taal)\s*:\s*(\w+)", re.I)
_STATUS = re.compile(r"_(published|draft|final|approved|internal)_", re.I)
_UPDATE = re.compile(r"^(?:Mise à jour|Update(?:d)?|Bijgewerkt|Update:)\s*:?\s*(\d{1,2}\s*[:hu]\s*\d{2})\s*:?\s*(.*)$", re.I)
_VOID = {"meta", "br", "img", "link", "input", "hr", "source"}


class _Article(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.title = self.h1 = self.outlet = ""
        self.published = self.lang = self.site_name = None
        self.paras: list[str] = []
        self.notes: list[str] = []
        self._buf: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html":
            self.lang = a.get("lang")
        if tag == "time" and a.get("datetime") and not self.published:
            self.published = a["datetime"]
        if tag == "meta" and a.get("property") == "og:site_name":
            self.site_name = a.get("content")
        if tag in _VOID:
            return
        self.stack.append(tag)
        if tag in ("p", "h1", "h2", "h3", "title", "li"):
            self._buf = []

    def handle_endtag(self, tag):
        if tag in ("p", "h1", "h2", "h3", "title", "li") and self._buf is not None:
            txt = " ".join("".join(self._buf).split())
            if tag == "title":
                self.title = txt
            elif tag == "h1":
                self.h1 = self.h1 or txt
            elif tag in ("h2", "h3") and not self.outlet and "article" not in self.stack:
                self.outlet = txt
            elif txt:
                (self.paras if "article" in self.stack else self.notes).append(txt)
            self._buf = None
        if tag in self.stack:
            while self.stack and self.stack.pop() != tag:
                pass

    def handle_data(self, data):
        if self._buf is not None:
            self._buf.append(data)


def _releases(ctx: Context) -> Iterator[MessageEvent]:
    for path in sorted((ctx.root / "press").glob("*.docx")):
        doc = read_docx(path)
        paras = [clean_text(p) for p in doc.paragraphs]
        paras = [p for p in paras if p]
        org, sent, lang, title, body = None, None, None, None, []
        for p in paras:
            hm = _RELEASE_HEADER.match(p)
            lm = _LANG.match(p)
            if hm and sent is None:
                org, sent = hm.group("org"), ctx.dt(hm.group("when").replace("u", ":").replace("h", ":"))
            elif lm:
                lang = lm.group(1).lower()
            elif p.upper() in ("PRESS RELEASE", "COMMUNIQUÉ DE PRESSE", "PERSBERICHT"):
                continue
            elif title is None and sent is not None:
                title = p
            elif sent is not None:
                body.append(p)
        status = (_STATUS.search(path.name) or [None, "unknown"])[1].lower()
        text = "\n".join(([title] if title else []) + body)
        public = status in ("published", "final")
        yield MessageEvent(
            id=f"press/{slug(path.stem)}", source="press", kind="publication" if public else "message",
            channel="Press release", sent_at=iso(sent), time_quality="minute" if sent else "unknown",
            text=text, author=ctx.roster.resolve(re.sub(r"\(.*?\)", "", org or "").strip()) if org else Party(raw="unknown"),
            recipients=[Recipient(raw="public", kind="public", reach="public")] if public
            else [Recipient(raw="internal draft", kind="group", reach="channel")],
            lang=lang or guess_lang(text), title=title, sensitivity=doc.sensitivity,
            locator={"file": path.relative_to(ctx.root).as_posix()},
            fields={"status": status, "tracked_changes": doc.tracked},
        )


def _articles(ctx: Context) -> Iterator[MessageEvent]:
    for path in sorted((ctx.root / "press").glob("*.htm*")):
        a = _Article()
        a.feed(path.read_text(encoding="utf-8-sig", errors="replace"))
        outlet = a.site_name or a.outlet or "unknown outlet"
        published = ctx.dt(a.published)
        original, updates = [], []
        for p in a.paras:
            um = _UPDATE.match(p)
            clock = parse_clock(um.group(1).replace(" ", "")) if um else None
            if um and clock:
                updates.append((clock, um.group(2)))
            else:
                original.append(p)
        headline = a.h1 or a.title
        base = slug(path.stem)
        author = Party(raw=outlet, kind="org", org=outlet)
        rel = path.relative_to(ctx.root).as_posix()
        text = clean_text("\n".join([headline] + original))
        yield MessageEvent(
            id=f"press/{base}", source="press", kind="publication", channel=f"News: {outlet}",
            sent_at=iso(published), time_quality="minute" if published else "unknown", text=text,
            author=author, recipients=[Recipient(raw="public", kind="public", reach="public")],
            lang=a.lang or guess_lang(text), title=headline,
            locator={"file": rel, "part": "original"},
            fields={"outlet": outlet, "header_notes": a.notes},
        )
        for n, (clock, words) in enumerate(updates, start=1):
            day = published.date() if published else ctx.date
            yield MessageEvent(
                id=f"press/{base}#update-{n}", source="press", kind="publication", channel=f"News: {outlet}",
                sent_at=iso(ctx.at(clock, day)), time_quality="minute", text=clean_text(words),
                author=author, recipients=[Recipient(raw="public", kind="public", reach="public")],
                lang=a.lang or guess_lang(words), title=headline, reply_to=f"press/{base}",
                locator={"file": rel, "part": f"update-{n}"}, fields={"outlet": outlet, "update_of": f"press/{base}"},
            )


def read(ctx: Context) -> Iterator[MessageEvent]:
    yield from _releases(ctx)
    yield from _articles(ctx)
