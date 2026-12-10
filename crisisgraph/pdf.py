"""The management report and the shift handover as a PDF, with exactly the text that was on screen.

render(doc) takes what report.py or handover.py returned. "sections" names each part of the text, so the layout does
not depend on the language: key figures become cards, warnings become boxes, actions become a table.
"""
from __future__ import annotations

import io
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import BaseDocTemplate, CondPageBreak, Flowable, Frame, NextPageTemplate, PageTemplate, Paragraph, Spacer, Table, TableStyle

from .names import short

FONTS = Path(__file__).resolve().parent / "fonts"
W, H = A4
MARGIN, BAND = 17 * mm, 41 * mm
WIDTH = W - 2 * MARGIN
NAVY, INK, GREY, LINE, TEAL = HexColor("#0b1730"), HexColor("#1b2536"), HexColor("#5d6b80"), HexColor("#dde4ed"), HexColor("#0b7285")
PANEL = HexColor("#f1f5fa")
LABELLED = re.compile(r"\*\*(.+?)\s*:?\s*\*\*\s*:?\s*(.+)")      # "**Customers:** 525,000", also the French "**Clients** : ..."
# how sure a figure is, and how urgent a warning is (the words are always there too)
SURE = {"confirmed": "#1a7f4b", "estimate": "#b26a00", "disputed": "#c2334a"}
URGENT = {"high": ("#fdeff1", "#b3243b"), "medium": ("#fef6e7", "#8f5600"), "low": ("#f1f5fa", "#5d6b80")}

SAY = {
    "en": {"page": "Page {n} of {m}", "foot": "Exercise, synthetic data. For information only.", "ex": "EXERCISE", "urgent": "Urgent",
           "more": "{n} more in the app", "ai": "Translated by AI. Numbers checked.",
           "days": "Monday Tuesday Wednesday Thursday Friday Saturday Sunday",
           "months": "January February March April May June July August September October November December"},
    "nl": {"page": "Pagina {n} van {m}", "foot": "Oefening, synthetische data. Louter informatief.", "ex": "OEFENING", "urgent": "Dringend",
           "more": "nog {n} in de app", "ai": "Vertaald door AI. Cijfers gecontroleerd.",
           "days": "maandag dinsdag woensdag donderdag vrijdag zaterdag zondag",
           "months": "januari februari maart april mei juni juli augustus september oktober november december"},
    "fr": {"page": "Page {n} sur {m}", "foot": "Exercice, données synthétiques. Purement informatif.", "ex": "EXERCICE", "urgent": "Urgent",
           "more": "encore {n} dans l'app", "ai": "Traduit par IA. Chiffres vérifiés.",
           "days": "lundi mardi mercredi jeudi vendredi samedi dimanche",
           "months": "janvier février mars avril mai juin juillet août septembre octobre novembre décembre"},
}
CHANNEL = {  # where a source came from: English, Dutch, French
    "logging": ("Logbook", "Logboek", "Journal"), "eecomm": ("EECOMM",) * 3, "teams": ("Teams",) * 3, "whatsapp": ("WhatsApp",) * 3,
    "jabber": ("Jabber",) * 3, "email": ("E-mail", "E-mail", "E-mail"), "call": ("Phone call", "Telefoon", "Téléphone"),
    "transcript": ("Briefing", "Briefing", "Briefing"), "social": ("Social media", "Sociale media", "Réseaux sociaux"),
    "press": ("Press", "Pers", "Presse"), "form": ("Form", "Formulier", "Formulaire"), "note": ("Note", "Notitie", "Note"),
}


# ------------------------------------------------------------------ text

@lru_cache(maxsize=1)
def _glyphs() -> frozenset[int]:
    """Register the fonts once; returns the characters they can show."""
    for name in ("Regular", "SemiBold", "Bold"):
        pdfmetrics.registerFont(TTFont(f"Inter-{name}", str(FONTS / f"Inter-{name}.ttf")))
    pdfmetrics.registerFontFamily("Inter-Regular", normal="Inter-Regular", bold="Inter-SemiBold", italic="Inter-Regular", boldItalic="Inter-SemiBold")
    return frozenset(pdfmetrics.getFont("Inter-Regular").face.charToGlyph)


