"""Read .xlsx and .docx with the standard library only (they are zipped XML).

Keeps what matters for crisis data and that higher-level libraries tend to drop:
hidden rows and sheets, tab colours, cell fills, number formats, tracked changes,
and Microsoft sensitivity labels ("Restricted").
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

_M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_LABEL = re.compile(r'name="MSIP_Label_[^"]*_Name"\s*>\s*<vt:lpwstr>(.*?)</vt:lpwstr>', re.S)


def sensitivity_label(z: zipfile.ZipFile) -> str | None:
    if "docProps/custom.xml" not in z.namelist():
        return None
    m = _LABEL.search(z.read("docProps/custom.xml").decode("utf-8", "replace"))
    return m.group(1) if m else None


# ---------------------------------------------------------------- xlsx

@dataclass
class Cell:
    value: object            # str, float, bool or None
    number_format: str | None = None
    fill: str | None = None  # ARGB, e.g. '0000B050'


@dataclass
class Row:
    number: int
    hidden: bool
    cells: dict[str, Cell]   # column letter -> Cell


@dataclass
class Sheet:
    name: str
    state: str               # visible | hidden | veryHidden
    tab_color: str | None
    rows: list[Row] = field(default_factory=list)


@dataclass
class Workbook:
    sheets: list[Sheet]
    sensitivity: str | None


_BUILTIN_DATE_FORMATS = {14, 15, 16, 17, 18, 19, 20, 21, 22, 45, 46, 47}


def read_xlsx(path: Path) -> Workbook:
    z = zipfile.ZipFile(path)
    names = set(z.namelist())
    shared: list[str] = []
    if "xl/sharedStrings.xml" in names:
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(_M + "si"):
            shared.append("".join(t.text or "" for t in si.iter(_M + "t")))
    numfmts: dict[int, str] = {}
    xfs: list[tuple[int, int]] = []
    fills: list[str | None] = []
    if "xl/styles.xml" in names:
        st = ET.fromstring(z.read("xl/styles.xml"))
        for n in st.iter(_M + "numFmt"):
            numfmts[int(n.get("numFmtId"))] = n.get("formatCode")
        cellxfs = st.find(_M + "cellXfs")
        if cellxfs is not None:
            xfs = [(int(x.get("numFmtId", 0)), int(x.get("fillId", 0))) for x in cellxfs.findall(_M + "xf")]
        fills_el = st.find(_M + "fills")
        if fills_el is not None:
            for f in fills_el.findall(_M + "fill"):
                pf = f.find(_M + "patternFill")
                fg = pf.find(_M + "fgColor") if pf is not None else None
                solid = pf is not None and pf.get("patternType") not in (None, "none", "gray125")
                fills.append(fg.get("rgb") if solid and fg is not None else None)

    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    targets = {r.get("Id"): r.get("Target") for r in rels}
    sheets: list[Sheet] = []
    for s in wb.iter(_M + "sheet"):
        target = targets[s.get(_R + "id")].lstrip("/")
        target = target if target.startswith("xl/") else "xl/" + target
        x = ET.fromstring(z.read(target))
        tc = x.find(f"{_M}sheetPr/{_M}tabColor")
        sheet = Sheet(name=s.get("name"), state=s.get("state", "visible"),
                      tab_color=tc.get("rgb") if tc is not None else None)
        for row in x.iter(_M + "row"):
            cells: dict[str, Cell] = {}
            for c in row.findall(_M + "c"):
                col = re.match(r"[A-Z]+", c.get("r")).group(0)
                t = c.get("t")
                v = c.find(_M + "v")
                if t == "s" and v is not None:
                    val: object = shared[int(v.text)]
                elif t == "inlineStr":
                    is_ = c.find(_M + "is")
                    val = "".join(tt.text or "" for tt in is_.iter(_M + "t")) if is_ is not None else None
                elif t == "b" and v is not None:
                    val = v.text == "1"
                elif t in ("str", "d", "e") and v is not None:
                    val = v.text
                elif v is not None and v.text is not None:
                    try:
                        val = float(v.text)
                    except ValueError:
                        val = v.text
                else:
                    val = None
                if val in (None, ""):
                    continue
                numfmt_id, fill_id = xfs[int(c.get("s", 0))] if xfs else (0, 0)
                fmt = numfmts.get(numfmt_id) or (f"builtin:{numfmt_id}" if numfmt_id in _BUILTIN_DATE_FORMATS else None)
                cells[col] = Cell(value=val, number_format=fmt,
                                  fill=fills[fill_id] if fill_id < len(fills) else None)
            if cells:
                hidden = row.get("hidden") in ("1", "true")
                sheet.rows.append(Row(number=int(row.get("r")), hidden=hidden, cells=cells))
        sheets.append(sheet)
    return Workbook(sheets=sheets, sensitivity=sensitivity_label(z))


# ---------------------------------------------------------------- docx

@dataclass
class DocxContent:
    paragraphs: list[str]            # non-empty paragraphs outside tables, in order
    tables: list[list[list[str]]]    # table -> row -> cell text
    tracked: list[dict]              # tracked insertions/deletions
    sensitivity: str | None


def _para_text(p: ET.Element) -> str:
    out = []
    for el in p.iter():
        if el.tag == _W + "t":
            out.append(el.text or "")
        elif el.tag == _W + "tab":
            out.append("\t")
        elif el.tag in (_W + "br", _W + "cr"):
            out.append("\n")
    return "".join(out)


def read_docx(path: Path) -> DocxContent:
    z = zipfile.ZipFile(path)
    body = ET.fromstring(z.read("word/document.xml")).find(_W + "body")
    paragraphs: list[str] = []
    tables: list[list[list[str]]] = []
    tracked: list[dict] = []
    for child in body:
        if child.tag == _W + "p":
            t = _para_text(child).strip()
            if t:
                paragraphs.append(t)
        elif child.tag == _W + "tbl":
            rows = []
            for tr in child.iter(_W + "tr"):
                rows.append(["\n".join(_para_text(p).strip() for p in tc.iter(_W + "p") if _para_text(p).strip())
                             for tc in tr.findall(_W + "tc")])
            tables.append(rows)
    for kind, tag, text_tag in (("insert", "ins", "t"), ("delete", "del", "delText")):
        for el in body.iter(_W + tag):
            txt = "".join(t.text or "" for t in el.iter(_W + text_tag))
            if txt:
                tracked.append({"kind": kind, "author": el.get(_W + "author"), "date": el.get(_W + "date"), "text": txt})
    return DocxContent(paragraphs=paragraphs, tables=tables, tracked=tracked, sensitivity=sensitivity_label(z))
