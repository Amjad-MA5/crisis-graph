"""Information that did not travel: things the message traffic itself gives away.

Five generic checks, all rule-based, all "as of" the replay clock, each with the exact message behind it:

  untold      somebody noted that a party must be told ("inform the fire brigade", "Sibelga nog te verwittigen")
              and nothing since shows that it happened
  mismatch    a colleague points out two versions ("which one?", "still says", "4h??")
  false-alarm an alarm was called false, and then something did happen at that same place
  wrong-place a report names one place, but the line it mentions runs to another with almost the same name
  old-board   a status board (EECOMM, notes) still shows a state that was already overtaken

They say "may": the messages can show that somebody was told, never that nobody was. Nothing is sent.
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from .claims import normalise_spoken
from .exercise_context import _cite, _sentence
from .names import plain
from .service import Service, hm

MIN = 60000
INTERNAL_SOURCES = ("logging", "teams", "jabber", "whatsapp", "call", "transcript", "notes", "eecomm", "email", "sms")
SAFETY = ("Fire & rescue", "Police", "Hospital")

# words for groups of people, next to the organisation names that come from the roster
GROUPS = [
    ("Fire & rescue", "The fire brigade", r"fire brigade|fire service|firefighters?|brandweer|OVD|pompiers?"),
    ("Police", "The police", r"police|politie|wegpolitie"),
    ("DSO", "The local grid companies", r"DSOs|DNBs|GRDs"),
    ("Hospital", "The hospitals", r"hospitals?|ziekenhui\w+|hôpita\w+"),
]
MEANS = {
    "Fire & rescue": "People on site could get hurt.", "Police": "People on site could get hurt.", "Hospital": "Patients depend on it.",
    "Rail": "Trains may stand still for nothing.", "Transport": "Passengers may be stuck for nothing.",
    "DSO": "Homes and towns plan on what they were told.", "Grid user": "A large site may be taking a risk it does not need to take.",
    "Neighbouring TSO": "The neighbour may act on an old situation.",
}
NAME_SKIP = {"centre", "center", "zone", "de", "du", "secours", "vlaams", "west", "zennedal", "energy", "steel", "dispatch", "police", "federale",
             "the", "for", "fod", "federal", "cabinet", "gouverneur", "politiezone", "brandweer", "brandweerzone", "belgium", "elia"}

_TOLD = r"(informed|notified|told|warned|verwittigd|geïnformeerd|ingelicht|gebeld|gemeld|informée?s?|prévenue?s?|avertie?s?|aware|op de hoogte)"
_TELL = r"(inform|notify|tell|warn|alert|call|brief)"
_TELL_AFTER = r"(to be (informed|notified|told|warned)|to inform|to notify|informeren|verwittigen|inlichten|bellen|à prévenir|à informer|à avertir)"
LATE_RX = re.compile(r"\b(debrief\w*|débriefing|lessons?|te laat|too late|informed late|tardivement|from now on|voortaan|désormais|\d+ min\w* (later|te laat|late))\b", re.I)
MISMATCH_RX = re.compile(r"\bstill (thinks?|says?|uses?|shows?|mentions?|states?|lists?|have \d|has \d)\b|\bdenkt nog\b|\bzegt nog\b|\bwhich one\b|\bwhich is right\b|"
                         r"\bwelke klopt\b|\b(laquelle|lequel)\b|\bstill correct\b|\bop basis van\b.{0,30}\d|\bbecause\b.{0,12}\bElia said\b", re.I)
DOUBT_RX = re.compile(r"\d[\d.,]*\s?(h|u|min|MW|GW|km|%|heures?|uur|hours?)?\s*\?\?", re.I)
PARTIAL_RX = re.compile(r"\b(busbar|jdb|jeu de barres|rail \d|attempt failed|mislukt)\b", re.I)
FALSE_RX = re.compile(r"\b(false alarm|vals alarm|fausse alerte)\b", re.I)


@lru_cache(maxsize=1)
def _grid():
    from .config import settings
    from .grid import Grid
    return Grid.load(settings().data_dir / "grid")


def _targets(svc: Service, sid: str) -> list[dict]:
    """Who could need telling: every outside organisation of this scenario, plus the group words."""
    out = []
    for r in svc.store.run("MATCH (p:Party {scenario:$s}) WHERE p.type = 'external' RETURN p.key AS key, p.label AS label, p.category AS cat", s=sid):
        if r["cat"] in ("Press", "KMI", "Fire & rescue", "Police", "Hospital") or (r["cat"] is None and r["label"] != "NCCN"):
            continue                      # the press is not told by these rules; brigades and police are covered by the group words
        words = [w for w in re.findall(r"[A-ZÀ-Ý][\w-]{2,}", r["label"] or "") if w.lower() not in NAME_SKIP]
        if words:
            alias = r"|CCB" if r["cat"] == "CCB" else r"|FOD" if r["cat"] == "FOD Economie" else ""
            out.append({"name": plain(r["label"]), "cat": r["cat"] or "", "keys": {r["key"]}, "rx": re.compile(rf"\b({re.escape(words[0])}{alias})\b")})
    for cat, name, words in GROUPS:
        keys = {r["key"] for r in svc.store.run("MATCH (p:Party {scenario:$s}) WHERE p.category = $c RETURN p.key AS key", s=sid, c=cat)}
        out.insert(0, {"name": name, "cat": cat, "keys": keys, "rx": re.compile(rf"\b({words})\b", re.I), "group": True})
    return out


def _needs(sent: str, rx: re.Pattern) -> bool:
    """Does this sentence say that the target still has to be told?"""
    return not LATE_RX.search(sent) and any(_needs_at(sent, m) for m in rx.finditer(sent))


def _needs_at(sent: str, m: re.Match) -> bool:
    before, after = sent[:m.start()], sent[m.end():]
    if re.match(rf"[^.:;]{{0,22}}\b(nog niet|not yet|pas encore|still not)\b.{{0,18}}\b{_TOLD}", after, re.I) or re.match(r"\s+still (thinks?|believes?)\b", after, re.I):
        return True
    if re.match(rf"[^.:;]{{0,32}}?\b{_TELL_AFTER}\b", after, re.I) and not re.match(rf"[^.:;]{{0,30}}\b{_TOLD}\b", after, re.I):
        return True
    if re.match(r"[^.:;]{0,20}\bto be (informed|notified|told|warned)\b", after, re.I):
        return True
    if re.match(r"[^.:;]{0,20}\b(nog )?te (verwittigen|informeren|bellen)\b", after, re.I):
        return True
    lead = before[-34:]
    if re.search(rf"(?:^|\b(?:to|please|must|should|-|:|anything to)\s*|[.:;-]\s*){_TELL}\s+(?:[\w+/]+\s+){{0,3}}$", lead, re.I) and not re.search(r"\b(asks?|wants?|vraagt)\b", lead, re.I):
        return True
    if re.search(r"\b(informer|prévenir|avertir)\s+(?:[\w'/]+\s+){0,2}$", lead, re.I):
        return True
    return bool(re.search(r"\b(wie (belt|informeert|verwittigt)|who (calls|informs|tells))\s+(de |het |the |la |les )?$", lead, re.I))


def _done(sent: str, rx: re.Pattern) -> bool:
    """Does this sentence say that the target has been told?"""
    return any(_done_at(sent, m) for m in rx.finditer(sent))


def _done_at(sent: str, m: re.Match) -> bool:
    before, after = sent[:m.start()], sent[m.end():]
    x = re.match(rf"(?P<gap>[^.:;]{{0,40}}?)\b{_TOLD}\b", after, re.I)
    if x and not re.search(r"\b(not|niet|pas|te|to be|nog)\b", x.group("gap").replace("only now", ""), re.I):
        return True
    if re.search(r"\b(wie|who)\s+\w+\s+(de |het |the |la |les )?$", before, re.I):
        return False                      # "who calls the fire brigade?" is a question, not a call
    return bool(re.search(rf"\b(belt|belde|gebeld|calls|called|phoned|informed|notified|told)\s+(?:the |met )?$", before, re.I))


@lru_cache(maxsize=4096)
def _sentences(text: str) -> list[tuple[str, int, int]]:
    out, i = [], 0
    while i < len(text):
        s, a, b = _sentence(text, i)
        if b <= i:
            break
        out.append((s, a, b))
        i = b + 1
        while i < len(text) and text[i].isspace():
            i += 1
    return out or [(text[:200], 0, min(200, len(text)))]


def _topic(text: str) -> set[str]:
    """What a note is about: circuit numbers, 'N-0', hours and the like."""
    return {x.upper() for x in re.findall(r"\b\d{2,3}\.\d{2,4}\b|\bN-\d\b|\b\d{1,2}[:hu]\d{2}\b", text)}


def _untold(msgs: list[dict], reached: dict[str, dict[str, str]], targets: list[dict], asof: int) -> list[dict]:
    items = []
    for tg in targets:
        need: dict | None = None           # the first open note, and the latest wording of it
        last_done = -10 ** 15
        done_about: set[str] = set()       # what they were told, to recognise a note written down late
        for m in msgs:
            if m["source"] not in INTERNAL_SOURCES or m.get("party_label") == "logging workbook":
                continue
            internal = not (m.get("party") in tg["keys"])
            hit_need = hit_done = None
            for s, a, b in _sentences(m["text"] or ""):
                if not tg["rx"].search(s):
                    continue
                if _done(s, tg["rx"]):
                    hit_done = (s, a, b)
                elif internal and _needs(s, tg["rx"]):
                    hit_need = (s, a, b)
            # a direct call to them is the strongest sign that they know
            if any(reached.get(m["id"], {}).get(k) == "receipt" for k in tg["keys"]) and m["source"] == "call" and need and m["t"] > need["t"]:
                hit_done = hit_done or ("", 0, 0)
            if hit_done:
                last_done, need = m["t"], None
                done_about = _topic(m["text"] or "")
            elif hit_need:
                if m["t"] - last_done <= 12 * MIN or (tg["cat"] not in SAFETY and m["t"] - last_done <= 60 * MIN and done_about & _topic(hit_need[0])):
                    continue                # they were told just before: the note is only being written down now
                if need is None:
                    need = {"t": m["t"], "m": m, "s": hit_need}
                else:
                    need["m"], need["s"] = m, hit_need
        if need is None or asof - need["t"] > 90 * MIN:
            continue
        safety = tg["cat"] in SAFETY
        if asof - need["t"] < (0 if safety else 4) * MIN:
            continue                        # give people a moment: stay quiet
        m, (s, a, b) = need["m"], need["s"]
        quote = re.sub(r"^(\S+ \| )?Action:\s*", "", s).strip()
        quote = quote if len(quote) <= 110 else quote[:107].rstrip() + "…"
        name = tg["name"][:1].upper() + tg["name"][1:]
        low = name[:1].lower() + name[1:] if tg.get("group") else tg["name"]
        items.append({"kind": "untold", "key": f"gap|untold|{name}", "title": f"{name} may not have been told",
                      "text": f"At {hm(m['t'])} a colleague noted: “{quote}” There is no sign yet that it was done.",
                      "meaning": MEANS.get(tg["cat"], "They may act on old information."), "next": f"Call {low} and make sure they know.",
                      "urgency": "high" if safety else "medium", "t": need["t"], "at": hm(need["t"]), "party": name, "cite": _cite(m, a, b, s),
                      "score": 9 if safety else 4.5, "topic": need["m"]["id"]})
    # 'the fire brigade' and the named brigade are the same people: keep one
    seen, out = set(), []
    for it in sorted(items, key=lambda i: -i["score"]):
        if it["topic"] not in seen:
            seen.add(it["topic"])
            out.append(it)
    return out


def _mismatch(msgs: list[dict], asof: int) -> list[dict]:
    out = []
    for m in msgs:
        if asof - m["t"] > 25 * MIN or m["source"] not in INTERNAL_SOURCES or m.get("party_label") == "logging workbook":
            continue
        for s, a, b in _sentences(m["text"] or ""):
            if LATE_RX.search(s) or not (MISMATCH_RX.search(s) or DOUBT_RX.search(s)):
                continue
            full = (m["text"] or "").replace("\n", " ").strip()
            quote = full if len(full) <= 150 else s[:150]
            out.append({"kind": "mismatch", "key": f"gap|mismatch|{m['id']}", "title": "A colleague sees two versions",
                        "text": f"{m.get('author_person') or m.get('party_label') or 'A colleague'}, {hm(m['t'])}: “{quote}”",
                        "meaning": "Until it is settled, people may act on either one.", "next": "Find out which one is right, and tell everyone.",
                        "urgency": "medium", "t": m["t"], "at": hm(m["t"]), "party": m.get("party_label") or "", "cite": _cite(m, a, b, s), "score": 1.5})
            break
    return out[-2:]


def _places(text: str) -> tuple[set[str], set[str]]:
    sites, circuits = set(), set()
    for x in _grid().find_mentions(text):
        (circuits if x.kind == "circuit" else sites).update(x.ids)
    return sites, circuits


def _false_alarm(msgs: list[dict], asof: int) -> list[dict]:
    out = []
    for i, m in enumerate(msgs):
        fa = FALSE_RX.search(m["text"] or "")
        if not fa or m["source"] in ("social", "press", "eecomm") or asof - m["t"] > 90 * MIN:
            continue
        sites, _ = _places(m["text"])
        names = {_site_name(x) for x in sites}
        base = {n.split("-")[0] for n in names if n}
        if not base:
            continue
        for n in msgs[i + 1:]:
            if not 0 < n["t"] - m["t"] <= 45 * MIN or n["source"] in ("social", "press"):
                continue
            if any(re.search(rf"\b{re.escape(x)}", n["text"] or "") for x in base) and \
                    re.search(r"\b(uit|tripped|lost|spanningsloos|déclench\w*|intrusion|inbraak|doorgeknipt|cut)\b", n["text"] or "", re.I) \
                    and not FALSE_RX.search(n["text"] or ""):
                place = sorted(names, key=len)[-1]
                s, a, b = _sentence(m["text"], fa.start())
                out.append({"kind": "false-alarm", "key": f"gap|false|{place.split('-')[0]}", "title": f"The “false alarm” at {place} may be real",
                            "text": f"{m.get('party_label')} called it false at {hm(m['t'])}. At {hm(n['t'])} something did go wrong there.",
                            "meaning": "Whoever relied on the first message may have lowered their guard.", "next": "Treat the alarm as real until someone has looked on site.",
                            "urgency": "high", "t": n["t"], "at": hm(n["t"]), "party": m.get("party_label") or "", "cite": _cite(m, a, b, s), "score": 6})
                break
    uniq = {}
    for it in out:
        uniq.setdefault(it["key"], it)
    return list(uniq.values())


def _site_name(site_id: str) -> str:
    st = _grid().stations.get(site_id)
    return st.name if st else ""


def _circuit_ends(circuit_id: str) -> list[str]:
    return sorted({_site_name(s) for c in _grid().circuits if c.circuit_id == circuit_id for s in (c.from_site, c.to_site) if s})


def _wrong_place(svc: Service, snap: dict, msgs: list[dict], asof: int) -> list[dict]:
    """'Shots at Seraing, 220.47 tripped': but 220.47 runs to Seraing-Zoning."""
    out = []
    by_id = {m["id"]: m for m in msgs}
    for c in snap["claims"].values():
        if c["predicate"] not in ("security_event", "fire_status") or c["subject_type"] != "site" or asof - c["t"] > 75 * MIN:
            continue
        m = by_id.get(c["event_id"])
        if not m:
            continue
        text = normalise_spoken(m["text"] or "") if m["source"] == "transcript" else m["text"] or ""
        _, circuits = _places(text)
        place = c["subject_label"]
        base = place.split("-")[0]
        for cid in circuits:
            ends = _circuit_ends(cid)
            twins = [e for e in ends if e != place and e.split("-")[0] == base]
            if twins and place not in ends:
                twin = twins[0]
                # settled as soon as somebody names the right place next to the incident
                if any(n["t"] > m["t"] and re.search(rf"\b{re.escape(twin)}\b", n["text"] or "", re.I) and
                       re.search(r"\b(found|trouvés?|gevonden|pas|not|niet|redirig\w*)\b", n["text"] or "", re.I) for n in msgs):
                    continue
                out.append({"kind": "wrong-place", "key": f"gap|place|{place}", "title": f"The place may be wrong: {place} or {twin}",
                            "text": f"The message says {place}, but the line it names ({cid}) runs to {twin}. They are two different places.",
                            "meaning": "Police, fire brigade or crews could be sent to the wrong one.", "next": f"Confirm the exact place before anyone goes there.",
                            "urgency": "high", "t": m["t"], "at": hm(m["t"]), "party": c["party_label"],
                            "cite": _cite(m, 0, min(len(m["text"]), 160), (m["text"] or "")[:160]), "score": 7})
    uniq = {}
    for it in out:
        uniq.setdefault(it["key"], it)
    return list(uniq.values())


def _old_board(snap: dict, msgs: list[dict], asof: int) -> list[dict]:
    from .simple import sv
    out = {}
    by_id = {m["id"]: m for m in msgs}
    for c in snap["claims"].values():
        if c.get("source") not in ("eecomm", "notes") or c["predicate"] != "asset_status" or asof - c["t"] > 30 * MIN:
            continue
        f = snap["facts"].get(c["key"])
        if not f or not f["current"] or f["current"]["claim"] == c["id"]:
            continue
        if PARTIAL_RX.search(c.get("span") or ""):
            continue                      # part of a site, or a line that tells the whole story (failed, then back)
        cur = snap["claims"][f["current"]["claim"]]
        if cur["value"] == c["value"] or cur["t"] > c["t"]:
            continue                      # right at the time, or overtaken only later
        m = by_id.get(c["event_id"])
        out[c["key"]] = {"kind": "old-board", "key": c["key"], "title": f"The status board is wrong about {c['subject_label']}",
                         "text": f"The {hm(c['t'])} overview says “{sv(c)}”. The latest report says “{sv(cur)}” (since {hm(cur['t'])}).",
                         "meaning": "Crews on site rely on it.", "next": "Correct the overview, and confirm with the control room.",
                         "urgency": "medium", "t": c["t"], "at": hm(c["t"]), "party": c["party_label"],
                         "cite": _cite(m, 0, min(len(m["text"]), 160), c.get("span") or "") if m else None, "score": 3.5}
    return list(out.values())


def corrected(svc: Service, sid: str, asof: int) -> dict[str, int]:
    """When a colleague last reported that a party put its own figure right ('NCCN corrected the figure in its 14:15 report')."""
    out: dict[str, int] = {}
    targets = _targets(svc, sid)
    for m in svc.store.messages_upto(sid, asof):
        for tg in targets:
            x = tg["rx"].search(m["text"] or "") if m["source"] in INTERNAL_SOURCES else None
            if x and re.match(r"\s{0,2}(has |have |a |heeft )?(corrected|rectified|gecorrigeerd|corrigé)\b", (m["text"] or "")[x.end():], re.I):
                for k in tg["keys"]:
                    out[k] = m["t"]
    return out


def about(svc: Service, sid: str, asof: int, question: str) -> list[dict]:
    """Open 'not told' warnings about the people named in a question ('Does the fire brigade know?')."""
    rx = [t["rx"] for t in _targets(svc, sid) if t["rx"].search(question)]
    return [i for i in find(svc, sid, asof) if i["kind"] == "untold" and any(r.search(i["party"]) for r in rx)] if rx else []


def find(svc: Service, sid: str, asof: int, snap: dict | None = None) -> list[dict[str, Any]]:
    snap = snap or svc.snapshot(sid, asof)
    msgs = svc.store.messages_upto(sid, asof)
    reached: dict[str, dict[str, str]] = {}
    for r in svc.store.run("""MATCH (m:Message {scenario:$s})-[d:DELIVERED_TO]->(p:Party) WHERE m.t <= $a AND m.source = 'call'
                              RETURN m.id AS id, p.key AS key, d.evidence AS e""", s=sid, a=asof):
        reached.setdefault(r["id"], {})[r["key"]] = r["e"]
    targets = _targets(svc, sid)
    untold = _untold(msgs, reached, targets, asof)
    names = [t["rx"] for t in targets if any(i["party"].lower() == t["name"].lower() for i in untold)]
    mism = [i for i in _mismatch(msgs, asof) if not any(rx.search(i["text"]) for rx in names)]
    return untold + _wrong_place(svc, snap, msgs, asof) + _false_alarm(msgs, asof) + _old_board(snap, msgs, asof) + mism
