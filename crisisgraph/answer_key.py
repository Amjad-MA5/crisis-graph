"""Load and validate an answer key against its schema and the ingested events.

    python -m crisisgraph.answer_key answer_key/SYN-2027-S2.dev.json --events out/events.jsonl

Checks: required fields, allowed values (read from answer_key/schema.json), unique ids,
ISO times with an offset, detectable_from <= resolved_at, and that every evidence event id
exists in the ingested stream. Prints one line per item with how long the gap lasted.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

SCHEMA = Path(__file__).resolve().parent.parent / "answer_key" / "schema.json"


def _enums(schema: dict) -> dict[str, set]:
    item = schema["$defs"]["item"]["properties"]
    ev = item["evidence"]["items"]["properties"]
    return {
        "type": set(item["type"]["enum"]),
        "severity": set(item["severity"]["enum"]),
        "key_confidence": set(item["key_confidence"]["enum"]),
        "role": set(ev["role"]["enum"]),
        "required": set(schema["$defs"]["item"]["required"]),
        "allowed": set(item),
        "id_pattern": item["id"]["pattern"],
    }


def _time(value, where: str, errors: list[str]) -> datetime | None:
    if value is None:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        errors.append(f"{where}: not an ISO time: {value!r}")
        return None
    if dt.tzinfo is None:
        errors.append(f"{where}: time has no UTC offset: {value!r}")
    return dt


def validate(key: dict, event_ids: set[str] | None, schema: dict) -> tuple[list[str], list[str]]:
    E = _enums(schema)
    errors: list[str] = []
    warnings: list[str] = []
    for top in ("scenario", "key_version", "items"):
        if top not in key:
            errors.append(f"missing top-level field {top!r}")
    seen: set[str] = set()
    for item in key.get("items", []):
        iid = item.get("id", "?")
        where = f"[{iid}]"
        if iid in seen:
            errors.append(f"{where} duplicate id")
        seen.add(iid)
        if not re.match(E["id_pattern"], iid):
            errors.append(f"{where} id does not match {E['id_pattern']}")
        for f in E["required"] - set(item):
            errors.append(f"{where} missing {f!r}")
        for f in set(item) - E["allowed"]:
            errors.append(f"{where} unknown field {f!r}")
        for f in ("type", "severity", "key_confidence"):
            if f in item and item[f] not in E[f]:
                errors.append(f"{where} {f}={item[f]!r} not in {sorted(E[f])}")
        if item.get("type", "").startswith("benign_") and item.get("expect_flag"):
            errors.append(f"{where} benign_* items must have expect_flag false")
        det = _time(item.get("detectable_from"), f"{where} detectable_from", errors)
        res = _time(item.get("resolved_at"), f"{where} resolved_at", errors)
        _time(item.get("early_warning_from"), f"{where} early_warning_from", errors)
        if det and res and res < det:
            errors.append(f"{where} resolved_at is before detectable_from")
        for ev in item.get("evidence", []):
            if ev.get("role") not in E["role"]:
                errors.append(f"{where} evidence role {ev.get('role')!r} not in {sorted(E['role'])}")
            if event_ids is not None and ev.get("event") not in event_ids:
                errors.append(f"{where} evidence event not found in ingested events: {ev.get('event')}")
        for si in item.get("should_inform", []):
            by = _time(si.get("by"), f"{where} should_inform.by", errors)
            at = _time(si.get("informed_at"), f"{where} should_inform.informed_at", errors)
            if si.get("via") and event_ids is not None and si["via"] not in event_ids:
                errors.append(f"{where} should_inform.via not found: {si['via']}")
            if by and at is None:
                warnings.append(f"{where} {si.get('party')} was never informed in the data")
    return errors, warnings


def report(key: dict) -> str:
    lines = [f"{'id':<5} {'type':<22} {'severity':<8} {'flag':<5} {'ev':>3}  gap   title"]
    for it in key.get("items", []):
        det, res = it.get("detectable_from"), it.get("resolved_at")
        gap = ""
        if det and res:
            gap = f"{int((datetime.fromisoformat(res) - datetime.fromisoformat(det)).total_seconds() // 60):>3}m"
        lines.append(f"{it['id']:<5} {it['type']:<22} {it['severity']:<8} {str(it['expect_flag']).lower():<5} "
                     f"{len(it.get('evidence', [])):>3}  {gap:<5} {it['title'][:70]}")
    flagged = sum(1 for it in key.get("items", []) if it["expect_flag"])
    lines.append(f"{flagged} variations to catch, {len(key.get('items', [])) - flagged} traps to leave alone")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("key", type=Path)
    ap.add_argument("--events", type=Path, help="events.jsonl from crisisgraph.ingest, to check evidence ids")
    ap.add_argument("--schema", type=Path, default=SCHEMA)
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    key = json.loads(args.key.read_text(encoding="utf-8"))
    schema = json.loads(args.schema.read_text(encoding="utf-8"))
    ids = None
    if args.events:
        ids = {json.loads(line)["id"] for line in args.events.read_text(encoding="utf-8").splitlines() if line.strip()}
    errors, warnings = validate(key, ids, schema)
    print(report(key))
    for w in warnings:
        print("note:", w)
    for e in errors:
        print("ERROR:", e)
    print("OK" if not errors else f"{len(errors)} errors")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
