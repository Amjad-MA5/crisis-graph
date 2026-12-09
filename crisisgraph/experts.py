"""Expert input: people stay in control of the picture.

An expert can verify a value, flag it as doubtful, correct it (with a note), mark a warning as
handled, or withdraw an earlier input. Inputs are append-only (an audit trail): nothing is edited
or deleted, a withdrawal is a new record. They never send anything and never change source data;
they are shown next to what the sources say, with the expert's name, role and time.
"""
from __future__ import annotations

import time
import uuid
from typing import Any

KINDS = {"verify": "Verified", "doubt": "Doubted", "correct": "Corrected", "handled": "Handled", "withdraw": "Withdrawn"}


def new_record(key: str, kind: str, author: str, role: str | None, note: str | None, value: str | None,
               t: int, item: str | None = None, target: str | None = None) -> dict[str, Any]:
    return {"id": uuid.uuid4().hex[:12], "key": key, "kind": kind, "author": author.strip()[:80],
            "role": (role or "").strip()[:80] or None, "note": (note or "").strip()[:500] or None,
            "value": (value or "").strip()[:80] or None, "item": (item or "")[:200] or None, "target": target,
            "t": int(t), "created_at": int(time.time() * 1000)}


def effective(anns: list[dict]) -> dict[str, Any]:
    """Current expert state per fact key and per attention item, after withdrawals."""
    withdrawn = {a["target"] for a in anns if a["kind"] == "withdraw" and a.get("target")}
    live = [a for a in anns if a["kind"] != "withdraw" and a["id"] not in withdrawn]
    by_key: dict[str, dict] = {}
    handled: dict[tuple[str, str], dict] = {}
    for a in sorted(live, key=lambda a: (a["t"], a["created_at"])):
        if a["kind"] == "handled":
            handled[(a["key"], a.get("item") or "")] = a
        else:
            by_key[a["key"]] = a           # the latest verify / doubt / correct wins
    return {"by_key": by_key, "handled": handled, "all": anns, "withdrawn": withdrawn}


def label(a: dict) -> str:
    who = a["author"] + (f" ({a['role']})" if a.get("role") else "")
    if a["kind"] == "verify":
        return f"Verified by {who}"
    if a["kind"] == "doubt":
        return f"Doubted by {who}"
    if a["kind"] == "correct":
        return f"Corrected by {who}"
    if a["kind"] == "handled":
        return f"Handled by {who}"
    return f"{KINDS.get(a['kind'], a['kind'])} by {who}"
