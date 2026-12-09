"""Resolve sender and recipient strings to people, cells and organisations.

Sources name people inconsistently: 'Frédéric Gobert', '<fr.d.ric.gobert@elia.example>',
'CCP secretary', 'Kapt. Dirk Stevens (Officer on duty (OVD), ...)', '@Elia_synthetic'.
The roster CSV (name, role, crisis_cell, organisation, email) is the reference.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from .schema import Party, Recipient
from .textutil import fold

_EMAIL = re.compile(r"[\w.+'-]+@[\w.-]+\.\w+")
_ACCOUNT = re.compile(r"^@?(.+?)_syn(?:thetic)?$", re.I)

# Spellings of Elia's crisis cells seen in messages, mapped to the roster's crisis_cell value.
CELL_ALIASES = {
    "cc noord": "CCNO", "cc nord": "CCNO", "ccno": "CCNO", "regional cell north": "CCNO",
    "cc sud": "CC-Sud", "cc-sud": "CC-Sud", "cc zuid": "CC-Sud", "regional cell south": "CC-Sud",
}
# Abbreviations of roles used in logs.
ROLE_ALIASES = {"cm": "crisis manager"}


class Roster:
    def __init__(self, rows: list[dict]):
        self.rows = rows
        self.by_name: dict[str, dict] = {}
        self.by_email: dict[str, dict] = {}
        by_role: dict[str, list[dict]] = {}
        self.orgs: dict[str, str] = {}
        self.cells: dict[str, str] = {}
        for r in rows:
            name = (r.get("name") or "").strip()
            if name:
                self.by_name[fold(name)] = r
                self.by_name[fold(re.sub(r"[.]", "", name))] = r
            if r.get("email"):
                self.by_email[r["email"].strip().lower()] = r
            if r.get("role"):
                by_role.setdefault(fold(r["role"]), []).append(r)
            org = (r.get("organisation") or "").strip()
            if org:
                self.orgs[fold(org)] = org
            cell = (r.get("crisis_cell") or "").strip()
            if cell and org == "Elia":
                self.cells[fold(cell)] = cell
        # A role resolves to a person only when exactly one person holds it.
        self.by_role = {k: v[0] for k, v in by_role.items() if len(v) == 1}
        for alias, cell in CELL_ALIASES.items():
            if fold(cell) in self.cells:
                self.cells.setdefault(alias, cell)

    @classmethod
    def load(cls, path: Path) -> "Roster":
        if not path.exists():
            return cls([])
        with path.open(encoding="utf-8-sig", newline="") as fh:
            return cls(list(csv.DictReader(fh)))

    @staticmethod
    def _person(raw: str, r: dict) -> Party:
        return Party(raw=raw, kind="person", person=r.get("name"), role=r.get("role"),
                     cell=r.get("crisis_cell"), org=r.get("organisation"))

    def resolve(self, raw: str | None) -> Party:
        raw = (raw or "").strip()
        if not raw:
            return Party(raw="", kind="unknown")
        m = _EMAIL.search(raw)
        if m and m.group(0).lower() in self.by_email:
            return self._person(raw, self.by_email[m.group(0).lower()])
        name = re.sub(r"<[^>]*>", "", raw).strip().strip('"').strip()
        key = fold(name)
        if key in self.by_name:
            return self._person(raw, self.by_name[key])
        role_key = ROLE_ALIASES.get(key, key)
        if role_key in self.by_role:
            return self._person(raw, self.by_role[role_key])
        if key in self.cells:
            return Party(raw=raw, kind="cell", cell=self.cells[key], org="Elia")
        if key in self.orgs:
            return Party(raw=raw, kind="org", org=self.orgs[key])
        # "Governor Flemish Brabant" -> roster name "Crisis cell Governor Flemish Brabant", if unique.
        if len(key) >= 8:
            hits = {id(r): r for k, r in self.by_name.items() if key in k}
            if len(hits) == 1:
                return self._person(raw, next(iter(hits.values())))
        # "Elia (synthetic)", "Elia (TSO) — synthetic exercise": an organisation name inside the string.
        for okey, org in sorted(self.orgs.items(), key=lambda kv: -len(kv[0])):
            if re.search(rf"\b{re.escape(okey)}\b", key):
                return Party(raw=raw, kind="org", org=org)
        return Party(raw=raw, kind="unknown")

    def resolve_account(self, account: str) -> Party:
        """Social media handle: '@Sibelga_synthetic' -> org Sibelga; anything else is the public."""
        m = _ACCOUNT.match(account.strip())
        if m:
            base = fold(m.group(1).replace("_", " "))
            for okey, org in self.orgs.items():
                if okey == base or okey.replace(" ", "") == base.replace(" ", ""):
                    return Party(raw=account, kind="org", org=org)
        return Party(raw=account, kind="public")

    def recipient(self, raw: str, reach: str) -> Recipient:
        p = self.resolve(raw)
        return Recipient(**vars(p), reach=reach)
