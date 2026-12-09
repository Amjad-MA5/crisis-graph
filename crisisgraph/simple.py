"""Plain-language situation view for the one-screen UI.

Everything here is a thin re-wording of Service.snapshot(): the same facts, conflicts and
team-awareness cells, phrased so a non-specialist understands them in a few seconds.
"""
from __future__ import annotations

from typing import Any

from .claims import PREDICATES
from .experts import effective
from .experts import label as expert_label
from .service import Service, cite, fmt, hm, local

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
    "load_loss": "Demand lost", "load_shedding": "Load shedding", "cyber_attribution": "Cyber attack",
    "fire_count": "Number of fires", "imports": "Imports", "shortfall": "Evening shortfall",
    "restoration_eta": "Expected back", "installed_capacity": "Installed capacity",
}
ICONS = {"customers": "people", "fire": "flame", "power": "bolt", "load_shedding": "gauge", "cyber": "shield",
         "security": "shield", "asset": "grid", "eta": "clock"}


def sv(c: dict | None) -> str:
    if not c:
        return "–"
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
        return "disputed", "Disputed"
    if ref.get("modality") == "estimate":
        return "estimate", "Estimate"
    n = f["current"]["confidence"]["independent_sources"] if f["current"]["confidence"] else 0
    if n >= 1:
        return "confirmed", f"Confirmed by {n + 1} sources"
    return "single", "Single source"