def _style(size: float, color=INK, font: str = "Regular", lead: float = 1.42, **kw) -> ParagraphStyle:
    return ParagraphStyle(f"{font}{size}", fontName=f"Inter-{font}", fontSize=size, leading=size * lead, textColor=color, **kw)


def _show(s: str) -> str:
    """Only characters the font has (no emoji or empty boxes)."""
    ok = _glyphs()
    return re.sub(r"  +", " ", "".join(ch for ch in s if ord(ch) in ok)).strip()


def _rich(s: str, n_sources: int) -> str:
    """**bold** and [1] or [2, 3] from the report text, as ReportLab markup. Source numbers link to the list of sources."""
    s = escape(_show(s.replace("`", "").replace("->", "→")))
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)

    def ref(m: re.Match) -> str:
        nums = [int(x) for x in re.findall(r"\d+", m.group(1))]
        return "<font size=6.5 color='#0b7285'>[" + ", ".join(
            f"<a href='#s{n}'>{n}</a>" if 0 < n <= n_sources else str(n) for n in nums) + "]</font>"
    return re.sub(r"\[(\d+(?:, ?\d+)*)\]", ref, re.sub(r" (?=\[\d)", "\u00a0", s))      # a source number never starts a new line


def _plain(s: str) -> str:
    return re.sub(r"\s*\[\d+(?:, ?\d+)*\]", "", s).strip()


def parse(md: str) -> dict[str, Any]:
    """Title, opening lines and sections. A section is [heading, [[text, [sub-lines], is_bullet], ...]]."""
    out: dict[str, Any] = {"title": "", "name": "", "notice": "", "line": None, "sections": []}
    for raw in md.split("\n"):
        s = raw.rstrip()
        if not s:
            continue
        if s.startswith("# "):
            out["title"], _, out["name"] = (x.strip() for x in s[2:].partition(" — "))
        elif s.startswith("## "):
            out["sections"].append([s[3:].strip(), []])
        elif not out["sections"]:
            m = re.match(r"\*\*(.+?)\*\*:?\s*(.*)", s)
            if m:
                out["line"] = (m.group(1).rstrip(": "), m.group(2))
            else:
                out["notice"] = s.strip("* ")
        elif re.match(r"\s{2,}[-–] ", s) and out["sections"][-1][1]:
            out["sections"][-1][1][-1][1].append(re.sub(r"^\s*[-–] ", "", s))
        else:
            out["sections"][-1][1].append([re.sub(r"^- ", "", s), [], s.startswith("- ")])
    return out


def when(iso: str, lang: str) -> tuple[str, str]:
    """('08:40', 'Thursday 11 February 2027')"""
    d, t = datetime.fromisoformat(iso), SAY.get(lang, SAY["en"])
    day = t["days"].split()[d.weekday()]
    return f"{d:%H:%M}", f"{day[:1].upper() + day[1:]} {d.day} {t['months'].split()[d.month - 1]} {d.year}"


def filename(title: str, folder: str, iso: str) -> str:
    """Management report - Substation fire 380kV - 2027-02-11 08.40.pdf"""
    place = re.sub(r"^SYN-\d+-S\d+_", "", folder).replace("_", " ")
    return re.sub(r'[\\/:*?"<>|]', "", f"{title} - {place} - {iso[:10]} {iso[11:13]}.{iso[14:16]}.pdf")


# ------------------------------------------------------------------ building blocks

