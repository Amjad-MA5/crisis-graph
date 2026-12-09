"""EECOMM crisis-tool exports (PDF). Each export is a snapshot; each cell overwrites its own section.

One event per section per version. sent_at is the section's own 'Updated ...' time;
the export time is kept in fields. Sections whose text did not change since the previous
version are marked duplicate_of, so downstream can skip them, while a stale section that
stayed in a newer export is still visible as part of that export.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Iterator

from ..context import Context
from ..schema import MessageEvent, Party, Recipient
from ..textutil import clean_text, guess_lang, slug
from ..timeparse import iso

_UPDATED = re.compile(r"^Updated\s+(?P<when>.+?)\s+by\s+(?P<who>.+)$")
_VERSION = re.compile(r"_v(\d+)", re.I)
_CELL = re.compile(r"\bor\s+([A-Z][\w-]+)\s*$")
_DOC_META = re.compile(r"^(Reference|Status)\b")
_TERMINATORS = {"Attachments"}
_PRIORITY = re.compile(r"^(HIGH|MEDIUM|LOW|CRITICAL|URGENT)$", re.I)
_LOSS = re.compile(r"^(?:approx\.?|ca\.?|~|-|[-+]?\d[\d.,]*)$", re.I)
_YESNO = re.compile(r"^(yes|no|ja|nee|oui|non)$", re.I)


def _pdf_text(path: Path) -> tuple[str, dict]:
    for mod in ("pypdf", "PyPDF2"):
        try:
            lib = __import__(mod)
        except ImportError:
            continue
        reader = lib.PdfReader(str(path))
        meta = {str(k): str(v) for k, v in (reader.metadata or {}).items()}
        return "\n".join(p.extract_text() or "" for p in reader.pages), meta
    if shutil.which("pdftotext"):
        out = subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True, encoding="utf-8")
        return out.stdout, {}
    raise RuntimeError("Install pypdf (pip install pypdf) to read EECOMM PDF exports")


def _sensitivity(meta: dict) -> str | None:
    for k, v in meta.items():
        if k.startswith("/MSIP_Label_") and k.endswith("_Name"):
            return v
    return None


def parse_table(tokens: list[str]) -> list[dict]:
    """Rows of the 'Asset/incident | Loss MW | Priority | Info validated | Other comments' table.

    The PDF text comes one cell per line. The priority word anchors each row: the line(s)
    just before it are the loss figure, the line before those is the asset name.
    """
    anchors = []
    for p, tok in enumerate(tokens):
        if _PRIORITY.match(tok):
            k, loss = p - 1, []
            while k >= 0 and _LOSS.match(tokens[k]) and len(loss) < 2:
                loss.insert(0, tokens[k])
                k -= 1
            anchors.append((k, p, loss))
    rows = []
    for n, (name_i, p, loss) in enumerate(anchors):
        end = anchors[n + 1][0] if n + 1 < len(anchors) else len(tokens)
        validated = tokens[p + 1] if p + 1 < end and _YESNO.match(tokens[p + 1]) else None
        start = p + 2 if validated else p + 1
        rows.append({
            "asset": tokens[name_i] if name_i >= 0 else None,
            "loss_mw": " ".join(loss) or None,
            "priority": tokens[p].upper(),
            "info_validated": validated,
            "comments": " ".join(tokens[start:end]) or None,
        })
    return rows


def read(ctx: Context) -> Iterator[MessageEvent]:
    previous: dict[str, tuple[str, str]] = {}  # section title -> (text, event id)
    for path in sorted((ctx.root / "eecomm").glob("*.pdf"), key=lambda p: (int((_VERSION.search(p.name) or [0, 0])[1]), p.name)):
        raw, meta = _pdf_text(path)
        lines = [ln.strip() for ln in clean_text(raw).splitlines() if ln.strip()]
        vm = _VERSION.search(path.name)
        version = f"v{int(vm.group(1)):02d}" if vm else slug(path.stem)
        title = lines[0] if lines else path.stem

        # Section headers are the lines directly above an 'Updated ... by ...' line.
        updated_idx = [i for i, ln in enumerate(lines) if _UPDATED.match(ln)]
        snapshot_at, snapshot_by, sections = None, None, []
        for j in updated_idx:
            header = lines[j - 1] if j > 0 else ""
            um = _UPDATED.match(lines[j])
            if _DOC_META.match(header) or j == 0:
                snapshot_at, snapshot_by = ctx.dt(um.group("when")), um.group("who")
                continue
            sections.append((j - 1, header, um.group("when"), um.group("who")))
        for n, (hi, header, when, who) in enumerate(sections):
            end = sections[n + 1][0] if n + 1 < len(sections) else len(lines)
            body = lines[hi + 2:end]
            for k, ln in enumerate(body):
                if ln in _TERMINATORS:
                    body = body[:k]
                    break
            table = []
            if "Asset/incident" in body:
                ti = body.index("Asset/incident")
                hdr_end = body.index("Other comments") + 1 if "Other comments" in body[ti:] else ti + 1
                table = parse_table(body[hdr_end:])
                narrative = " ".join(body[:ti])
                rows_txt = [" | ".join(str(r[c] or "") for c in ("asset", "loss_mw", "priority", "info_validated", "comments")) for r in table]
                text = "\n".join(([narrative] if narrative else []) + ["Asset | Loss MW | Priority | Info validated | Comments"] + rows_txt)
            else:
                text = " ".join(body)
            cm = _CELL.search(header)
            section_at = ctx.dt(when)
            logged_by = ctx.roster.resolve(who)
            author = Party(raw=header, kind="cell", cell=cm.group(1), org="Elia") if cm else logged_by
            key = slug(header)
            ev_id = f"eecomm/{version}#{key}"
            dup = previous.get(header)
            duplicate_of = dup[1] if dup and dup[0] == text else None
            previous[header] = (text, duplicate_of or ev_id)
            yield MessageEvent(
                id=ev_id, source="eecomm", kind="snapshot_section", channel="EECOMM",
                sent_at=iso(section_at or snapshot_at), time_quality="minute" if section_at else "export",
                text=text, author=author, logged_by=logged_by,
                recipients=[Recipient(raw="EECOMM users", kind="group", reach="channel")],
                lang=guess_lang(text), title=header, sensitivity=_sensitivity(meta),
                locator={"file": path.relative_to(ctx.root).as_posix(), "version": version, "section": header},
                fields={"document": title, "version": version, "snapshot_at": iso(snapshot_at),
                        "snapshot_by": snapshot_by, "table": table, "duplicate_of": duplicate_of},
            )
