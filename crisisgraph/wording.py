"""How facts are worded for people: plain labels and values, what a wrong value means, readable lists."""
from __future__ import annotations

from .claims import PREDICATES
from .service import fmt

SIMPLE_VALUES = {
    ("asset_status", "out"): "Out of service", ("asset_status", "in_service"): "Back in service",
    ("fire_status", "burning"): "Fire ongoing", ("fire_status", "under_control"): "Under control",
    ("fire_status", "extinguished"): "Extinguished",
    ("load_shedding", "activated"): "ACTIVATED", ("load_shedding", "not_activated"): "Prepared, not activated",
    ("cyber_attribution", "confirmed"): "Confirmed attack", ("cyber_attribution", "unconfirmed"): "Not confirmed",
    ("security_event", "confirmed"): "Confirmed", ("security_event", "suspected"): "Reported, unverified",
    ("security_event", "false_alarm"): "False alarm",
}

LABELS = {
    "customers_affected": "Customers affected", "customers_without_power": "Customers still without power",
    "customers_restored": "Customers back", "offshore_loss": "Offshore wind lost", "pv_loss": "Solar power lost",
    "load_loss": "Load lost", "load_shedding": "Load shedding", "cyber_attribution": "Cyber attack",
    "fire_count": "Number of fires", "imports": "Imports", "shortfall": "Evening shortfall",
    "restoration_eta": "Power expected back", "installed_capacity": "Installed capacity",
}

# what a wrong value means for Elia and for Belgium, in one plain sentence
MEANING = {
    "customers_affected": "The authorities and the press plan with this number.",
    "customers_without_power": "The authorities and the press plan with this number.",
    "customers_restored": "The authorities and the press plan with this number.",
    "fire_count": "Emergency services could be sent to the wrong place.",
    "fire_status": "Crews and emergency services rely on this.",
    "load_shedding": "People could be told that planned power cuts have started when they have not.",
    "offshore_loss": "This number drives how much replacement power is needed.",
    "pv_loss": "This number drives how much replacement power is needed.",
    "load_loss": "This number is used to keep the grid in balance.",
    "imports": "This number is used to keep the grid in balance.",
    "shortfall": "This number is used to keep the grid in balance.",
    "installed_capacity": "Capacity is easily mistaken for a loss.",
    "cyber_attribution": "Calling it an attack too early damages trust and can trigger legal reporting.",
    "security_event": "It affects the safety of people on site.",
    "asset_status": "Crews on site rely on it. Only the control room can confirm that equipment is safe.",
    "restoration_eta": "Hospitals, railways and cities plan around this time.",
}

# how much it hurts if people act on a wrong value (3 = decisions for the whole country)
IMPACT = {"load_shedding": 3, "customers_affected": 3, "fire_count": 3, "cyber_attribution": 3, "asset_status": 3,
          "offshore_loss": 2, "pv_loss": 2, "security_event": 2, "fire_status": 2, "customers_without_power": 2,
          "load_loss": 2, "shortfall": 2}

ICONS = {"customers": "people", "fire": "flame", "power": "bolt", "load_shedding": "gauge", "cyber": "shield",
         "security": "shield", "asset": "grid", "eta": "clock"}


def sv(c: dict | None) -> str:
    if not c:
        return "–"
    if c.get("predicate") == "fire_count":
        return f"{c.get('value')} fire{'' if c.get('value') == '1' else 's'}"
    return SIMPLE_VALUES.get((c.get("predicate"), c.get("value"))) or fmt(c)


def label(f: dict) -> str:
    p = f["predicate"]
    if p in ("fire_status", "security_event", "asset_status", "restoration_eta") and f["subject_type"] != "topic":
        return {"fire_status": "Fire", "security_event": "Security", "asset_status": "Status",
                "restoration_eta": "Expected back"}[p] + f" · {f['subject_label']}"
    base = LABELS.get(p, PREDICATES[p]["label"])
    if f.get("scope") and f["scope"] != "total":
        base += f" ({f['scope']})"
    return base


def status_of(f: dict, claims: dict) -> tuple[str, str]:
    ref = claims[f["current"]["claim"]]
    if any(c["status"] == "open" for c in f["conflicts"]):
        return "disputed", "Sources disagree"
    if ref.get("modality") == "estimate":
        return "estimate", "Estimate"
    n = f["current"]["confidence"]["independent_sources"] if f["current"]["confidence"] else 0
    if n >= 1:
        return "confirmed", f"Confirmed by {n + 1} sources"
    return "single", "One source so far"


def cap(x: str) -> str:
    return x[:1].upper() + x[1:]


def low(x: str) -> str:
    """Lower-case a sentence start, but keep names such as 'Elia' and 'National Crisis Centre'."""
    return x[:1].lower() + x[1:] if x.startswith(("The ", "A ", "Some ", "Wrong ", "Check ", "Changed ")) else x


def people(names: list[str], limit: int = 2) -> tuple[str, bool]:
    """('A and B', True): a readable list of people, and whether it is plural."""
    names = list(dict.fromkeys(names))
    if len(names) > limit:
        return f"{', '.join(names[:limit])} and {len(names) - limit} more", True
    if len(names) > 1:
        return f"{', '.join(names[:-1])} and {names[-1]}", True
    return (names[0] if names else "someone"), False


def ref_chain(claims: dict, key: str) -> list[dict]:
    """The values this fact actually had over time: each claim that became the reference, in order."""
    chain = sorted((c for c in claims.values() if c["key"] == key and c.get("ref_from_t") is not None),
                   key=lambda c: c["ref_from_t"])
    out: list[dict] = []
    for c in chain:
        if not out or sv(out[-1]) != sv(c):
            out.append(c)
    return out


def previous_value(claims: dict, key: str, ref: dict) -> str | None:
    chain = [c for c in ref_chain(claims, key) if c["ref_from_t"] < ref["ref_from_t"] and sv(c) != sv(ref)]
    return sv(chain[-1]) if chain else None
