"""Plain-language situation view for the one-screen UI.

Everything here is a thin re-wording of Service.snapshot(): the same facts, conflicts and
team-awareness cells, phrased so a non-specialist understands them in a few seconds.
"""
from __future__ import annotations

from typing import Any

from .claims import PREDICATES
from .experts import effective
from .experts import label as expert_label
from .names import plain, short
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
ASK_WHO = {"cyber_attribution": "the national cyber security centre (CCB)", "load_shedding": "Elia's control room (CCP)"}
PRESS = ("Press", "Media")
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
        return "disputed", "Sources disagree"
    if ref.get("modality") == "estimate":
        return "estimate", "Estimate"
    n = f["current"]["confidence"]["independent_sources"] if f["current"]["confidence"] else 0
    if n >= 1:
        return "confirmed", f"Confirmed by {n + 1} sources"
    return "single", "One source so far"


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
    add(cust)
    others = [newest("load_shedding"), newest("fire_status")]
    others += [next((f for f in map(newest, ("pv_loss", "offshore_loss", "load_loss")) if f), None)]
    others += [newest("cyber_attribution"), newest("security_event", lambda f: f["current"]["raw"] != "false_alarm")]
    others = [f for f in others if f]

    def keep_first(f):
        over = f["current"]["raw"] in ("extinguished", "not_activated", "unconfirmed")
        return (not any(c["status"] == "open" for c in f["conflicts"]) or f["current"]["raw"] == "extinguished", over)
    wanted = {f["key"] for f in sorted(others, key=keep_first)[:3 if cust else 4]}
    for f in others:
        if f["key"] in wanted:
            add(f)
    assets = [f for f in facts.values() if f["predicate"] == "asset_status"]
    n_out = sum(1 for f in assets if f["current"]["raw"] == "out")
    n_in = sum(1 for f in assets if f["current"]["raw"] == "in_service")
    if assets:
        disputed = any(c["status"] == "open" for f in assets for c in f["conflicts"])
        tile = {"key": "assets", "label": "Substations & lines", "value": f"{n_out} out · {n_in} back",
                "status": "disputed" if disputed else "single", "status_text": "From field and control room",
                "since": hm(max(f["last_t"] for f in assets)), "icon": "grid", "changed": False, "previous": None}
        tiles = tiles[:3] + [tile] if len(tiles) >= 4 else tiles + [tile]
    tiles = tiles[:4]

    # ---------------------------------------------------------------- needs attention (max 4)
    items = []
    seen = set()
    parties = {p["key"]: p for p in snap["awareness"]["parties"]}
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
            good_v, what = sv(claims.get(good["id"])), label(f)
            press = all(_is_press(parties, n) for n in names)
            who, many = _people([short(n) for n in names])
            be, say = ("are", "say") if many else ("is", "says")
            numeric = any(ch.isdigit() for ch in bad_v)
            pred = f["predicate"]
            bad_raw = (claims.get(bad["id"]) or {}).get("value")
            it, its = ("They say", "They") if many else ("It says", "It")
            on = "" if pred.startswith("customers") else f"{what}: "
            real = [n for n in names if not _is_press(parties, n) and n != "Elia (corporate)"]
            ask = (f"Ask {_people([plain(n) for n in real])[0]} to use {good_v}." if real
                   else f"Use {good_v}. Elia communications may want to correct it publicly.")
            judge = ASK_WHO.get(pred) or plain(good["party"])
            other = short(good["party"])
            if "corrected" in c["reason"]:
                title = f"{who} {be} using an old number" if numeric else f"{who} {'have' if many else 'has'} old information"
                text = f"{on}{who} {say} {bad_v}. This was corrected to {good_v}." if on else f"{it} {bad_v}. This was corrected to {good_v}."
            elif "worst-case" in c["reason"]:
                title = f"{who} {be} treating a worst case as fact"
                text = f"{on}{it.lower()} {bad_v}. That was a worst case. The reported loss is {good_v}."
            elif "installed capacity" in c["reason"]:
                title = f"{who} {be} mixing up capacity and loss"
                text = f"{on}{it.lower()} {bad_v}. That is the total capacity. The loss is {good_v}."
            elif not real:
                title = f"Wrong information {'on social media' if 'Public / social media' in names else 'in the press'}"
                text = f"{on}{who} {say} {bad_v}. {other} says {good_v}."
            elif pred == "load_shedding" and bad_raw == "activated":
                title = f"{who} {say} planned power cuts have started"
                text = f"{other} says they are prepared but not started."
                ask = f"Check with {judge} before telling anyone."
            elif pred == "cyber_attribution" and bad_raw == "confirmed":
                title = f"{who} already call it a cyber attack" if many else f"{who} already calls it a cyber attack"
                text = f"That is not confirmed. Source: {other}."
                ask = f"Check with {judge} before calling it an attack."
            elif pred == "fire_count":
                title = f"{who} {'report' if many else 'reports'} {bad_v} fires"
                text = f"{other} says there is {good_v}."
                ask = f"Check with {judge} before sending or redirecting anyone."
            else:
                subj = "" if f["subject_type"] == "topic" else f["subject_label"]
                title = f"Mixed reports about {'the fire at ' if pred == 'fire_status' else ''}{subj or what.lower()}"
                text = f"{who} {say}: {bad_v}. {other} says: {good_v}."
                ask = f"Check with {judge} before using either one."
            auth = any(n in AUTHORITY_LABELS or (parties_by_label(parties, n) or {}).get("category") in AUTHORITIES for n in names)
            impact = IMPACT.get(f["predicate"], 1)
            urgency = "high" if impact >= 3 and auth else "low" if press else "medium"
            items.append({"kind": "conflict", "key": f["key"], "title": _cap(title), "text": _cap(text),
                          "meaning": MEANING.get(f["predicate"], ""), "next": ask, "urgency": urgency,
                          "t": max(x["t"] for x in cs), "at": hm(max(x["t"] for x in cs)), "party": who,
                          "cite": bad["cite"], "ref_cite": good["cite"], "score": impact + (2 if auth else -2 if press else 0)})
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
    # one calm line for everybody who may have missed an update (press is left out: nothing to act on)
    groups = []
    for key, cells in by_key.items():
        cells = sorted((c for c in cells if _rank(c) <= 2), key=lambda c: (_rank(c), -c["t"]))
        if cells:
            groups.append((-IMPACT.get(facts[key]["predicate"], 1), _rank(cells[0]), -max(c["t"] for c in cells), key, cells))
    if groups:
        groups.sort(key=lambda g: g[:3])
        _, _, _, key, cells = groups[0]
        f = facts[key]
        seen_vals = [c["value_seen"] for c in cells]
        common = max(set(seen_vals), key=seen_vals.count)
        now_v = sv(claims[f["current"]["claim"]])
        names = [c["label"] for c in cells]
        more = f" {len(groups) - 1} other update{'s' if len(groups) > 2 else ''} may also have been missed." if len(groups) > 1 else ""
        items.append({"kind": "outdated", "key": key, "title": _cap(short(names[0]) + f" and {len(set(names)) - 1} others" if len(set(names)) > 2 else _people([short(n) for n in names])[0]) + " may have missed an update",
                      "text": f"{label(f)}: {'they' if len(set(names)) > 1 else 'it'} last got {common.replace(' customers', '')}. The latest is {now_v.replace(' customers', '')}.{more}",
                      "meaning": MEANING.get(f["predicate"], ""), "next": f"Make sure {_people([plain(n) for n in names], 1 if len(set(names)) > 2 else 2)[0]} {'have' if len(set(names)) > 1 else 'has'} the latest: {now_v}.",
                      "urgency": "medium", "t": max(c["t"] for c in cells), "at": hm(max(c["t"] for c in cells)),
                      "party": names[0], "parties": names, "cite": {"event": cells[0]["via"], "at": cells[0]["at"]},
                      "score": 0})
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
                              "meaning": "An expert decided this before the newer reports came in.",
                              "next": f"Ask {a['author']} to look again.", "urgency": "medium"})
        elif a["kind"] == "verify":
            if a.get("value") and a["value"] != t["value"]:
                items.append({"kind": "review", "key": t["key"], "title": f"Changed after {a['author']} verified it",
                              "text": f"{t['label']}: verified as {a['value']} at {hm(a['t'])}, now {t['value']}.",
                              "t": asof, "at": hm(asof), "party": a["author"],
                              "meaning": "An expert decided this before the newer reports came in.",
                              "next": f"Ask {a['author']} to look again.", "urgency": "medium"})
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
    items.sort(key=lambda x: (x["kind"] != "review", x["kind"] == "outdated", -x.get("score", 0), -x["t"]))
    attention = items[:3]

    # ---------------------------------------------------------------- what changed (ticker)
    feed = []
    open_ids = {c["claim"]["id"] for f in facts.values() for c in f["conflicts"] if c["status"] == "open"}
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
                             "text": f"Updated — {what}: {sv(b)} → {sv(a)} ({short(a['party_label'])})", "cite": cite(a)})
            elif a["predicate"] in ("asset_status", "fire_status", "load_shedding", "security_event"):
                feed.append({"t": r["t"], "kind": "state", "key": a["key"],
                             "text": f"{what}: {sv(a)}", "cite": cite(a)})
        elif r["type"] == "CONFLICTS_WITH" and r["src"] not in open_ids:
            feed.append({"t": r["t"], "kind": "resolved", "key": a["key"],
                         "text": f"Solved — {short(a['party_label'])} had said {sv(a)} · {what.lower()}", "cite": cite(a)})
        elif r["type"] == "CONFLICTS_WITH":
            feed.append({"t": r["t"], "kind": "conflict", "key": a["key"],
                         "text": f"Conflict — {short(a['party_label'])} says {sv(a)} · {what.lower()} is {sv(b)}", "cite": cite(a)})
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
            "bottom_line": bottom_line(tiles, items, facts, claims), "tiles": tiles, "attention": attention, "n_attention": len(items), "n_handled": n_handled,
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
        return {"key": key, "label": "Substations & lines", "value": None, "status": "single", "explanation":
                "What the control room, regional teams or field teams last reported.", "meaning": MEANING["asset_status"],
                "list": [{"label": f["subject_label"], "value": sv(claims[f["current"]["claim"]]),
                          "at": hm(claims[f["current"]["claim"]]["t"]), "party": short(f["current"]["party"]),
                          "cite": f["current"]["cite"], "key": f["key"]} for f in assets[:14]],
                "sources": [], "history": [], "up_to_date": [], "outdated": []}
    f = snap["facts"].get(key)
    if not f or not f["current"]:
        return None
    ref = claims[f["current"]["claim"]]
    st, st_text = status_of(f, claims)
    conf = f["current"]["confidence"]
    parts = [f"Reported by {plain(ref['party_label'])} at {hm(ref['t'])}."]
    others = sorted({c["party_label"] for c in claims.values() if c["key"] == key and c.get("assertive")
                     and c["party"] != ref["party"] and c["t"] <= asof and c.get("role") in ("corroborates", "reference")
                     and c["value"] == ref["value"]})
    if others:
        parts.append(f"Confirmed by {_people([plain(o) for o in others], 4)[0]}.")
    explicit = [c for c in f["corrections"] if c["explicit"]]
    if explicit:
        last = explicit[-1]
        parts.append(f"It replaces {last['from']}, which was wrong.")
    for c in f["conflicts"]:
        if c["status"] == "open":
            parts.append(f"⚠ {_cap(plain(c['claim']['party']))} says {sv(claims.get(c['claim']['id']))}.")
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
    hist = [{"at": hm(c["ref_from_t"]), "value": sv(c), "party": short(c["party_label"]), "cite": cite(c)}
            for c in ref_chain(claims, key)]
    cells = [c for c in snap["awareness"]["cells"].values() if c["key"] == key]
    labels = {p["key"]: p["label"] for p in snap["awareness"]["parties"]}
    cells = [c for c in cells if c["party"] != "Elia"]
    up = sorted({short(labels.get(c["party"], c["party"])) for c in cells if c["status"] != "outdated"})
    old = sorted({f"{short(labels.get(c['party'], c['party']))} ({c['value_seen']})" for c in cells if c["status"] == "outdated"})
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
            "explanation": " ".join(parts), "meaning": MEANING.get(f["predicate"]), "confidence": conf, "sources": sources, "history": hist,
            "up_to_date": up, "outdated": old, "confirmed_receipt": confirmed,
            "note": "'Up to date' means the current value reached them (sent, posted or told); "
                    "only phone calls and explicit replies count as confirmed receipt."}