class Boxes(Flowable):
    """Rounded boxes side by side, all equally high. Each box is (background, [paragraphs])."""

    def __init__(self, boxes: list[tuple[Any, list]], gap: float = 3 * mm, pad: float = 3.6 * mm):
        super().__init__()
        self.boxes, self.gap, self.pad = boxes, gap, pad

    def wrap(self, aw, ah):
        self.bw = (aw - self.gap * (len(self.boxes) - 1)) / len(self.boxes)
        inner = self.bw - 2 * self.pad
        self.sizes = [[p.wrap(inner, 10_000)[1] for p in ps] for _, ps in self.boxes]
        self.width, self.height = aw, max(sum(hs) for hs in self.sizes) + 2 * self.pad
        return self.width, self.height

    def draw(self):
        for i, ((bg, ps), hs) in enumerate(zip(self.boxes, self.sizes)):
            x = i * (self.bw + self.gap)
            self.canv.setFillColor(bg)
            self.canv.roundRect(x, 0, self.bw, self.height, 2 * mm, stroke=0, fill=1)
            y = self.height - self.pad
            for p, h in zip(ps, hs):
                y -= h
                p.drawOn(self.canv, x + self.pad, y)


class Pages(Canvas):
    """Knows the total number of pages, for 'Page 1 of 2'."""
    say: dict = SAY["en"]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._seen: list[dict] = []

    def showPage(self):
        self._seen.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        for n, state in enumerate(self._seen, 1):
            self.__dict__.update(state)
            self.setFont("Inter-Regular", 7.5)
            self.setFillColor(GREY)
            self.drawString(MARGIN, 10 * mm, f"Crisis Graph. {self.say['foot']}")
            self.drawRightString(W - MARGIN, 10 * mm, self.say["page"].format(n=n, m=len(self._seen)))
            super().showPage()
        super().save()


def _table(rows: list[list], widths: list[float]) -> Table:
    t = Table(rows, colWidths=widths)
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (0, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 2 * mm),
        ("LEFTPADDING", (1, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0.9 * mm), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2 * mm),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, LINE)]))
    return t


# ------------------------------------------------------------------ the document

def render(doc: dict[str, Any]) -> bytes:
    """Normal size, or a little smaller when that saves a page (no last page with three lines on it)."""
    _glyphs()
    best, pages = _build(doc, 1.0)
    for k in (0.95, 0.9):
        smaller, n = _build(doc, k)
        if n < pages:
            return smaller
    return best


