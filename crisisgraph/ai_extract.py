"""AI-assisted extraction: the model proposes facts for messages where the rules found nothing,
and every proposal must pass the same checks as a rule-based fact before it enters the graph.

Checks (anything failing is dropped and counted):
  1. the span is verbatim in the message (case-insensitive match is mapped back to the original text)
  2. the predicate and categorical value are in the schema
  3. every number in the value appears in the span (no invented figures)
  4. an asset fact names exactly one asset that exists in the synthetic grid
  5. the rule qualifiers still apply (question, hearsay, reported speech -> not counted as fact)
Accepted facts carry method 'ai:<provider>:<model>' and the qualifier 'ai-extracted'.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

from .claims import (
    CYBER_NOT_RX,
    CYBER_RX,
    CYBER_YES_RX,
    DSOS,
    FIRE_RX,
    LS_NOT_RX,
    LS_RX,
    LS_YES_RX,
    NOT_IMPORT_RX,
    PREDICATES,
    REGION_DSO,
    REGIONS,
    SEC_CONF_RX,
    SEC_FALSE_RX,
    SEC_RX,
    Claim,
    Extractor,
    _Clause,
    is_eta,
    parse_number,
    to_mw,
)

# Things a statement of fact is not: requests, instructions, permissions, conditions, plans, thresholds.
NOT_FACT_RX = re.compile(r"\b(ok to|okay to|to be|please|gelieve|veuillez|request\w*|vraag\w*|vragen|demande\w*|wants?|"
                         r"wil|veut|can be|kan|peut|may|mag|should|moet|doit|will|zal|sera|if|als|si|once|zodra|"
                         r"as soon as|dès que|after|na |après|before|voor |avant|until|tot |jusqu|plan\w*|propos\w*)\b", re.I)
THRESHOLD_RX = re.compile(r"(>|<|≥|more than|plus de|meer dan|over|above|boven|at least|minstens|au moins)\s*~?\s*\d", re.I)
LOSS_RX = re.compile(r"(lost?|loss|verlies|perte|perdu|uitval|uitgevallen|wegval|valt\s+\w*\s*weg|drop|dropped|"
                     r"disconnect\w*|déconnect\w*|afgeschakeld|shutdown|cut-out|décroch\w*|tripped|trip)", re.I)

CATEGORICAL = {
    "asset_status": {"out": "out", "in_service": "in_service", "in service": "in_service", "back": "in_service",
                     "back in service": "in_service", "restored": "in_service", "energised": "in_service",
                     "out of service": "out", "tripped": "out", "de-energised": "out"},
    "fire_status": {"burning": "burning", "ongoing": "burning", "under_control": "under_control",
                    "under control": "under_control", "extinguished": "extinguished", "out": "extinguished"},
    "load_shedding": {"activated": "activated", "not_activated": "not_activated", "prepared": "not_activated",
                      "not activated": "not_activated"},
    "cyber_attribution": {"confirmed": "confirmed", "unconfirmed": "unconfirmed", "not confirmed": "unconfirmed"},
    "security_event": {"confirmed": "confirmed", "suspected": "suspected", "false_alarm": "false_alarm",
                       "false alarm": "false_alarm"},
}
ASSET_PREDICATES = {"asset_status", "fire_status", "security_event"}
TOPIC_SUBJECT = {
    "offshore_loss": ("topic:offshore-wind", "Offshore wind"), "pv_loss": ("topic:residential-pv", "Residential PV"),
    "load_loss": ("topic:system-load", "System load"), "imports": ("topic:imports", "Imports"),
    "installed_capacity": ("topic:capacity", "Capacity"), "load_shedding": ("topic:load-shedding", "Load-shedding plan"),
    "cyber_attribution": ("topic:cyber", "Cyber attribution (PV event)"), "fire_count": ("topic:fires", "Fires in the incident"),
    "customers_affected": ("topic:customers", "Customers"), "customers_without_power": ("topic:customers", "Customers"),
    "customers_restored": ("topic:customers", "Customers"),
}
SIGNAL_RX = re.compile(r"\d|kV|GW|MW|klant|client|customer|brand|fire|feu|incendie|uit|out|terug|back|hors|tension|"
                       r"spanning|trip|déclench|délest|afschakel|load.?shed|cyber|hack|intrus|inbraak|sabotage|drone|"
                       r"tirs|shot|verwacht|expected|prévu|PV|solar|zonne|offshore|wind", re.I)


def candidates(events: list[dict], rule_claims: list[Claim]) -> list[dict]:
    """Messages worth a second look: real messages with crisis signals where the rules found nothing."""
    have = {c.event_id for c in rule_claims}
    out = []
    for e in events:
        t = (e.get("text") or "").strip()
        if e.get("kind") == "system" or len(t) < 12 or e["id"] in have:
            continue
        if SIGNAL_RX.search(t):
            out.append(e)
    return out


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def _find_span(span: str, text: str) -> tuple[int, int] | None:
    if not span:
        return None
    i = text.find(span)
    if i >= 0:
        return i, i + len(span)
    i = text.lower().find(span.lower())
    if i >= 0:
        return i, i + len(span)
    sq = re.sub(r"\s+", " ", span).strip()
    m = re.search(re.escape(sq).replace(r"\ ", r"\s+"), text, re.I)
    return (m.start(), m.end()) if m else None


def validate(raw: dict, ev: dict, ex: Extractor, tag: str, stats: Counter) -> list[Claim]:
    text = ev.get("text") or ""
    pred = (raw.get("predicate") or "").strip()
    if pred not in PREDICATES:
        stats["unknown predicate"] += 1
        return []
    pos = _find_span(raw.get("span") or "", text)
    if not pos:
        stats["span not in message"] += 1
        return []
    a, b = pos
    span = text[a:b]
    if len(re.findall(r"[A-Za-zÀ-ÿ]{3,}", span)) < 2:
        stats["span too short"] += 1                 # '0 MW', '~484 MW': no statement, just a number
        return []
    if NOT_FACT_RX.search(span):
        stats["request, plan or condition"] += 1
        return []
    # the wording must carry the value the model claims
    consistent = {
        "cyber_attribution": lambda v: CYBER_RX.search(span) and (CYBER_YES_RX if v == "confirmed" else CYBER_NOT_RX).search(span),
        "security_event": lambda v: SEC_RX.search(span) and (v != "false_alarm" or SEC_FALSE_RX.search(span))
                                    and (v != "confirmed" or SEC_CONF_RX.search(span)),
        "load_shedding": lambda v: LS_RX.search(span) and (LS_NOT_RX if v == "not_activated" else LS_YES_RX).search(span),
        "fire_status": lambda v: FIRE_RX.search(span),
    }
    value = str(raw.get("value") or "").strip()
    unit = (raw.get("unit") or "none").strip()
    modality = raw.get("modality") if raw.get("modality") in ("observed", "estimate", "forecast", "worst-case", "planned",
                                                              "requested", "denied", "unknown") else "observed"
    vnum = vlo = vhi = None
    out_unit = PREDICATES[pred].get("unit")
    if pred in CATEGORICAL:
        norm = lambda x: re.sub(r"[\s_-]+", " ", x.lower()).strip()
        table = {norm(k): v for k, v in CATEGORICAL[pred].items()}
        v = table.get(norm(value))
        if not v:
            stats["value not allowed"] += 1
            return []
        if pred in consistent and not consistent[pred](v):
            stats["wording does not support value"] += 1
            return []
        value = v
    elif pred == "restoration_eta":
        m = re.search(r"(\d{1,2})[:hu.]?(\d{2})?", value)
        if not m or m.group(1) not in span:
            stats["time not in span"] += 1
            return []
        at = re.search(rf"(?<!\d)0?{int(m.group(1))}(?!\d)[:hu.]?(\d{{2}})?", span)
        if not at or not is_eta(span, at.start(), at.end()):
            stats["not an expected end time"] += 1
            return []
        value = f"{int(m.group(1)):02d}:{int(m.group(2) or 0):02d}"
        out_unit = None
    else:
        if THRESHOLD_RX.search(span):
            stats["threshold, not a figure"] += 1
            return []
        if pred.startswith("customers") and re.search(r"\d\s*%", span):
            stats["percentage, not a count"] += 1
            return []
        if pred == "imports" and NOT_IMPORT_RX.search(span):
            stats["limit, not an import"] += 1
            return []
        if pred in ("offshore_loss", "pv_loss", "load_loss") and (not LOSS_RX.search(span) or
                                                                 re.search(r"reconnect|herinschakel|reconnex", span, re.I)):
            stats["no loss wording"] += 1
            return []
        n = parse_number(value.replace(" ", ""))
        dv, ds = _digits(value), _digits(span)
        core = dv.rstrip("0") if len(dv.rstrip("0")) >= 2 else dv
        if n is None or not dv or core not in ds:
            stats["number not in span"] += 1
            return []
        if out_unit == "MW":
            n = to_mw(n, unit if unit in ("GW", "MW") else ("GW" if n < 20 else "MW"))
        vnum = vlo = vhi = n
        value = str(int(round(n)))
    # subject
    scope = None
    if pred in ASSET_PREDICATES or (pred == "restoration_eta" and raw.get("subject")):
        subj_text = (raw.get("subject") or "").strip()
        in_span = ex.grid.find_mentions(span)
        ms = ex.grid.find_mentions(subj_text) if subj_text else in_span
        span_ids = {i for m in in_span for i in m.ids}
        if not ms or not all(i in span_ids for m in ms for i in m.ids):
            stats["asset not named in the quote"] += 1   # e.g. 'OK to energise.' about an asset named elsewhere
            return []
        ids = sorted({(m.kind, i) for m in ms for i in m.ids})
        circuits_of_one_ref = len(ms) == 1 and ms[0].kind == "circuit"   # '150.1529/1530' -> both circuits
        if not ids or (len(ids) != 1 and not circuits_of_one_ref):
            stats["asset not resolved"] += 1
            return []
        subjects = []
        for kind, i in ids:
            if kind == "circuit":
                subjects.append((f"circuit:{i}", ex._circuit_label(i), "circuit"))
            else:
                sj, lb = ex._site_subject(i)
                subjects.append((sj, lb, "site"))
    elif pred == "restoration_eta":
        stats["no subject"] += 1
        return []
    else:
        subj, label = TOPIC_SUBJECT[pred]
        subjects = [(subj, label, "topic")]
        if pred.startswith("customers_"):
            sc = (raw.get("scope") or "").strip()
            low = sc.lower()
            scope = DSOS.get(low) or REGION_DSO.get(REGIONS.get(low, ""), REGIONS.get(low)) or "total"
    cl = _Clause(a, b, span, span, [])
    out = []
    for n, (subj, label, st) in enumerate(subjects):
        c = ex._mk(ev, cl, n, subject=subj, subject_label=label, subject_type=st, predicate=pred, scope=scope,
                   value=value, value_num=vnum, value_low=vlo, value_high=vhi, unit=out_unit, modality=modality,
                   qualifiers=ex._quals(ev, span) + ["ai-extracted"], extraction_confidence=0.6)
        c.id = c.id.replace("c-", "a-", 1)
        c.method = tag
        stats["accepted"] += 1
        out.append(c)
    return out


def extract(events: list[dict], rule_claims: list[Claim], ex: Extractor, ai, batch: int = 12,
            progress=None) -> tuple[list[Claim], dict[str, Any]]:
    """Run the AI over candidate messages and return validated claims + a small report."""
    stats: Counter = Counter()
    cands = candidates(events, rule_claims)
    by_id = {e["id"]: e for e in cands}
    tag = f"ai:{ai.name}:{ai.model}"
    out: list[Claim] = []
    for i in range(0, len(cands), batch):
        chunk = cands[i:i + batch]
        items = [{"id": f"m{j + 1}", "text": e["text"]} for j, e in enumerate(chunk)]
        ref = {f"m{j + 1}": e["id"] for j, e in enumerate(chunk)}
        res = ai.extract_batch(items)
        for mid, raws in res.items():
            ev = by_id[ref[mid]]
            ex._off = (ev.get("sent_at") or "")[19:] or "+01:00"
            for raw in raws:
                stats["proposed"] += 1
                for c in validate(raw, ev, ex, tag, stats):
                    if not any(o.event_id == c.event_id and o.key == c.key and o.value == c.value for o in out):
                        out.append(c)
        if progress:
            progress(min(i + batch, len(cands)), len(cands))
    return out, {"candidates": len(cands), "provider": ai.name, "model": ai.model, **dict(stats)}
