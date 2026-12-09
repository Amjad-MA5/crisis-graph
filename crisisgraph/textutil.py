"""Small text helpers: cleaning, slugs, HTML stripping, language guess."""
from __future__ import annotations

import re
import unicodedata
from html.parser import HTMLParser

# Every file in the sample carries this label; it is noise for extraction.
SYNTHETIC_LABEL = re.compile(r"\[SYNTHETIC[^\]]*\]\s*(?:[–-]\s*(?:synthetic|fictional)[^\n]*)?", re.I)


def clean_text(text: str | None) -> str:
    """Remove the exercise label and a trailing '--' signature marker; tidy whitespace."""
    if not text:
        return ""
    t = SYNTHETIC_LABEL.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    lines = [ln.rstrip() for ln in t.split("\n")]
    while lines and lines[-1].strip() in ("", "--", "-- "):
        lines.pop()
    while lines and not lines[0].strip():
        lines.pop(0)
    out = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def slug(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-") or "x"


def fold(text: str) -> str:
    """Accent- and case-insensitive key: 'Frédéric  Gobert' -> 'frederic gobert'."""
    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return " ".join(t.casefold().split())


class _Stripper(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def strip_html(html: str) -> str:
    p = _Stripper()
    p.feed(html or "")
    return re.sub(r"[ \t]+", " ", "".join(p.parts)).strip()


_STOPWORDS = {
    "nl": set("de het een en van is niet wij we ons op naar voor met nog terug klanten brand ja nee geen zijn wordt om uur alle bij ook dat die wat zou moet hebben staat sinds post".split()),
    "fr": set("le la les des du et est pas une un pour sur dans nous vers clients sous tension au aux avec ce qui que sont fin depuis poste réalimentés demande".split()),
    "en": set("the and is of to in for on at we not back now with from are be will customers fire still our this that only after please".split()),
}


def guess_lang(text: str) -> str | None:
    """Crude Dutch/French/English guess from stop words; good enough for routing and display."""
    words = re.findall(r"[a-zà-ÿ']+", (text or "").lower())
    if not words:
        return None
    scores = {lang: sum(w in sw for w in words) for lang, sw in _STOPWORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else None
