"""What needs attention: who is using a wrong or old value, who may have missed an update, and what did not travel.

Each item says what is wrong, why it matters and what a person could check. The app itself never sends anything.
"""
from __future__ import annotations

from .gaps import corrected
from .gaps import find as find_gaps
from .names import plain, short
from .service import Service, hm
from .wording import IMPACT, MEANING, cap, label, people, ref_chain, sv

ASK_WHO = {"cyber_attribution": "the national cyber security centre (CCB)", "load_shedding": "Elia's control room (CCP)"}

GAP_KINDS = ("untold", "mismatch", "false-alarm", "wrong-place")

PRESS = ("Press", "Media")

AUTHORITIES = ("NCCN", "FOD Economie", "Cabinet", "Province", "CCB", "Fire & rescue", "Police")

AUTHORITY_LABELS = ("NCCN", "FOD Economie", "Federal Cabinet Energy", "Centre for Cybersecurity Belgium")


def needs_attention(svc: Service, sid: str, asof: int, snap: dict, facts: dict, power: dict | None) -> list[dict]:
    """Every open problem with the information itself, each with what it means and what to check. Unsorted."""
    claims = snap["claims"]
    put_right = corrected(svc, sid, asof)
    items = []
    seen = set()
    parties = {p["key"]: p for p in snap["awareness"]["parties"]}
    for f in facts.values():
        groups: dict[str, list[dict]] = {}
        for c in f["conflicts"]:
            src = claims.get(c["claim"]["id"]) or {}
            cell = snap["awareness"]["cells"].get(f"{src.get('party')}|{f['key']}")
            if put_right.get(src.get("party"), 0) > c["t"]:
                continue                   # a colleague confirmed that they corrected it
            if cell and cell["status"] in ("ack", "receipt") and cell["t"] > c["t"]:
                continue                   # they have been told the right value since
            if is_press(parties, c["claim"]["party"]) and asof - c["t"] > 60 * 60000:
                continue                   # old news: nothing left to act on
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
            press = all(is_press(parties, n) for n in names)
            who, many = people([short(n) for n in names])
            be, say = ("are", "say") if many else ("is", "says")
            numeric = any(ch.isdigit() for ch in bad_v)
            pred = f["predicate"]
            bad_raw = (claims.get(bad["id"]) or {}).get("value")
            it = "They say" if many else "It says"
            on = "" if pred.startswith("customers") else f"{what}: "
            real = [n for n in names if not is_press(parties, n) and n != "Elia (corporate)"]
            ask = (f"Ask {people([plain(n) for n in real])[0]} to use {good_v}." if real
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
            elif "not confirmed by the fire brigade" in c["reason"]:
                title = f"{'Elia told the public' if 'Elia (corporate)' in names else who + ' ' + say} the fire is out"
                text = f"The fire brigade has not confirmed it. Last report: {good_v.lower()}."
                ask = "Check with the fire brigade before anyone repeats it."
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
                title = f"{who} {'report' if many else 'reports'} {bad_v}"
                text = f"{other} says there is {good_v}."
                ask = f"Check with {judge} before sending or redirecting anyone."
            else:
                subj = "" if f["subject_type"] == "topic" else f["subject_label"]
                title = f"Mixed reports about {'the fire at ' if pred == 'fire_status' else ''}{subj or what.lower()}"
                text = f"{who} {say}: {bad_v}. {other} says: {good_v}."
                ask = f"Check with {judge} before using either one."
            auth = "not confirmed by the fire brigade" in c["reason"] or any(n in AUTHORITY_LABELS or (parties_by_label(parties, n) or {}).get("category") in AUTHORITIES for n in names)
            impact = IMPACT.get(f["predicate"], 1)
            urgency = "high" if impact >= 2 and "fire brigade" in c["reason"] else "high" if impact >= 3 and auth else "low" if press else "medium"
            items.append({"kind": "conflict", "key": f["key"], "title": cap(title), "text": cap(text),
                          "meaning": MEANING.get(f["predicate"], ""), "next": ask, "urgency": urgency,
                          "t": max(x["t"] for x in cs), "at": hm(max(x["t"] for x in cs)), "party": who,
                          "cite": bad["cite"], "ref_cite": good["cite"], "score": impact + (2 if auth else -2 if press else 0) - (3 if asof - max(x["t"] for x in cs) > 120 * 60000 else 0)})
    corrected_keys = {f["key"] for f in facts.values() if any(c["explicit"] for c in f["corrections"]) or f["conflicts"]}
    conflict_parties = {(k, p) for k, p in seen}
    by_key: dict[str, list[dict]] = {}
    for cell in snap["awareness"]["stale"]:
        p = parties.get(cell["party"])
        if cell["key"].split("|")[1:2] in (["security_event"], ["fire_status"], ["asset_status"]):
            continue                       # these move all the time: an earlier stage is not a mistake
        if p and any(c["key"] == cell["key"] and c["party"] == cell["party"] and c["value"] == claims[facts[cell["key"]]["current"]["claim"]]["value"]
                     for c in claims.values() if cell["key"] in facts):
            continue                       # they said the current value themselves
        if cell["key"] not in corrected_keys or not p or p["key"] in ("Elia",) or p["type"] not in ("external", "internal"):
            continue
        if (cell["key"], p["label"]) in conflict_parties:
            continue                       # already shown as 'uses an old figure'
        by_key.setdefault(cell["key"], []).append(dict(cell, label=p["label"], ptype=p["type"],
                                                       category=p.get("category") or ""))
    # one calm line for everybody who may have missed an update (press is left out: nothing to act on)
    groups = []
    for key, cells in by_key.items():
        eta = facts[key]["predicate"] == "restoration_eta"
        if eta and ((power and power["left"] == 0) or facts[key]["current"]["raw"] <= hm(asof)):
            continue                       # the expected time has passed: nothing left to act on
        cells = sorted((c for c in cells if rank(c) <= (1 if eta else 2)), key=lambda c: (rank(c), -c["t"]))
        if cells:
            groups.append((-IMPACT.get(facts[key]["predicate"], 1), rank(cells[0]), -max(c["t"] for c in cells), key, cells))
    if groups:
        groups.sort(key=lambda g: g[:3])
        _, _, _, key, cells = groups[0]
        f = facts[key]
        seen_vals = [c["value_seen"] for c in cells]
        common = max(set(seen_vals), key=seen_vals.count)
        now_v = sv(claims[f["current"]["claim"]])
        names = [c["label"] for c in cells]
        also = [label(facts[g[3]]).lower() for g in groups[1:]]
        more = f" The same may be true for: {', '.join(also[:2])}." if also else ""
        changed_t = claims[f["current"]["claim"]].get("ref_from_t") or 0
        for c in ref_chain(claims, key):
            if sv(c) == now_v:
                changed_t = c["ref_from_t"]
        items.append({"kind": "outdated", "key": key, "title": cap(short(names[0]) + f" and {len(set(names)) - 1} others" if len(set(names)) > 2 else people([short(n) for n in names])[0]) + " may have missed an update",
                      "text": f"{label(f)}: {'they' if len(set(names)) > 1 else 'it'} last got {common.replace(' customers', '')}. The latest is {now_v.replace(' customers', '')}.{more}",
                      "meaning": MEANING.get(f["predicate"], ""), "next": f"Make sure {people([plain(n) for n in names], 1 if len(set(names)) > 2 else 2)[0]} {'have' if len(set(names)) > 1 else 'has'} the latest: {now_v}.",
                      "urgency": "medium", "t": max(changed_t, max(c["t"] for c in cells)), "at": hm(max(changed_t, max(c["t"] for c in cells))),
                      "party": names[0], "parties": names, "cite": {"event": cells[0]["via"], "at": cells[0]["at"]},
                      "score": 0})
    # information that did not travel (somebody not told, a false alarm that was real, the wrong place ...)
    items += find_gaps(svc, sid, asof, snap)
    return items


def parties_by_label(parties: dict, label_: str) -> dict | None:
    return next((p for p in parties.values() if p["label"] == label_), None)


def is_press(parties: dict, label_: str) -> bool:
    if label_.startswith("Public"):
        return True
    p = parties_by_label(parties, label_)
    return bool(p and p["type"] == "external" and (p.get("category") in PRESS or
                                                   (p.get("category") is None and label_ not in AUTHORITY_LABELS)))


def rank(c: dict) -> int:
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
