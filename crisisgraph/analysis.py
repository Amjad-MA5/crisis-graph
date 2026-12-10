"""Import-time analysis: turn events + claims into graph records.

Everything here walks forward in time and only ever looks at the past: a relation
(supersedes, conflicts, corroborates) carries the time `t` at which it became derivable,
so a query "as of T" that keeps only records with t <= T never sees the future.
Values that do change later (a conflict being resolved, an action being closed) are
stored with their own time and compared with T at query time.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from .claims import PREDICATES, Ack, Claim, Extractor
from .grid import Grid
from .textutil import fold, slug

# --------------------------------------------------------------------------- time

def t_ms(iso: str | None) -> int | None:
    if not iso:
        return None
    return int(datetime.fromisoformat(iso).timestamp() * 1000)


def hhmm(iso: str | None) -> str:
    return iso[11:16] if iso else "--:--"


# --------------------------------------------------------------------------- parties

PUBLIC = "Public"


def party_of(p: dict | None) -> tuple[str, str, str, str | None]:
    """(key, label, type, category) of a sender or recipient.

    Elia staff are grouped by crisis cell (CCP, CCC ...), everyone else by organisation
    (NCCN, Fluvius, Belga ...). category is the roster cell (DSO, Press, Fire & rescue ...)."""
    if not p:
        return ("unknown", "Unknown", "unknown", None)
    kind = p.get("kind")
    if kind == "public":
        return (PUBLIC, "Public / social media", "public", "Public")
    if kind == "system":
        return (f"system:{p.get('raw')}", p.get("raw") or "System", "system", None)
    org, cell = p.get("org"), p.get("cell")
    if org == "Elia" and not cell:
        return ("Elia", "Elia (corporate)", "internal", "Elia")
    if org == "Elia" and cell:
        return (cell, cell, "internal", cell)
    if org:
        return (org, org, "external", cell)
    if cell:
        return (cell, cell, "internal", cell)
    if kind in ("channel", "group"):
        return (f"channel:{p.get('raw')}", p.get("raw") or "channel", "channel", None)
    return (f"unresolved:{p.get('raw')}", p.get("raw") or "unknown", "unknown", None)


def source_info(ev: dict) -> dict[str, Any]:
    a = ev.get("author") or {}
    key, label, ptype, cat = party_of(a)
    if ev.get("source") == "social" and (ev.get("fields") or {}).get("official") and key == PUBLIC:
        acc = (ev.get("fields") or {}).get("account") or a.get("raw")
        key, label, ptype, cat = (f"account:{acc}", acc, "official-account", "Official account")
    return {"party": key, "party_label": label, "party_type": ptype, "category": cat,
            "person": a.get("person"), "role": a.get("role"), "cell": a.get("cell"), "org": a.get("org"),
            "raw": a.get("raw"), "source": ev.get("source"), "kind": ev.get("kind")}


# Authority of a source for a kind of fact (0..1). Predicate-specific: no channel is trusted blindly.
_AUTH: dict[str, dict[str, float]] = {
    "asset": {"CCP": 1.0, "NCC": 1.0, "CCNO": 0.9, "CC-Sud": 0.9, "Field North": 0.9, "Field South": 0.9,
              "CCI": 0.8, "Main crisis room": 0.7, "DSO": 0.6, "Neighbouring TSO": 0.6},
    "customers": {"DSO": 1.0, "CCNO": 0.8, "CC-Sud": 0.8, "CCP": 0.6, "NCC": 0.6, "Main crisis room": 0.6,
                  "CCC": 0.5},
    "power": {"CCP": 1.0, "NCC": 1.0, "Main crisis room": 0.8, "Neighbouring TSO": 0.6, "Grid user": 0.5},
    "load_shedding": {"CCP": 1.0, "Main crisis room": 1.0, "NCC": 0.9, "CCC": 0.7},
    "fire": {"Fire & rescue": 1.0, "Field North": 0.85, "Field South": 0.85, "CCNO": 0.8, "CC-Sud": 0.8,
             "CCI": 0.8, "Security": 0.5, "NCC": 0.7, "CCP": 0.7, "Police": 0.7},
    "cyber": {"CCB": 1.0, "Cyber cell": 0.9, "IT": 0.8, "SOC": 0.7, "Vendor": 0.6},
    "security": {"Police": 1.0, "SOC": 0.9, "CCNO": 0.8, "CC-Sud": 0.8, "Field North": 0.8, "Field South": 0.8,
                 "CCI": 0.7, "Security": 0.7},
    "eta": {"CCP": 0.9, "NCC": 0.9, "CCNO": 0.9, "CC-Sud": 0.9, "DSO": 0.9, "CCI": 0.8},
}
_AUTH_DEFAULT_INTERNAL = 0.55
_AUTH_DEFAULT_EXTERNAL = 0.3


def authority(predicate: str, src: dict) -> float:
    fam = PREDICATES[predicate]["family"]
    table = _AUTH.get(fam, {})
    if src["party_type"] == "public":
        return 0.1
    if src["source"] == "press" and src["party"] != "Elia":
        return 0.2                     # news outlet
    if src["party_type"] == "official-account" or (src["source"] in ("press", "social") and src["party"] == "Elia"):
        return 0.45                    # own publication: relays, does not observe
    cat = src.get("category")
    if cat in table:
        return table[cat]
    return _AUTH_DEFAULT_INTERNAL if src["party_type"] == "internal" else _AUTH_DEFAULT_EXTERNAL


def directness(c: Claim, ev: dict) -> float:
    q = set(c.qualifiers)
    if "question" in q:
        return 0.1
    if "reported-speech" in q:
        return 0.2
    if "hearsay" in q or "secondary-source" in q:
        return 0.4
    if "draft" in q:
        return 0.4
    if ev.get("source") == "eecomm":
        validated = None
        m = re.search(r"\|\s*(yes|no)\s*\|", c.span, re.I)
        if m:
            validated = m.group(1).lower() == "yes"
        return 1.0 if validated else (0.5 if validated is False else 0.8)
    if ev.get("time_quality") in ("export", "inherited"):
        return 0.6
    if "inferred-subject" in q:
        return 0.6
    if "speech-to-text" in q:
        return 0.75
    return 0.9


def assertive(c: Claim) -> tuple[bool, str | None]:
    q = set(c.qualifiers)
    if c.polarity == "negated":
        return False, "value stated as wrong / not the case"
    if "question" in q:
        return False, "question, not a statement"
    if "reported-speech" in q:
        return False, "quotes or reports what someone else said"
    if "hearsay" in q:
        return False, "relayed second-hand ('X says ...')"
    if c.subject_type == "unresolved":
        return False, "asset reference is ambiguous"
    return True, None


# --------------------------------------------------------------------------- values

def same_value(a: Claim, b: Claim, tol: float = 0.1) -> bool:
    if a.value_num is not None and b.value_num is not None:
        lo1, hi1 = a.value_low or a.value_num, a.value_high or a.value_num
        lo2, hi2 = b.value_low or b.value_num, b.value_high or b.value_num
        if lo1 <= hi2 and lo2 <= hi1:
            return True
        return abs(a.value_num - b.value_num) <= tol * max(abs(a.value_num), abs(b.value_num), 1)
    return a.value == b.value


def fmt_value(c: Claim | dict) -> str:
    d = c if isinstance(c, dict) else asdict(c)
    v, unit = d.get("value"), d.get("unit")
    if unit == "MW" and d.get("value_num") is not None:
        n = d["value_num"]
        return f"{n / 1000:.1f} GW" if n >= 1000 else f"{int(n)} MW"
    if unit == "customers" and d.get("value_num") is not None:
        lo, hi = d.get("value_low"), d.get("value_high")
        if lo and hi and lo != hi:
            return f"{int(lo):,}–{int(hi):,} customers"
        return f"{int(d['value_num']):,} customers"
    from .claims import VALUE_LABELS
    return VALUE_LABELS.get((d.get("predicate"), v)) or VALUE_LABELS.get(v, v)


# --------------------------------------------------------------------------- relations

@dataclass
class Relation:
    type: str            # SUPERSEDES | CONFLICTS_WITH | CORROBORATES | REPEATS
    src: str             # claim id (the newer claim)
    dst: str             # claim id (the claim it relates to)
    t: str               # when it became derivable (ISO)
    reason: str
    resolved_t: str | None = None
    resolved_reason: str | None = None
    resolved_by: str | None = None


@dataclass
class ClaimState:
    authority: float
    directness: float
    party: str
    party_label: str
    assertive: bool
    exclusion: str | None
    role: str = "unlinked"                # reference | corroborates | conflict | superseded-later | special | excluded
    ref_from: str | None = None           # time this claim became the reference value of its key
    ref_until: str | None = None          # time another claim replaced it
    superseded_reason: str | None = None


def relate(claims: list[Claim], src: dict[str, dict], events: dict[str, dict]) -> tuple[list[Relation], dict[str, ClaimState]]:
    """Walk each fact (subject|predicate|scope) forward in time and derive relations."""
    order = {c.id: i for i, c in enumerate(claims)}
    states: dict[str, ClaimState] = {}
    for c in claims:
        s = src[c.event_id]
        ok, why = assertive(c)
        states[c.id] = ClaimState(authority=authority(c.predicate, s), directness=directness(c, events[c.event_id]),
                                  party=s["party"], party_label=s["party_label"], assertive=ok, exclusion=why)
    # values that are known not to be observations: installed capacity, worst cases, forecasts
    special: dict[str, list[Claim]] = defaultdict(list)
    for c in claims:
        if c.predicate == "installed_capacity" or c.modality in ("worst-case", "forecast", "planned"):
            special["installed" if c.predicate == "installed_capacity" else c.modality].append(c)

    rels: list[Relation] = []
    by_key: dict[str, list[Claim]] = defaultdict(list)
    for c in claims:
        by_key[c.key].append(c)

    for key, cs in by_key.items():
        cs.sort(key=lambda c: (t_ms(c.reported_at) or 0, order[c.id]))
        pred = cs[0].predicate
        stateful = PREDICATES[pred]["stateful"]
        ref: Claim | None = None
        corrected: dict[str, Claim] = {}        # value -> claim that corrected it
        open_conf: list[Relation] = []
        bad_claim: dict[str, Claim] = {}

        def lowgrade(c: Claim) -> bool:
            return bool({"hearsay", "secondary-source", "draft", "summary-snapshot"} & set(c.qualifiers))

        def become_ref(c: Claim, old: Claim | None, reason: str | None) -> None:
            nonlocal ref
            if old is not None:
                states[old.id].ref_until = c.reported_at
                states[old.id].role = "superseded-later" if states[old.id].role == "reference" else states[old.id].role
                states[old.id].superseded_reason = reason
                rels.append(Relation("SUPERSEDES", c.id, old.id, c.reported_at, reason or "newer value"))
            states[c.id].role = "reference"
            states[c.id].ref_from = c.reported_at
            ref = c
            # conflicts whose 'bad' claim now matches the new reference were premature, not wrong
            for r in open_conf:
                if r.resolved_t is None and same_value(bad_claim[r.src], c):
                    r.resolved_t, r.resolved_reason, r.resolved_by = c.reported_at, "the reference value changed to this value", c.id

        for c in cs:
            st = states[c.id]
            if c.polarity == "negated" and c.is_correction is False:
                # a value named as wrong: remember it, so later repetitions are flagged as outdated
                pass
            if not st.assertive:
                st.role = "excluded"
                continue
            is_ai = c.method.startswith("ai:")
            if is_ai and ref is not None and not same_value(c, ref):
                st.role = "ai-different"          # AI proposes, rules verify: no override, no conflict
                continue
            if ref is not None and ref.method.startswith("ai:") and not is_ai and not same_value(c, ref):
                become_ref(c, ref, "rule-based evidence replaces an AI-extracted value")
                continue
            if c.modality in ("worst-case", "forecast", "planned", "requested") and pred != "restoration_eta":
                st.role = "special"
                continue
            if "summary-snapshot" in c.qualifiers and ref is not None and not same_value(c, ref):
                st.role = "historical"
                continue
            for v in c.corrects_values:
                for old in cs:
                    if old.value == v and (t_ms(old.reported_at) or 0) <= (t_ms(c.reported_at) or 0):
                        corrected.setdefault(v, c)
            if ref is None:
                become_ref(c, None, None)
                continue
            if same_value(c, ref):
                independent = st.party != states[ref.id].party and "copy-of-earlier-version" not in c.qualifiers
                if st.authority > states[ref.id].authority and not lowgrade(c) and c.modality == ref.modality:
                    # a stronger source for the same value becomes the reference (no value change)
                    old = ref
                    states[old.id].ref_until = c.reported_at
                    states[old.id].role = "corroborates"
                    states[c.id].role = "reference"
                    states[c.id].ref_from = c.reported_at
                    rels.append(Relation("CORROBORATES" if independent else "REPEATS", old.id, c.id, c.reported_at,
                                         "same value, now backed by a more authoritative source"))
                    ref = c
                    for r in open_conf:
                        if r.resolved_t is None and states[r.src].party == st.party:
                            r.resolved_t, r.resolved_reason, r.resolved_by = (
                                c.reported_at, f"{st.party_label} now reports the reference value", c.id)
                    continue
                rels.append(Relation("CORROBORATES" if independent else "REPEATS", c.id, ref.id, c.reported_at,
                                     "same value from an independent source" if independent
                                     else "same value repeated by the same source or a copy"))
                st.role = "corroborates"
                for r in open_conf:
                    if r.resolved_t is None and states[r.src].party == st.party:
                        r.resolved_t, r.resolved_reason, r.resolved_by = (
                            c.reported_at, f"{st.party_label} now reports the reference value", c.id)
                continue
            a_c, a_r = st.authority, states[ref.id].authority
            if c.is_correction and (ref.value in c.corrects_values or not c.corrects_values) and not lowgrade(c):
                corrected.setdefault(ref.value, c)
                become_ref(c, ref, f"explicit correction by {st.party_label} at {hhmm(c.reported_at)}")
                continue
            hit = next((corr for v, corr in corrected.items() if same_value(c, _probe(c, v))), None)
            if hit is not None and not c.is_correction:
                r = Relation("CONFLICTS_WITH", c.id, ref.id, c.reported_at,
                             f"repeats {fmt_value(c)}, a figure corrected at {hhmm(hit.reported_at)} "
                             f"by {states[hit.id].party_label}")
                rels.append(r); open_conf.append(r); bad_claim[c.id] = c
                st.role = "conflict"
                continue
            spec = _special_match(c, special)
            if spec is not None and c.modality == "observed":
                what = "installed capacity" if spec.predicate == "installed_capacity" else f"{spec.modality} figure"
                r = Relation("CONFLICTS_WITH", c.id, ref.id, c.reported_at,
                             f"{fmt_value(c)} matches the {what} given at {hhmm(spec.reported_at)} by "
                             f"{states[spec.id].party_label}, reported here as an observed value")
                rels.append(r); open_conf.append(r); bad_claim[c.id] = c
                st.role = "conflict"
                continue
            if ref.modality == "estimate" and c.modality == "observed" and a_c >= a_r - 0.1 and not lowgrade(c):
                become_ref(c, ref, f"refined figure: estimate replaced by {st.party_label}'s reported figure")
                continue
            if c.is_correction and not lowgrade(c) and a_c >= a_r - 0.2:
                become_ref(c, ref, f"explicit correction by {st.party_label} at {hhmm(c.reported_at)}")
                continue
            vf = t_ms(c.valid_from) if c.valid_from and len(c.valid_from) > 19 else None
            ref_time = t_ms(ref.valid_from) if ref.valid_from and len(ref.valid_from) > 19 else t_ms(ref.reported_at)
            if stateful and vf is not None and ref_time and vf < ref_time:
                st.role = "historical"          # a recap of an earlier moment, not the current state
                continue
            if pred == "fire_status" and c.value == "extinguished" and a_c < 0.95 and ref.value in ("burning", "under_control") \
                    and not re.search(r"\bOVD\b|(volgens|according to|selon)\s+(de |the |les )?(brandweer|fire brigade|pompiers)", c.span, re.I):
                # only the fire brigade can say that a fire is out
                r = Relation("CONFLICTS_WITH", c.id, ref.id, c.reported_at,
                             f"{st.party_label} says the fire is out; not confirmed by the fire brigade")
                rels.append(r); open_conf.append(r); bad_claim[c.id] = c
                st.role = "conflict"
                continue
            if pred == "security_event" and ref.value == "confirmed" and c.value == "suspected":
                st.role = "historical"          # a weaker statement about the same event, not a contradiction
                continue
            if pred == "security_event" and ref.value == "suspected" and c.value == "confirmed" and not lowgrade(c):
                become_ref(c, ref, f"escalation reported by {st.party_label}")
                continue
            progressive = pred in ("customers_restored", "customers_without_power", "imports")
            if stateful and (a_c >= a_r - 0.15 or (progressive and a_c >= 0.4)) and not lowgrade(c):
                become_ref(c, ref, f"state change reported by {st.party_label}")
                continue
            if a_c > a_r + 0.2 and not lowgrade(c):
                become_ref(c, ref, f"more authoritative source ({st.party_label})")
                continue
            if stateful and c.valid_from and ref.valid_from and (t_ms(c.valid_from) or 0) < (t_ms(ref.valid_from) or 0):
                st.role = "historical"
                continue
            r = Relation("CONFLICTS_WITH", c.id, ref.id, c.reported_at,
                         f"{st.party_label} reports {fmt_value(c)} while the current reference "
                         f"({states[ref.id].party_label}, {hhmm(ref.reported_at)}) is {fmt_value(ref)}")
            rels.append(r); open_conf.append(r); bad_claim[c.id] = c
            st.role = "conflict"
        # a later correction by the same party resolves its own conflicts
        for r in open_conf:
            if r.resolved_t is not None:
                continue
            party = states[r.src].party
            for c in cs:
                if (t_ms(c.reported_at) or 0) > (t_ms(r.t) or 0) and states[c.id].party == party and \
                        (c.is_correction or states[c.id].role in ("reference", "corroborates")) and \
                        not same_value(c, bad_claim[r.src]):
                    r.resolved_t, r.resolved_reason, r.resolved_by = (
                        c.reported_at, f"{states[c.id].party_label} corrected it", c.id)
                    break
    return rels, states


def _probe(c: Claim, value: str) -> Claim:
    p = Claim(**{**asdict(c), "value": value})
    try:
        n = float(value)
        p.value_num = p.value_low = p.value_high = n
    except ValueError:
        p.value_num = p.value_low = p.value_high = None
    return p


def _special_match(c: Claim, special: dict[str, list[Claim]]) -> Claim | None:
    if c.value_num is None:
        return None
    pool = [s for s in special.get("installed", []) if s.subject in (c.subject, "topic:capacity")]
    pool += [s for s in special.get("worst-case", []) if s.key == c.key]
    for s in pool:
        if (t_ms(s.reported_at) or 0) <= (t_ms(c.reported_at) or 0) and s.value_num and \
                abs(s.value_num - c.value_num) <= 0.03 * s.value_num:
            return s
    return None


# --------------------------------------------------------------------------- incidents

NON_INCIDENT_TABS = {"acties", "overview", "feedback"}
WORKSTREAM_TABS = ("system overview", "nccn liaison", "bemanning", "bewaking", "critical users", "soc security")
TOPIC_WORDS = [
    (r"offshore", ["offshore_loss", "installed_capacity"]),
    (r"\bpv\b|sunlink|solar|herinschakeling", ["pv_loss"]),
    (r"cyber", ["cyber_attribution"]),
    (r"system overview", ["imports", "shortfall", "load_loss", "load_shedding"]),
    (r"brand|fire|feu|incendie", ["fire_status", "fire_count"]),
]


@dataclass
class Incident:
    id: str
    label: str
    kind: str                     # logged (a logging tab) | derived (from claims)
    t: str                        # first evidence
    tab: str | None = None
    subjects: set[str] = field(default_factory=set)
    predicates: set[str] = field(default_factory=set)
    scopes: set[str] = field(default_factory=set)
    workstream: bool = False


def build_incidents(scenario: str, events: list[dict], claims: list[Claim], grid: Grid) -> tuple[list[Incident], dict[str, str]]:
    tabs: dict[str, list[dict]] = defaultdict(list)
    for e in events:
        if e["source"] == "logging" and e.get("title") and fold(e["title"]) not in NON_INCIDENT_TABS \
                and e.get("time_quality") != "export":
            tabs[e["title"]].append(e)
    incidents: list[Incident] = []
    from .claims import DSOS, REGION_DSO, REGIONS
    for tab, rows in tabs.items():
        rows.sort(key=lambda e: e["sent_at"] or "")
        inc = Incident(id=f"{scenario}:inc:{slug(tab)}", label=tab, kind="logged", t=rows[0]["sent_at"], tab=tab,
                       workstream=any(w in fold(tab) for w in WORKSTREAM_TABS))
        title = re.sub(r"(\d{2,3}\.\d+)-(\d+)", r"\1/\2", tab)
        for m in grid.find_mentions(title):
            if m.kind == "circuit":
                inc.subjects |= {f"circuit:{c}" for c in m.ids}
            elif len(m.ids) == 1:
                inc.subjects.add(f"site:{m.ids[0]}")
        if not inc.subjects and not inc.workstream:
            counts: dict[str, int] = defaultdict(int)
            for e in rows:
                for m in grid.find_mentions(e["text"]):
                    if m.kind == "station" and len(m.ids) == 1:
                        counts[f"site:{m.ids[0]}"] += 1
            if counts:
                inc.subjects.add(max(counts, key=counts.get))
        for rx, preds in TOPIC_WORDS:
            if re.search(rx, tab, re.I):
                inc.predicates |= set(preds)
        for w in re.findall(r"[A-Za-zÀ-ÿ-]+", tab):
            lw = w.lower()
            if lw in DSOS:
                inc.scopes.add(DSOS[lw])
            elif lw in REGIONS:
                inc.scopes.add(REGION_DSO.get(REGIONS[lw], REGIONS[lw]))
        if inc.scopes:
            inc.predicates |= {"customers_affected", "customers_without_power", "customers_restored", "restoration_eta"}
        incidents.append(inc)

    by_subject = defaultdict(list)
    for inc in incidents:
        for s in inc.subjects:
            by_subject[s].append(inc)
    groups = {c.circuit_id: c.group for c in grid.circuits}

    def match(c: Claim) -> Incident | None:
        if c.subject in by_subject:
            return by_subject[c.subject][0]
        if c.subject.startswith("circuit:"):
            cid = c.subject[8:]
            for s, incs in by_subject.items():
                if s.startswith("circuit:") and groups.get(s[8:]) and groups.get(s[8:]) == groups.get(cid):
                    return incs[0]
        if c.predicate in ("customers_affected", "customers_without_power", "customers_restored") and c.scope:
            for inc in incidents:
                if c.scope in inc.scopes:
                    return inc
        if c.predicate == "restoration_eta" and c.subject.startswith("topic:restoration-"):
            for inc in incidents:
                if any(fold(s) in c.subject for s in inc.scopes):
                    return inc
        if c.subject_type == "topic":
            for inc in incidents:
                if c.predicate in inc.predicates and not inc.scopes:
                    return inc
        if c.subject.startswith("circuit:"):
            ends = {f"site:{x.from_site}" for x in grid.by_circuit.get(c.subject[8:], [])} | \
                   {f"site:{x.to_site}" for x in grid.by_circuit.get(c.subject[8:], [])}
            for inc in incidents:
                if not inc.workstream and inc.subjects & ends:
                    return inc
        if c.predicate in ("fire_status",) and c.subject in by_subject:
            return by_subject[c.subject][0]
        return None

    derived: dict[str, Incident] = {}
    assign: dict[str, str] = {}
    for c in sorted(claims, key=lambda c: c.reported_at):
        inc = match(c)
        if inc is None:
            if c.subject_type == "circuit":
                cs_ = grid.by_circuit.get(c.subject[8:], [])
                grp = (cs_[0].group or c.subject[8:]) if cs_ else c.subject[8:]
                ends = f"{cs_[0].from_name} - {cs_[0].to_name}" if cs_ else c.subject_label
                dkey, label = f"group:{grp}", f"{grp} {ends} (from messages)"
            elif c.subject_type == "site":
                dkey, label = c.subject, f"{c.subject_label} (from messages)"
            elif c.subject_type == "unresolved":
                dkey, label = "unresolved", "Unresolved asset references"
            else:
                fam = PREDICATES[c.predicate]["family"]
                dkey = f"family:{fam}"
                label = {"customers": "Customer impact", "load_shedding": "Load-shedding plan",
                         "cyber": "Cyber attribution", "fire": "Fire", "power": "System balance",
                         "eta": "Restoration timing", "security": "Security events"}.get(fam, fam)
            inc = derived.get(dkey)
            if inc is None:
                inc = Incident(id=f"{scenario}:inc:{slug(dkey)}", label=label, kind="derived", t=c.reported_at)
                if c.subject_type in ("site", "circuit"):
                    inc.subjects.add(c.subject)
                derived[dkey] = inc
        assign[c.id] = inc.id
    return incidents + list(derived.values()), assign


# --------------------------------------------------------------------------- deliveries & acks

def deliveries(ev: dict) -> list[dict]:
    """Who an event reached, and how strong that evidence is.

    addressed: named recipient of an e-mail/form, member of a channel/group/briefing
    receipt:   spoken to directly on a phone call (logged call note)
    broadcast: mass SMS / alert audience
    public:    published to anyone"""
    out = []
    seen = set()
    sender = party_of(ev.get("author"))[0]
    for r in ev.get("recipients") or []:
        key, label, ptype, cat = party_of(r)
        if key == sender or ptype in ("channel", "system") or key in seen:
            continue
        reach = r.get("reach") or "direct"
        if reach == "public":
            evidence = "public"
        elif reach == "broadcast":
            evidence = "broadcast"
        elif ev.get("source") == "call" and reach == "direct":
            evidence = "receipt"
        else:
            evidence = "addressed"
        seen.add(key)
        out.append({"party": key, "label": label, "type": ptype, "category": cat, "reach": reach,
                    "evidence": evidence})
    return out


def resolve_acks(acks: list[Ack], events: list[dict], deliv: dict[str, list[dict]]) -> list[dict]:
    by_t = sorted(events, key=lambda e: e["sent_at"] or "")
    out = []
    for a in acks:
        ref = a.refers_to
        ack_ev = next(e for e in events if e["id"] == a.event_id)
        if not ref:
            at = t_ms(a.at) or 0
            cands = []
            for e in by_t:
                te = t_ms(e["sent_at"]) or 0
                if te >= at or at - te > 60 * 60 * 1000 or e["id"] == a.event_id:
                    continue
                if party_of(e.get("author"))[0] == a.party:
                    continue
                if any(d["party"] == a.party for d in deliv.get(e["id"], [])):
                    same_channel = e.get("channel") == ack_ev.get("channel")
                    cands.append((same_channel, te, e["id"]))
            if cands:
                cands.sort()
                ref = cands[-1][2]
        if ref:
            out.append({"party": a.party, "label": a.party_label, "kind": a.kind, "event": a.event_id,
                        "refers_to": ref, "t": a.at, "span": a.span})
    return out


# --------------------------------------------------------------------------- actions

STATUS_NORM = [
    (r"\b(closed|clos|done|gedaan|fait|afgesloten|ok|réglé|solved|opgelost|terminé)\b", "closed"),
    (r"\b(ongoing|lopend|en cours|in progress|bezig|busy)\b", "in progress"),
    (r"\b(requested|gevraagd|demandé|asked)\b", "requested"),
    (r"\b(open|ouvert|todo|to do|te doen)\b", "open"),
    (r"\b(decision|beslissing|décision)\b", "decided"),
    (r"\b(plan|planned|gepland)\b", "planned"),
    (r"\b(info)\b", "info"),
]


def norm_status(raw: str | None) -> str:
    if not raw:
        return "unknown"
    for rx, v in STATUS_NORM:
        if re.search(rx, raw, re.I):
            return v
    return "unknown"


def build_actions(events: list[dict], roster) -> list[dict]:
    export_t = max((e["sent_at"] for e in events if e["source"] == "logging" and e["sent_at"]), default=None)
    out = []
    for e in events:
        if e["source"] != "logging" or e.get("time_quality") == "export":
            continue
        f = e.get("fields") or {}
        cols = f.get("columns") or {}
        is_acties = fold(e.get("title") or "") == "acties"
        text = cols.get("Action") if is_acties else (cols.get("Action") or cols.get("Actie") or cols.get("Action taken"))
        if not text or not str(text).strip():
            continue
        who = f.get("who") or cols.get("Who") or (None if is_acties else cols.get("Crisis cell"))
        owner = roster.resolve(str(who)) if who else None
        okey, olabel, _t, _c = party_of(owner.__dict__ if owner and owner.kind != "unknown" else None) if owner else (
            "unknown", "Unknown", "unknown", None)
        if owner and owner.kind == "unknown":
            okey, olabel = f"unresolved:{who}", str(who)
        status_raw = f.get("status") or cols.get("Status")
        out.append({
            "id": e["id"], "event": e["id"], "t": e["sent_at"], "text": str(text).strip(),
            "kind": "ACTIES" if is_acties else f"tab: {e.get('title')}",
            "owner_raw": who, "owner": okey if who else "unknown", "owner_label": olabel if who else "Unknown (not stated)",
            "owner_role": owner.role if owner else None,
            "status_raw": status_raw, "status_norm": norm_status(status_raw),
            # A status with its own time is valid from that time. ACTIES status without a time is
            # only known as of the workbook export (no future leakage).
            "status_t": f.get("status_time") or (export_t if is_acties else e["sent_at"]),
            "status_time_known": bool(f.get("status_time")) or not is_acties,
            "export_t": export_t,
        })
    return out


# --------------------------------------------------------------------------- reporting

AUTHORITIES = {"NCCN": "NCCN", "CCB": "Centre for Cybersecurity Belgium", "FOD": "FOD Economie",
               "CREG": "CREG", "Cabinet": "Federal Cabinet Energy", "Governor": "Province / Governor",
               "Creos": "Creos Luxembourg", "TenneT": "TenneT", "RTE": "RTE", "Infrabel": "Infrabel"}
_AUTH_RX = re.compile(r"\b(NCCN|CCB|FOD(?: Economie)?|CREG|Cabinet|Governor|Gouverneur|Creos|TenneT|RTE|Infrabel)\b")
_NOTIFY_RX = re.compile(r"\b(notif\w*|genotificeerd|informed|geïnformeerd|informé\w*|incident report|melding|"
                        r"verwittigd|prévenu|alerted)\b", re.I)
_OBLIG_RX = re.compile(r"(must (notify|report|inform)|obligation|verplicht\w*|obligatoire|within \d+\s?(h|hours|uur)|"
                       r"binnen \d+\s?(u|uur)|dans les \d+\s?h|deadline|uiterlijk|at the latest|au plus tard|NIS ?2|"
                       r"REMIT|UMM|early warning)", re.I)
_DUE_RX = re.compile(r"(within \d+\s?(h|hours|uur|min)|binnen \d+\s?(u|uur|min)|before \d{1,2}[:h]\d{2}|"
                     r"voor \d{1,2}[:u]\d{2}|avant \d{1,2}h\d{2}|uiterlijk \d{1,2}[:u]\d{2}|at the latest \d{1,2}[:h]\d{2})",
                     re.I)
_STATED_T_RX = re.compile(r"(notif\w*|informed|geïnformeerd|informé\w*)\s+(at\s+|om\s+|à\s+)?(?P<h>[01]?\d|2[0-3])[:hu](?P<m>[0-5]\d)", re.I)


def _authority_name(token: str) -> str:
    t = token.split()[0]
    return AUTHORITIES.get(t, AUTHORITIES.get(token, token))


def build_reporting(events: list[dict], acks: list[dict]) -> list[dict]:
    """Reporting evidence, only from what the exercise data says. No legal inference."""
    recs = []
    for e in events:
        text = (e.get("title") or "") + " " + (e.get("text") or "")
        auth_party = party_of(e.get("author"))
        rec_parties = [party_of(r) for r in e.get("recipients") or []]
        targets = set()
        kind = None
        if e["source"] == "form":
            kind = "notification form"
            targets = {p[0] for p in rec_parties if p[2] == "external"}
        elif e["source"] in ("email", "call") and auth_party[2] == "internal" and _NOTIFY_RX.search(text):
            ext = {p[0] for p in rec_parties if p[2] == "external" and
                   any(a in p[0] for a in ("NCCN", "Cybersecurity", "FOD", "CREG", "Cabinet", "Gouverneur", "Creos",
                                           "TenneT", "RTE", "Infrabel"))}
            if ext:
                kind, targets = f"{e['source']} to authority", ext
        if kind:
            for tgt in targets:
                recs.append({"audience": tgt, "kind": kind, "event": e["id"], "t": e["sent_at"],
                             "stated_time": None, "text": (e.get("title") or e["text"])[:200],
                             "obligation": (_OBLIG_RX.search(text).group(0) if _OBLIG_RX.search(text) else None),
                             "due": (_DUE_RX.search(text).group(0) if _DUE_RX.search(text) else None),
                             "anomaly": None})
        # internal mentions: "NCCN notified 16:58", "CCB informed 11:45"
        if e["source"] not in ("form",) and auth_party[2] in ("internal",):
            for m in _AUTH_RX.finditer(text):
                window = text[m.start(): m.end() + 40]
                sm = _STATED_T_RX.search(window)
                if not sm:
                    continue
                stated = f"{e['sent_at'][:10]}T{int(sm.group('h')):02d}:{sm.group('m')}:00{e['sent_at'][19:]}"
                anomaly = None
                if (t_ms(stated) or 0) > (t_ms(e["sent_at"]) or 0) + 2 * 60 * 1000:
                    anomaly = (f"message at {hhmm(e['sent_at'])} says the notification happened at "
                               f"{hhmm(stated)} (later than the message itself)")
                recs.append({"audience": _authority_name(m.group(1)), "kind": "mentioned in internal message",
                             "event": e["id"], "t": e["sent_at"], "stated_time": stated,
                             "text": window.strip()[:160], "obligation": None, "due": None, "anomaly": anomaly})
    for a in acks:
        if a["kind"] == "ack":
            for r in recs:
                if r["event"] == a["refers_to"]:
                    r.setdefault("acks", []).append({"party": a["label"], "event": a["event"], "t": a["t"],
                                                     "span": a["span"]})
    return recs


# --------------------------------------------------------------------------- one scenario

def analyse(scenario: str, events: list[dict], grid: Grid, roster, ai=None, progress=None) -> dict[str, Any]:
    ex = Extractor(grid, scenario, events[0]["sent_at"][:10] if events else "2027-01-01")
    claims: list[Claim] = []
    acks: list[Ack] = []
    for e in events:
        claims += ex.extract(e)
        acks += ex.acks(e)
    ai_report: dict[str, Any] = {"provider": "rules", "accepted": 0}
    if ai is not None and getattr(ai, "name", "rules") != "rules":
        from .ai_extract import extract as ai_extract
        extra, ai_report = ai_extract(events, claims, ex, ai, progress=progress)
        pos = {e["id"]: i for i, e in enumerate(events)}
        claims = sorted(claims + extra, key=lambda c: (pos.get(c.event_id, 0), c.span_start))
    by_id = {e["id"]: e for e in events}
    src = {e["id"]: source_info(e) for e in events}
    rels, states = relate(claims, src, by_id)
    incidents, assign = build_incidents(scenario, events, claims, grid)
    deliv = {e["id"]: deliveries(e) for e in events}
    ack_recs = resolve_acks(acks, events, deliv)
    actions = build_actions(events, roster)
    reporting = build_reporting(events, ack_recs)
    return {"claims": claims, "states": states, "relations": rels, "incidents": incidents, "assign": assign,
            "deliveries": deliv, "acks": ack_recs, "actions": actions, "reporting": reporting, "sources": src,
            "ai": ai_report}