def _build(doc: dict[str, Any], k: float) -> tuple[bytes, int]:
    st = lambda size, *a, **kw: _style(size if size < 8 else size * k, *a, **kw)
    lang = doc.get("lang", "en")
    say = SAY.get(lang, SAY["en"])
    d, cites = parse(doc["markdown"]), doc.get("citations") or []
    kinds = doc.get("sections") or []
    if len(kinds) != len(d["sections"]):
        kinds = ["other"] * len(d["sections"])
    parts = list(zip(kinds, d["sections"]))
    if "issues" in kinds and "figures" in kinds:              # what to act on comes right after the figures
        parts.insert(kinds.index("figures") + 1, parts.pop(kinds.index("issues")))

    body, strong, small, label = st(9.5), st(9.5, font="SemiBold"), st(8, GREY), st(7.5, GREY, "SemiBold")
    head = st(11.5, NAVY, "Bold", spaceAfter=1.6 * mm)
    bullet = st(9.5, leftIndent=4 * mm, bulletIndent=0.5 * mm, spaceAfter=1.1 * mm, bulletFontName="Inter-Regular")
    rich = lambda s: _rich(s, len(cites))
    P = lambda s, st=body: Paragraph(rich(s), st)

    def bullets(items):
        out = []
        for text, subs, is_bullet in items:
            if not is_bullet:
                how = small if text.startswith("*") and not text.startswith("**") else body
                out += [P(text.strip("*") if how is small else text, how), Spacer(1, 1.2 * mm)]
                continue
            out.append(Paragraph(rich(text), bullet, bulletText="•"))
            out += [Paragraph(rich(x), st(8.8, GREY, leftIndent=4 * mm, spaceAfter=0.8 * mm)) for x in subs]
        return out

    def figures(items):
        cards, marks = [], doc.get("statuses") or []
        for i, (text, _, is_bullet) in enumerate(items):
            m = LABELLED.match(text)
            if not is_bullet or not m:
                return bullets(items)
            value, _, status = m.group(2).rpartition(" — ") if " — " in m.group(2) else (m.group(2), "", "")
            was = re.search(r"\s*\(([^()]*)\)", value)
            main, _, sub = (value.replace(was.group(0), "", 1) if was else value).partition(", ")
            if "disputed" in marks[i:i + 1] or re.match(r"(niet|not|non|pas)\b", sub):      # "Prepared, not activated" is one value
                main, sub = f"{main}, {sub}" if sub else main, ""
            color = SURE.get(marks[i] if i < len(marks) else "", "#5d6b80")
            card = [P(m.group(1), label), Spacer(1, 1 * mm), P(_plain(main), st(13, NAVY, "Bold", 1.2))]
            extra = [x for x in (sub, was.group(1) if was else "") if x]
            if extra:
                card.append(P(_plain(", ".join(extra)), small))
            card += [Spacer(1, 1.4 * mm), Paragraph(f"<font color='{color}'>●</font> {rich(status)}", st(8))]
            cards.append((PANEL, card))
        return [Boxes(cards[i:i + 4]) for i in range(0, len(cards), 4)]

    def issues(items):
        out, marks = [], doc.get("urgency") or []
        for i, (text, subs, is_bullet) in enumerate(items):
            if re.match(r"… ?\+\d+", text):
                out.append(P(say["more"].format(n=re.sub(r"\D", "", text)), small))
                continue
            m = re.match(r"\*\*(.+?)\*\*\s*(.*)", text)
            if not is_bullet or not m:
                out += bullets([[text, subs, is_bullet]])
                continue
            bg, ink = URGENT.get(marks[i] if i < len(marks) else "low", URGENT["low"])
            tag = f"&nbsp;&nbsp;&nbsp;<font size=7.5 color='{ink}'>{say['urgent'].upper()}</font>" if marks[i:i + 1] == ["high"] else ""
            box = [Paragraph(f"<font color='{ink}'>{rich(m.group(1).rstrip('.'))}</font>{tag}", st(10.5, font="Bold")), P(m.group(2))]
            for x in subs:
                name, sep, rest = x.partition(": ")
                box += [Spacer(1, 0.6 * mm), P(f"**{name}:** {rest}" if sep else x)]
            out += [Boxes([(HexColor(bg), box)], pad=3.6 * mm * k), Spacer(1, 2 * mm * k)]
        return out

    def rows(items, owners=False):
        """Lines that start with a time, or end with who is responsible, as a table."""
        split = []
        for text, _, is_bullet in items:
            t = re.match(r"(\d\d:\d\d) (.+)", text)
            text = t.group(2) if t else text
            what, sep, who = text.rpartition(" — ") if owners else (text, "", "")
            what, who = (what, who) if sep else (text, "")
            refs = "".join(re.findall(r"\s*\[\d+\]", who))
            split.append((t.group(1) if t else "", what + refs, _plain(who), is_bullet))
        if not all(x[3] for x in split) or not any(x[0] or x[2] for x in split):
            return bullets(items)
        cols = [15 * mm] * any(x[0] for x in split) + [0] + [44 * mm] * any(x[2] for x in split)
        cols[cols.index(0)] = WIDTH - sum(cols)
        out = []
        for at, what, who, _ in split:
            row = [P(what)]
            if any(x[0] for x in split):
                row.insert(0, P(at, st(9.5, TEAL, "SemiBold")))
            if any(x[2] for x in split):
                row.append(P(who, st(9, GREY)))
            out.append(row)
        return [_table(out, cols)]

    def people(items):
        """'**Who**: what' as a two-column table."""
        out = []
        for text, subs, is_bullet in items:
            m = LABELLED.match(text)
            if not is_bullet or not m or subs:
                return bullets(items)
            out.append([P(m.group(1), strong), P(m.group(2))])
        return [_table(out, [52 * mm, WIDTH - 52 * mm])] if out else []

    def sources():
        """Small print, two across."""
        out, tiny, i = [], st(7.3, GREY), ("en", "nl", "fr").index(lang) if lang in SAY else 0
        for n, c in enumerate(cites, 1):
            kind = c.get("source") or (c.get("event") or "").split("/")[0]
            where = CHANNEL.get(kind, (kind.capitalize(),) * 3)[i]
            who = short(c["party"]) if c.get("party") else ""
            who = "" if who.lower() in (CHANNEL.get(kind, ("",))[0].lower(), where.lower()) else who
            said = _show(c.get("span") or "").lstrip("-!• ")
            said = f": “{said[:130].rstrip()}{'…' if len(said) > 130 else ''}”" if said else ""
            src = _show(where + (f", {who[:1].upper() + who[1:]}" if who else ""))
            out.append(Paragraph(f"<a name='s{n}'/><font color='#0b7285'>[{n}]</font> {(c.get('at') or '')[11:16]} <b>{escape(src)}</b>{escape(said)}", tiny))
        pairs = [out[k:k + 2] + [""] * (2 - len(out[k:k + 2])) for k in range(0, len(out), 2)]
        return [_table(pairs, [WIDTH / 2, WIDTH / 2])] if out else []

    draw = {"figures": figures, "issues": issues, "changes": rows, "comms": people, "stale": people,
            "next": lambda x: rows(x, True), "actions": lambda x: rows(x, True)}
    story: list = [NextPageTemplate("later")]
    if d["line"]:
        story += [Boxes([(PANEL, [P(d["line"][0], st(8, TEAL, "Bold")), Spacer(1, 0.8 * mm), P(d["line"][1], st(12, NAVY, "SemiBold", 1.4))])],
                        pad=4 * mm), Spacer(1, 1 * mm)]
    for kind, (heading, items) in parts:
        story += [CondPageBreak(30 * mm), Spacer(1, 3.2 * mm * k), P(heading, head)]
        story += sources() if kind == "sources" else draw.get(kind, bullets)(items)
    story += [Spacer(1, 3 * mm), P(f"{d['notice']} {say['ai'] if doc.get('translated_by_ai') else ''}", small)]

    clock, day = when(doc["as_of"], lang)

    def first(c, _):
        c.setFillColor(NAVY)
        c.rect(0, H - BAND, W, BAND, stroke=0, fill=1)
        c.setFillColor(HexColor("#7fd6ee"))
        c.setFont("Inter-Bold", 8)
        c.drawString(MARGIN, H - 13 * mm, "CRISIS GRAPH", charSpace=1.4)
        c.setFillColor(HexColor("#ffc46b"))
        c.drawRightString(W - MARGIN, H - 13 * mm, say["ex"], charSpace=0.8)
        c.setFillColor(HexColor("#ffffff"))
        c.setFont("Inter-Bold", 22)
        c.drawString(MARGIN, H - 25 * mm, _show(d["title"]))
        c.drawRightString(W - MARGIN, H - 25 * mm, clock)
        c.setFillColor(HexColor("#b9c8e0"))
        c.setFont("Inter-Regular", 9)
        c.drawRightString(W - MARGIN, H - 32 * mm, day)
        p = Paragraph(escape(_show(d["name"])), st(9.5, HexColor("#b9c8e0")))
        h = p.wrap(WIDTH - 58 * mm, 20 * mm)[1]
        p.drawOn(c, MARGIN, H - 29 * mm - h)

    def later(c, _):
        c.setFillColor(GREY)
        c.setFont("Inter-SemiBold", 8)
        c.drawString(MARGIN, H - 12 * mm, _show(d["title"]))
        c.drawRightString(W - MARGIN, H - 12 * mm, f"{day}, {clock}")

    buf = io.BytesIO()
    pdf = BaseDocTemplate(buf, pagesize=A4, title=f"{d['title']} {clock}", subject=_show(d["name"]), author="Crisis Graph", lang=lang)
    frame = {"leftPadding": 0, "rightPadding": 0, "topPadding": 0, "bottomPadding": 0}
    pdf.addPageTemplates([
        PageTemplate("first", [Frame(MARGIN, 16 * mm, WIDTH, H - BAND - 21 * mm, **frame)], onPage=first),
        PageTemplate("later", [Frame(MARGIN, 16 * mm, WIDTH, H - 33 * mm, **frame)], onPage=later)])
    pdf.build(story, canvasmaker=type("LangPages", (Pages,), {"say": say}))
    return buf.getvalue(), pdf.page
