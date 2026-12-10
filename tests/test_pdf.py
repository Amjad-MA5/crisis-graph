"""Reports as PDF: the text that was on screen, readable, in every language."""
import io

import pytest

pytest.importorskip("reportlab")
from crisisgraph.pdf import filename, parse, render, when  # noqa: E402

REPORT = """# Management report — Transformer fire, large outage

*EXERCISE — synthetic data. For information only.*

**Bottom line (10:40):** 525,000 customers affected. One thing to check.

## Summary
An estimated 525,000 customers are affected [1, 2].

*Summary drafted by AI from the facts below.*

## Key figures
- **Customers affected:** 525,000 customers, 80,000 still without power (was 650,000 customers) — Confirmed by 3 sources [1]
- **Load shedding:** Prepared, not activated — Sources disagree [2]

## Since the last report 09:40
- 10:35 Fire · Pepingen: Extinguished [2]

## What needs attention
- **National Crisis Centre is using an old number.** It says 650,000 & the latest is <525,000>. [1]
  - Why it matters: The wrong number can reach the public.
  - Suggested check: Ask them to use 525,000 customers.

## Authorities and partners
- **Centre de crise** : notifié à 08:10 [2]

## Expected next
- Damage assessment -> Pepingen 👤 — Elia infrastructure

## Grid and market context
- No change.

## Sources
[1] 10:00 logging `logging/x#R1`
[2] 10:35 whatsapp `whatsapp/y#L2`"""

DOC = {"markdown": REPORT, "as_of": "2027-02-11T10:40:00+01:00", "lang": "en",
       "sections": ["summary", "figures", "changes", "issues", "comms", "next", "context", "sources"],
       "statuses": ["confirmed", "disputed"], "urgency": ["high"],
       "citations": [{"event": "logging/x#R1", "source": "logging", "party": "CCP", "at": "2027-02-11T10:00:00+01:00", "span": "total 525,000"},
                     {"event": "whatsapp/y#L2", "at": "2027-02-11T10:35:00+01:00"}]}


def text_of(pdf: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        from PyPDF2 import PdfReader
    return " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages).split())


def test_everything_on_screen_is_in_the_pdf():
    pdf = render(DOC)
    assert pdf.startswith(b"%PDF")
    t = text_of(pdf)
    for want in ("Management report", "Transformer fire, large outage", "10:40", "Thursday 11 February 2027", "EXERCISE", "525,000 customers",
                 "Prepared, not activated", "80,000 still without power", "was 650,000 customers", "Confirmed by 3 sources", "URGENT",
                 "National Crisis Centre is using an old number", "650,000 & the latest is <525,000>", "Suggested check:", "Fire · Pepingen: Extinguished",
                 "Centre de crise notifié à 08:10", "Damage assessment → Pepingen", "Elia infrastructure", "Logbook, Elia control room", "total 525,000",
                 "Page 1 of"):
        assert want in t, want
    assert "**" not in t and "##" not in t and "`" not in t


@pytest.mark.parametrize("lang, page", [("nl", "Pagina 1 van"), ("fr", "Page 1 sur")])
def test_dutch_and_french(lang, page):
    t = text_of(render({**DOC, "lang": lang, "translated_by_ai": True}))
    assert page in t and "EXERCISE — synthetic data" in t


def test_unknown_layout_still_gives_a_pdf():
    assert "525,000 customers" in text_of(render({**DOC, "sections": [], "citations": []}))


def test_parse_dates_and_names():
    d = parse(REPORT)
    assert d["title"] == "Management report" and d["line"][0] == "Bottom line (10:40)" and len(d["sections"]) == 8
    assert d["sections"][3][1][0][1][1].startswith("Suggested check")
    assert when(DOC["as_of"], "nl") == ("10:40", "Donderdag 11 februari 2027")
    assert filename("Shift handover", "SYN-2027-S2_Substation_fire_380kV", DOC["as_of"]) == "Shift handover - Substation fire 380kV - 2027-02-11 10.40.pdf"