def situation(svc: Service, sid: str, asof: int) -> dict[str, Any]:
    snap = svc.snapshot(sid, asof)
    claims = snap["claims"]
    facts = {k: f for k, f in snap["facts"].items() if f["current"]}

    # ---------------------------------------------------------------- key facts (max 4)
    def newest(pred, cond=lambda f: True):
        fs = [f for f in facts.values() if f["predicate"] == pred and cond(f)]
        return max(fs, key=lambda f: f["last_t"]) if fs else None

    tiles = []

    def add(f, lab=None, family=None):
        if not f:
            return
        st, st_text = status_of(f, claims)
        ref = claims[f["current"]["claim"]]
        tiles.append({"key": f["key"], "label": lab or label(f), "value": sv(ref), "status": st,
                      "status_text": st_text, "since": hm(f["current"]["confidence"] and ref["t"]),
                      "icon": ICONS.get(family or PREDICATES[f["predicate"]]["family"], "dot"),
                      "changed": len(f["versions"]) > 1, "previous": _previous(claims, f["key"], ref)})
    cust = newest("customers_affected", lambda f: f["scope"] == "total") or newest("customers_affected")
    add(cust, "Customers affected")
    fire = newest("fire_status")
    add(fire)
    for p in ("pv_loss", "offshore_loss", "load_loss"):
        f = newest(p)
        if f:
            add(f)
            break
    add(newest("load_shedding"))
    add(newest("cyber_attribution"))
    sec = newest("security_event", lambda f: f["current"]["raw"] != "false_alarm")
    add(sec)
    assets = [f for f in facts.values() if f["predicate"] == "asset_status"]
    n_out = sum(1 for f in assets if f["current"]["raw"] == "out")
    n_in = sum(1 for f in assets if f["current"]["raw"] == "in_service")
    if assets:
        disputed = any(c["status"] == "open" for f in assets for c in f["conflicts"])
        tile = {"key": "assets", "label": "Grid assets", "value": f"{n_out} out · {n_in} back",
                "status": "disputed" if disputed else "single", "status_text": "Reported by field and control room",
                "since": hm(max(f["last_t"] for f in assets)), "icon": "grid", "changed": False, "previous": None}
        tiles = tiles[:3] + [tile] if len(tiles) >= 4 else tiles + [tile]
    tiles = tiles[:4]

    # ---------------------------------------------------------------- needs attention (max 4)
    items = []
    seen = set()
    for f in facts.values():
        groups: dict[str, list[dict]] = {}
        for c in f["conflicts"]:
            if c["status"] == "open":
                groups.setdefault(sv(claims.get(c["claim"]["id"])), []).append(c)
        for bad_v, cs in groups.items():
            cs.sort(key=lambda c: (c["claim"]["party"].startswith("Public"), -c["t"]))
            c = cs[0]
            names = []
            for x in cs:
                if x["claim"]["party"] not in names:
                    names.append(x["claim"]["party"])
                seen.add((f["key"], x["claim"]["party"]))
            bad, good = dict(c["claim"]), c["reference"]
            names = [_who(n) for n in names]
            bad["party"] = " and ".join(names[:2]) + (f" (+{len(names) - 2})" if len(names) > 2 else "")
            plural = len(names) > 1
            good_v = sv(claims.get(good["id"]))
            what = label(f)
            if "corrected" in c["reason"]:
                title = f"{bad['party']} {'use' if plural else 'uses'} an old figure"
                text = f"{what}: {bad['party']} {'say' if plural else 'says'} {bad_v}. It was corrected to {good_v}."
            elif "worst-case" in c["reason"] or "installed capacity" in c["reason"]:
                kind = "a worst case" if "worst-case" in c["reason"] else "installed capacity"
                title = f"{bad['party']} {'report' if plural else 'reports'} {kind} as fact"
                text = f"{what}: {bad['party']} {'say' if plural else 'says'} {bad_v} — that was {kind}. Reported loss: {good_v}."
            else:
                title = f"Conflicting reports"
                text = f"{what}: {bad['party']} {'say' if plural else 'says'} {bad_v}, but {_who(good['party'])} says {good_v}."
            title, text = title[:1].upper() + title[1:], text[:1].upper() + text[1:]
            items.append({"kind": "conflict", "key": f["key"], "title": title, "text": text,
                          "t": max(x["t"] for x in cs), "at": hm(max(x["t"] for x in cs)), "party": bad["party"],
                          "cite": bad["cite"], "ref_cite": good["cite"]})
    parties = {p["key"]: p for p in snap["awareness"]["parties"]}
    corrected_keys = {f["key"] for f in facts.values() if any(c["explicit"] for c in f["corrections"]) or f["conflicts"]}
    conflict_parties = {(k, p) for k, p in seen}
    by_key: dict[str, list[dict]] = {}
    for cell in snap["awareness"]["stale"]:
        p = parties.get(cell["party"])
        if cell["key"] not in corrected_keys or not p or p["key"] in ("Elia",) or p["type"] not in ("external", "internal"):
            continue
        if (cell["key"], p["label"]) in conflict_parties:
            continue                       # already shown as 'uses an old figure'
        by_key.setdefault(cell["key"], []).append(dict(cell, label=p["label"], ptype=p["type"],
                                                       category=p.get("category") or ""))
    for key, cells in by_key.items():
        f = facts[key]
        cells.sort(key=lambda c: (_rank(c), -c["t"]))
        names = [c["label"] for c in cells]
        seen_vals = [c["value_seen"] for c in cells]
        common = max(set(seen_vals), key=seen_vals.count)
        who = names[0] if len(names) == 1 else (", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else ""))
        title = f"{names[0]} may be out of date" if len(names) == 1 else f"{len(names)} teams may be out of date"
        items.append({"kind": "outdated", "key": key, "title": title,
                      "text": f"{label(f)}: {who} last got {common}. It is now {sv(claims[f['current']['claim']])}.",
                      "t": max(c["t"] for c in cells), "at": hm(max(c["t"] for c in cells)), "party": names[0],
                      "parties": names, "cite": {"event": cells[0]["via"], "at": cells[0]["at"]},
                      "rank": min(_rank(c) for c in cells)})
    # ---------------------------------------------------------------- expert input (people stay in control)
    eff = effective(svc.store.annotations(sid, asof))
    for t in tiles:
        a = eff["by_key"].get(t["key"])
        if not a:
            continue
        f = facts.get(t["key"])
        changed_after = bool(f and claims[f["current"]["claim"]].get("ref_from_t", 0) > a["t"])
        t["expert"] = {"kind": a["kind"], "label": expert_label(a), "note": a.get("note"), "at": hm(a["t"]),
                       "value": a.get("value")}
        if a["kind"] == "correct":
            t["system_value"] = t["value"]
            t["value"] = a["value"]
            t["status"], t["status_text"] = "expert", expert_label(a)
            if changed_after and t["system_value"] != a["value"]:
                t["status"], t["status_text"] = "review", "New reports since the expert correction"
                items.append({"kind": "review", "key": t["key"], "title": f"Check {a['author']}'s correction",
                              "text": f"{t['label']}: {a['author']} set {a['value']} at {hm(a['t'])}; sources now "
                                      f"say {t['system_value']}.", "t": asof, "at": hm(asof), "party": a["author"],
                              "rank": -1})
        elif a["kind"] == "verify":
            if a.get("value") and a["value"] != t["value"]:
                items.append({"kind": "review", "key": t["key"], "title": f"Changed after {a['author']} verified it",
                              "text": f"{t['label']}: verified as {a['value']} at {hm(a['t'])}, now {t['value']}.",
                              "t": asof, "at": hm(asof), "party": a["author"], "rank": -1})
                t["expert"] = None
            else:
                t["status"], t["status_text"] = "verified", expert_label(a)
        elif a["kind"] == "doubt":
            t["status"], t["status_text"] = "doubted", expert_label(a)
    n_handled = 0
    kept = []
    for it in items:
        h = eff["handled"].get((it["key"], it["title"]))
        if h and h["t"] >= it["t"]:
            n_handled += 1
            continue
        kept.append(it)
    items = kept
    items.sort(key=lambda x: (x["kind"] not in ("review", "conflict"), x.get("rank", 0), -x["t"]))
    attention = items[:4]

    # ---------------------------------------------------------------- what changed (ticker)
    feed = []
    first_seen = {}
    for c in sorted(claims.values(), key=lambda c: c["t"]):
        if c.get("role") == "reference" or c.get("ref_from_t"):
            first_seen.setdefault(c["key"], c)
    for r in snap["relations"]:
        a, b = claims.get(r["src"]), claims.get(r["dst"])
        if not a or not b:
            continue
        f = snap["facts"].get(a["key"])
        if not f:
            continue
        what = label(f)
        if r["type"] == "SUPERSEDES":
            reason = r["reason"] or ""
            if "correction" in reason:
                feed.append({"t": r["t"], "kind": "correction", "key": a["key"],
                             "text": f"Corrected — {what}: {sv(b)} → {sv(a)}", "cite": cite(a)})
            elif "refined" in reason or "authoritative" in reason:
                feed.append({"t": r["t"], "kind": "update", "key": a["key"],
                             "text": f"Updated — {what}: {sv(b)} → {sv(a)} ({a['party_label']})", "cite": cite(a)})
            elif a["predicate"] in ("asset_status", "fire_status", "load_shedding", "security_event"):
                feed.append({"t": r["t"], "kind": "state", "key": a["key"],
                             "text": f"{what}: {sv(a)}", "cite": cite(a)})
        elif r["type"] == "CONFLICTS_WITH":
            feed.append({"t": r["t"], "kind": "conflict", "key": a["key"],
                         "text": f"Conflict — {_who(a['party_label'])}: {what} {sv(a)} (current: {sv(b)})", "cite": cite(a)})
    for key, c in first_seen.items():
        f = snap["facts"].get(key)
        if f and c["predicate"] in ("fire_status", "customers_affected", "offshore_loss", "pv_loss", "security_event",
                                    "load_shedding", "cyber_attribution", "fire_count") and \
                (c["predicate"] != "customers_affected" or c.get("scope") == "total"):
            feed.append({"t": c["t"], "kind": "new", "key": key, "text": f"New — {label(f)}: {sv(c)}", "cite": cite(c)})
    feed.sort(key=lambda x: -x["t"])
    for x in feed:
        x["at"] = hm(x["t"])

    n_msgs = sum(r["n"] for r in svc.store.channel_counts(sid, asof))
    s = svc.scenario(sid)
    return {"scenario": sid, "name": s["name"].split("—", 1)[-1].strip(), "as_of": local(asof), "clock": hm(asof),
            "tiles": tiles, "attention": attention, "n_attention": len(items), "n_handled": n_handled,
            "experts": [{"label": expert_label(a), "kind": a["kind"], "key": a["key"], "note": a.get("note"),
                         "value": a.get("value"), "item": a.get("item"), "at": hm(a["t"]), "id": a["id"]}
                        for a in reversed(eff["all"]) if a["kind"] != "withdraw" and a["id"] not in eff["withdrawn"]][:6],
            "feed": feed[:8],
            "messages": n_msgs, "sources": len({c["source"] for c in claims.values()}), "statements": len(claims),
            "exercise": True}


def why(svc: Service, sid: str, asof: int, key: str) -> dict[str, Any] | None:
    """Everything a person needs to trust (or doubt) one fact, in a few lines."""
    snap = svc.snapshot(sid, asof)
    claims = snap["claims"]
    if key == "assets":
        assets = [f for f in snap["facts"].values() if f["predicate"] == "asset_status" and f["current"]]
        assets.sort(key=lambda f: (f["current"]["raw"] != "out", -f["last_t"]))
        return {"key": key, "label": "Grid assets", "value": None, "status": "single", "explanation":
                "Each asset's status as last reported by the control room, regional cells or field teams.",
                "list": [{"label": f["subject_label"], "value": sv(claims[f["current"]["claim"]]),
                          "at": hm(claims[f["current"]["claim"]]["t"]), "party": f["current"]["party"],
                          "cite": f["current"]["cite"], "key": f["key"]} for f in assets[:14]],
                "sources": [], "history": [], "up_to_date": [], "outdated": []}
    f = snap["facts"].get(key)
    if not f or not f["current"]:
        return None
    ref = claims[f["current"]["claim"]]
    st, st_text = status_of(f, claims)
    conf = f["current"]["confidence"]
    parts = [f"{sv(ref)} — reported by {ref['party_label']} at {hm(ref['t'])}."]
    others = sorted({c["party_label"] for c in claims.values() if c["key"] == key and c.get("assertive")
                     and c["party"] != ref["party"] and c["t"] <= asof and c.get("role") in ("corroborates", "reference")
                     and c["value"] == ref["value"]})
    if others:
        parts.append(f"Also reported by {', '.join(others[:4])}{' and others' if len(others) > 4 else ''}.")
    explicit = [c for c in f["corrections"] if c["explicit"]]
    if explicit:
        last = explicit[-1]
        parts.append(f"Replaces {last['from']} ({last['reason'].split(' by ')[0]}).")
    for c in f["conflicts"]:
        if c["status"] == "open":
            parts.append(f"⚠ {c['claim']['party']} still says {sv(claims.get(c['claim']['id']))}.")
    sources = [dict(f["current"]["cite"], role="current")]
    for c in sorted(claims.values(), key=lambda c: -c["t"]):
        if len(sources) >= 4:
            break
        if c["key"] == key and c["id"] != ref["id"] and c.get("assertive") and c["value"] == ref["value"] \
                and c["party_label"] not in {s.get("party") for s in sources}:
            sources.append(dict(cite(c), role="confirms"))
    for c in f["conflicts"]:
        if c["status"] == "open":
            sources.append(dict(c["claim"]["cite"], role="conflicts"))
    hist = [{"at": hm(c["ref_from_t"]), "value": sv(c), "party": c["party_label"], "cite": cite(c)}
            for c in ref_chain(claims, key)]
    cells = [c for c in snap["awareness"]["cells"].values() if c["key"] == key]
    labels = {p["key"]: p["label"] for p in snap["awareness"]["parties"]}
    cells = [c for c in cells if c["party"] != "Elia"]
    up = sorted({labels.get(c["party"], c["party"]) for c in cells if c["status"] != "outdated"})
    old = sorted({f"{labels.get(c['party'], c['party'])} ({c['value_seen']})" for c in cells if c["status"] == "outdated"})
    confirmed = sorted({labels.get(c["party"], c["party"]) for c in cells if c["status"] in ("ack", "receipt")})
    anns = [a for a in svc.store.annotations(sid, asof) if a["key"] == key or a["kind"] == "withdraw"]
    eff = effective(anns)
    expert = [{"id": a["id"], "kind": a["kind"], "label": expert_label(a), "note": a.get("note"), "value": a.get("value"),
               "at": hm(a["t"]), "withdrawn": a["id"] in eff["withdrawn"]}
              for a in anns if a["key"] == key and a["kind"] != "withdraw"]
    cur = eff["by_key"].get(key)
    return {"key": key, "label": label(f), "value": sv(ref), "status": st, "status_text": st_text,
            "expert": expert, "expert_now": ({"kind": cur["kind"], "label": expert_label(cur), "value": cur.get("value"),
                                              "note": cur.get("note")} if cur else None),
            "explanation": " ".join(parts), "confidence": conf, "sources": sources, "history": hist,
            "up_to_date": up, "outdated": old, "confirmed_receipt": confirmed,
            "note": "'Up to date' means the current value reached them (sent, posted or told); "
                    "only phone calls and explicit replies count as confirmed receipt."}


def hm_iso(iso: str | None) -> str:
    return iso[11:16] if iso else "--:--"


def _who(name: str) -> str:
    return {"Public / social media": "social media", "Elia (corporate)": "an Elia press draft"}.get(name, name)


AUTHORITIES = ("NCCN", "FOD Economie", "Cabinet", "Province", "CCB", "Fire & rescue", "Police")


def _rank(c: dict) -> int:
    """Who matters most if they are out of date: authorities, then grid partners, then Elia cells, then press."""
    cat = c.get("category") or ""
    if cat in AUTHORITIES or c.get("label") in ("NCCN", "FOD Economie"):
        return 0
    if cat in ("DSO", "Neighbouring TSO", "Grid user", "Rail", "Hospital", "Transport"):
        return 1
    if c.get("ptype") == "internal":
        return 2
    return 3


def ref_chain(claims: dict, key: str) -> list[dict]:
    """The values this fact actually had over time: each claim that became the reference, in order."""
    chain = sorted((c for c in claims.values() if c["key"] == key and c.get("ref_from_t") is not None),
                   key=lambda c: c["ref_from_t"])
    out: list[dict] = []
    for c in chain:
        if not out or sv(out[-1]) != sv(c):
            out.append(c)
    return out


def _previous(claims: dict, key: str, ref: dict) -> str | None:
    chain = [c for c in ref_chain(claims, key) if c["ref_from_t"] < ref["ref_from_t"] and sv(c) != sv(ref)]
    return sv(chain[-1]) if chain else None