def hm_iso(iso: str | None) -> str:
    return iso[11:16] if iso else "--:--"


def _cap(x: str) -> str:
    return x[:1].upper() + x[1:]


def _people(names: list[str], limit: int = 2) -> tuple[str, bool]:
    """('A and B', True): a readable list of people, and whether it is plural."""
    names = list(dict.fromkeys(names))
    if len(names) > limit:
        return f"{', '.join(names[:limit])} and {len(names) - limit} more", True
    if len(names) > 1:
        return f"{', '.join(names[:-1])} and {names[-1]}", True
    return (names[0] if names else "someone"), False


def parties_by_label(parties: dict, label_: str) -> dict | None:
    return next((p for p in parties.values() if p["label"] == label_), None)


def _is_press(parties: dict, label_: str) -> bool:
    if label_.startswith("Public"):
        return True
    p = parties_by_label(parties, label_)
    return bool(p and p["type"] == "external" and (p.get("category") in PRESS or
                                                   (p.get("category") is None and label_ not in AUTHORITY_LABELS)))


def bottom_line(tiles: list[dict], items: list[dict], facts: dict, claims: dict) -> dict[str, str]:
    """The whole situation in one or two plain sentences, with what to look at first."""
    if not tiles:
        return {"level": "wait", "text": "Nothing has been reported yet."}
    said = []
    for t in tiles:
        f = facts.get(t["key"])
        if not f:
            continue
        p, v = f["predicate"], t["value"]
        about = "About " if t["status"] == "estimate" else ""
        if p.startswith("customers"):
            said.append(f"{about}{v} affected")
        elif p == "fire_status":
            state = {"Fire ongoing": "is burning", "Under control": "is under control", "Extinguished": "is out"}.get(v, v.lower())
            said.append(f"the fire at {f['subject_label']} {state}")
        elif p == "load_shedding" and (t["status"] == "disputed" or v == "ACTIVATED"):
            said.append(f"planned power cuts are {'ON' if v == 'ACTIVATED' else 'prepared but NOT started'}")
        elif p in ("pv_loss", "offshore_loss"):
            said.append(f"{v} of {'solar' if p == 'pv_loss' else 'offshore wind'} power lost")
        elif p == "cyber_attribution":
            said.append("a cyber attack is confirmed" if v == "Confirmed attack" else "a cyber attack is not confirmed")
    if not said:
        said = [f"{t['value']} ({t['label'].lower()})" for t in tiles[:1]]
    text = _cap(said[0] + (f", and {said[1]}" if len(said) > 1 else "")) + "."
    urgent = [i for i in items if i["urgency"] == "high"]
    if not items:
        return {"level": "ok", "text": text + " Everyone has the same picture."}
    lead = items[0]["title"]
    if len(items) == 1:
        return {"level": "act" if urgent else "watch", "text": f"{text} One thing to check: {_low(lead)}."}
    return {"level": "act" if urgent else "watch", "text": f"{text} {len(items)} things to check. First: {lead}."}


def _low(x: str) -> str:
    """Lower-case a sentence start, but keep names such as 'Elia' and 'National Crisis Centre'."""
    return x[:1].lower() + x[1:] if x.startswith(("Some ", "Wrong ", "Check ", "Changed ")) else x


AUTHORITIES = ("NCCN", "FOD Economie", "Cabinet", "Province", "CCB", "Fire & rescue", "Police")


AUTHORITY_LABELS = ("NCCN", "FOD Economie", "Federal Cabinet Energy", "Centre for Cybersecurity Belgium")


def _rank(c: dict) -> int:
    """Who matters most if they are out of date: authorities, then grid partners, then Elia cells, then press."""
    cat = c.get("category") or ""
    if c.get("label") == "NCCN":
        return -1                       # what the national crisis centre says goes to the whole country
    if cat in AUTHORITIES or c.get("label") in AUTHORITY_LABELS:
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
