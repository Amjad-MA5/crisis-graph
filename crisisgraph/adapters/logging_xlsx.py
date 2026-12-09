"""Crisis logging workbook (.xlsx): one tab per incident, an action list, an overview.

Rows with a time become log entries at that time. Rows with an empty time take the previous
row's time (time_quality 'inherited'). Tabs without a time column (overview, feedback) are
snapshots, released at the latest time found in the workbook (time_quality 'export') so the
replay never shows the end-of-crisis state early.
"""
from __future__ import annotations

import re
from datetime import datetime, time, timedelta
from typing import Iterator

from ..context import Context
from ..office import read_xlsx
from ..schema import MessageEvent, Party, Recipient
from ..textutil import clean_text, fold, guess_lang, slug
from ..timeparse import excel_serial_to_datetime, find_clock, iso, parse_clock

SKIP_SHEETS = {"guideline", "guidelines", "instructions", "template", "readme"}
COLUMN_ROLES = {
    "time": {"time", "tijd", "heure", "uur", "hour"},
    "cell": {"crisis cell", "cell", "cel", "cellule"},
    "status": {"status", "statut"},
    "description": {"description of the actual state", "description", "beschrijving", "action"},
    "action": {"action", "actie", "actions"},
    "who": {"who", "wie", "qui", "owner"},
}
# Colour names for tab colours. The sample README says blue = South and green = solved,
# but it is not applied consistently (the Feedback tab is blue), so this is a hint only.
TAB_MEANING = {"0000B050": "green (README: solved)", "0000B0F0": "blue (README: South)", "00FF0000": "red"}


def _roles(header: dict[str, str]) -> dict[str, str]:
    """Map role -> column letter. 'Action' is the description when no other description column exists."""
    out: dict[str, str] = {}
    for col, name in header.items():
        n = fold(str(name))
        for role, names in COLUMN_ROLES.items():
            if n in names and role not in out and not (role == "description" and n == "action"):
                out[role] = col
    if "description" not in out and "action" in out:
        out["description"] = out.pop("action")
    return out


def _cell_time(value, ctx: Context) -> time | datetime | None:
    if isinstance(value, float) and value >= 1:
        return excel_serial_to_datetime(value).replace(tzinfo=ctx.tz)
    return parse_clock(value)


def read(ctx: Context) -> Iterator[MessageEvent]:
    for path in sorted((ctx.root / "logging").glob("*.xlsx")):
        wb = read_xlsx(path)
        rel = path.relative_to(ctx.root).as_posix()
        pending_snapshots: list[dict] = []
        latest: datetime | None = None
        timed: list[MessageEvent] = []
        for sheet in wb.sheets:
            if fold(sheet.name) in SKIP_SHEETS or not sheet.rows:
                continue
            header_row = next((r for r in sheet.rows if len(r.cells) >= 2), None)
            header = {c: str(cell.value) for c, cell in header_row.cells.items()} if header_row else {}
            roles = _roles(header)
            data_rows = [r for r in sheet.rows if header_row is None or r.number > header_row.number]
            if header_row is None:  # a one-column list (e.g. feedback)
                data_rows = sheet.rows[1:] if len(sheet.rows) > 1 else sheet.rows
            base = {"sheet": sheet.name, "sheet_state": sheet.state, "tab_color": sheet.tab_color,
                    "tab_meaning": TAB_MEANING.get(sheet.tab_color or "")}
            prev_dt: datetime | None = None
            for r in data_rows:
                values = {c: cell.value for c, cell in r.cells.items()}
                cols = {role: values.get(col) for role, col in roles.items()}
                fill = next((cell.fill for cell in r.cells.values() if cell.fill), None)
                fields = dict(base, hidden_row=r.hidden, fill=fill,
                              columns={header.get(c, c): v for c, v in values.items()})
                for role in ("cell", "status", "who", "action"):
                    if cols.get(role) not in (None, ""):
                        fields[role] = cols[role]
                status_clock = find_clock(str(cols.get("status") or ""))
                if status_clock:
                    fields["status_time"] = iso(ctx.at(status_clock))
                if "time" not in roles:
                    if "description" in roles:
                        text = str(cols.get("description") or "")
                    else:
                        text = "; ".join(f"{header.get(c, c)}: {v}" for c, v in values.items()) if header_row else " ".join(str(v) for v in values.values())
                    pending_snapshots.append({"sheet": sheet, "row": r, "text": text, "fields": fields})
                    continue
                t = _cell_time(cols.get("time"), ctx)
                if isinstance(t, datetime):
                    dt, quality = t, "minute"
                elif t is not None:
                    dt, quality = ctx.at(t), "minute"
                    if prev_dt is not None and dt < prev_dt - timedelta(hours=12):
                        dt += timedelta(days=1)  # crisis ran past midnight
                elif prev_dt is not None:
                    dt, quality = prev_dt, "inherited"
                else:
                    dt, quality = None, "unknown"
                if t is not None:
                    prev_dt = dt
                if t is None and cols.get("time") not in (None, ""):
                    ctx.warn(f"{rel} [{sheet.name}] row {r.number}: unparsed time {cols.get('time')!r}")
                desc = str(cols.get("description") or "")
                if cols.get("action") and roles.get("action") != roles.get("description"):
                    desc += f" | Action: {cols['action']}"
                text = clean_text(desc)
                cell_name = cols.get("cell") or cols.get("who")
                ev = MessageEvent(
                    id=f"logging/{slug(sheet.name)}#R{r.number}", source="logging", kind="log_entry",
                    channel=f"Logging: {sheet.name}", sent_at=iso(dt), time_quality=quality,
                    text=text,
                    author=ctx.roster.resolve(str(cell_name)) if cell_name else Party(raw="logging workbook", kind="unknown"),
                    recipients=[Recipient(raw="Logging workbook", kind="group", reach="channel")],
                    lang=guess_lang(text), title=sheet.name, sensitivity=wb.sensitivity,
                    locator={"file": rel, "sheet": sheet.name, "row": r.number},
                    fields=fields,
                )
                timed.append(ev)
                if dt and (latest is None or dt > latest):
                    latest = dt
        yield from timed
        for s in pending_snapshots:
            r, sheet = s["row"], s["sheet"]
            text = clean_text(str(s["text"]))
            yield MessageEvent(
                id=f"logging/{slug(sheet.name)}#R{r.number}", source="logging", kind="snapshot_section",
                channel=f"Logging: {sheet.name}", sent_at=iso(latest), time_quality="export",
                text=text, author=Party(raw="logging workbook", kind="unknown"),
                recipients=[Recipient(raw="Logging workbook", kind="group", reach="channel")],
                lang=guess_lang(text), title=sheet.name, sensitivity=wb.sensitivity,
                locator={"file": rel, "sheet": sheet.name, "row": r.number},
                fields=s["fields"],
            )
