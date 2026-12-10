"""Grid & market context as the EXERCISE sources established it, at the replay cutoff.

Starts from the selected scenario, binds the cutoff, and only uses messages, claim versions and
delivery evidence available by then. Public observations are never consulted here: a shared
geography never lets a public figure support or change an exercise fact.

Items (each with time and source):
  imports         the imports fact and its previous value (existing claim history)
  reserves        FCR / aFRR / mFRR / IGCC / reserve-sharing activations or requests stated in messages
  frequency       frequency readings stated in messages (Hz), latest and previous
  ems             EMS/SCADA status lines (exercise source label only — no live control system)
  partners        neighbouring TSOs, only when the roster or a cited exchange identifies them
"""
from __future__ import annotations

import re
from typing import Any

from datetime import datetime, timezone

from .claims import split_clauses
from .public.qh import local as bru_local
from .service import Service, hm

RES_RX = re.compile(r"\b(mFRR|aFRR|FCR|IGCC|reserve sharing|réserves?|reserves?)\b", re.I)
RES_STATE_RX = re.compile(r"\b(fully activated|activated|activé\w*|geactiveerd|requested|gevraagd|demandé\w*|"
                          r"used|ingezet|OK)\b", re.I)
HZ_RX = re.compile(r"(?<![\d.])(4\d|5\d)[.,](\d{1,3})\s?Hz", re.I)
EMS_RX = re.compile(r"\b(EMS|SCADA|AGC)\b")
TSO_WORDS = re.compile(r"\b(TenneT|RTE|Creos|Amprion|50Hertz|Elia|National Grid|Nemo)\b")


def _sentence(text: str, pos: int) -> tuple[str, int, int]:
    for a, b in split_clauses(text):
        if a <= pos < b:
            seg = text[a:b].strip()
            lead = len(text[a:b]) - len(text[a:b].lstrip())
            return seg, a + lead, a + lead + len(seg)
    return text[:200], 0, min(len(text), 200)


def _cite(m: dict, a: int, b: int, span: str) -> dict:
    return {"event": m["id"], "source": m["source"], "channel": m.get("channel"), "file": m.get("file"),
            "at": m.get("at"), "author": m.get("author_person") or m.get("party_label"), "party": m.get("party_label"),
            "span": span, "span_start": a, "span_end": b}


# the weather as the weather service (KMI/IRM) told Elia in the exercise, quoted word for word
KMI_RX = re.compile(r"\b(KMI|IRM)\b")
HAZARD_RX = re.compile(r"\b(gusts?|km/h|windstoten|code (orange|red|yellow|oranje|rood|geel)|freezing rain|ijzel|pluie verglaçante|snow|sneeuw|"
                       r"neige|icing|refreezing|temperatures?)\b", re.I)


def exercise_weather(msgs: list[dict]) -> dict | None:
    """The latest weather statement from the weather service, or None. A request for an update is not a statement."""
    last = None
    for m in msgs:
        text = m.get("text") or ""
        own = "KMI" in (m.get("party_label") or "")
        hit = next((h for h in HAZARD_RX.finditer(text) if own or KMI_RX.search(_sentence(text, h.start())[0])), None)
        if not hit or re.match(r"\s*(ask|vraag|demander)\b", text, re.I):
            continue
        if last and last["own"] and not own:
            continue                      # what the weather service said itself beats somebody repeating it
        a = 0 if own else _sentence(text, hit.start())[1]
        line = text[a:a + 200].split("\n")[0]
        span = re.sub(r"^KMI( update)?:\s*", "", line).strip()
        last = {"kind": "weather", "label": "Weather (weather service)", "value": span[:1].upper() + span[1:], "t": m["t"], "at": hm(m["t"]),
                "party": m.get("party_label"), "cite": _cite(m, a, a + len(line), line), "own": own}
    return last


def exercise_context(svc: Service, sid: str, asof: int) -> dict[str, Any]:
    msgs = svc.store.messages_upto(sid, asof)
    snap = svc.snapshot(sid, asof)
    items: list[dict] = []

    # imports: the existing claim history (versions known by the cutoff)
    for f in snap["facts"].values():
        if f["predicate"] == "imports" and f["current"]:
            prev = next((v["value"] for v in reversed(f["versions"]) if v["value"] != f["current"]["value"]), None)
            items.append({"kind": "imports", "label": "Imports (exercise)", "value": f["current"]["value"],
                          "previous": prev, "t": snap["claims"][f["current"]["claim"]]["t"],
                          "at": hm(snap["claims"][f["current"]["claim"]]["t"]), "party": f["current"]["party"],
                          "cite": f["current"]["cite"], "status": f["status"]})

    freq, reserves, ems = [], {}, None
    for m in msgs:
        text = m.get("text") or ""
        for hz in HZ_RX.finditer(text):
            v = float(f"{hz.group(1)}.{hz.group(2)}")
            span, a, b = _sentence(text, hz.start())
            freq.append({"value": v, "t": m["t"], "at": hm(m["t"]), "party": m.get("party_label"),
                         "cite": _cite(m, a, b, span)})
        for r in RES_RX.finditer(text):
            span, a, b = _sentence(text, r.start())
            st = RES_STATE_RX.search(span)
            if not st or "?" in span:
                continue
            prod = r.group(1)
            prod = {"réserve": "reserves", "réserves": "reserves", "reserve": "reserves"}.get(prod.lower(), prod)
            state = "requested" if re.search(r"request|gevraagd|demand", st.group(1), re.I) else "activated"
            reserves[prod] = {"product": prod, "state": state, "t": m["t"], "at": hm(m["t"]),
                              "party": m.get("party_label"), "cite": _cite(m, a, b, span)}
        e = EMS_RX.search(text)
        if e:
            span, a, b = _sentence(text, e.start())
            ems = {"t": m["t"], "at": hm(m["t"]), "text": span, "party": m.get("party_label"),
                   "cite": _cite(m, a, b, span)}
    if freq:
        last = freq[-1]
        prev = next((x for x in reversed(freq[:-1]) if x["value"] != last["value"]), None)
        items.append({"kind": "frequency", "label": "Frequency (stated in exercise messages)",
                      "value": f"{last['value']:.2f} Hz", "previous": f"{prev['value']:.2f} Hz" if prev else None,
                      "t": last["t"], "at": last["at"], "party": last["party"], "cite": last["cite"],
                      "note": "As written in a message at that time; 50 Hz is nominal."})
    for r in sorted(reserves.values(), key=lambda r: r["t"]):
        items.append({"kind": "reserve", "label": f"{r['product']}", "value": r["state"], "t": r["t"], "at": r["at"], "party": r["party"], "cite": r["cite"]})
    if ems:
        items.append({"kind": "ems", "label": "EMS / SCADA (exercise source)", "value": ems["text"][:120],
                      "t": ems["t"], "at": ems["at"], "party": ems["party"], "cite": ems["cite"]})

    weather = exercise_weather(msgs)
    if weather:
        items.append(weather)

    # neighbouring TSOs: only when the roster (category) and a cited exchange identify them
    tso = {r["p"]["key"]: r["p"]["label"] for r in svc.store.run(
        "MATCH (p:Party {scenario:$s}) WHERE p.category = 'Neighbouring TSO' RETURN p {.key, .label} AS p", s=sid)}
    latest_by: dict[str, dict] = {}

    def note(party: str, m: dict, direction: str) -> None:
        if party in latest_by and latest_by[party]["t"] >= m["t"]:
            return
        span = (m.get("text") or "")[:220]
        latest_by[party] = {"party": party, "t": m["t"], "at": hm(m["t"]), "direction": direction, "text": span,
                            "cite": _cite(m, 0, len(span), span)}
    for m in msgs:
        if m.get("party") in tso:
            note(tso[m["party"]], m, "from partner")
    for r in svc.store.run(
            """MATCH (m:Message {scenario:$s})-[d:DELIVERED_TO]->(p:Party {scenario:$s})
               WHERE m.t <= $asof AND p.category = 'Neighbouring TSO'
               RETURN p.label AS party, d.evidence AS evidence,
                      m {.id, .t, .at, .text, .source, .channel, .party_label, .author_person, .file} AS m
               ORDER BY m.t""", s=sid, asof=asof):
        note(r["party"], r["m"], f"to partner ({r['evidence']})")
    partners = list(latest_by.values())

    items.sort(key=lambda x: x["t"])
    latest = max((i for i in items if i["kind"] != "weather"), key=lambda x: x["t"], default=None)
    summary = None
    if latest:
        change = f" (was {latest['previous']})" if latest.get("previous") else ""
        summary = {"text": f"{latest['label']}: {latest['value']}{change}", "at": latest["at"],
                   "freshness_min": int((asof - latest["t"]) / 60000)}
    clock = bru_local(datetime.fromtimestamp(asof / 1000, tz=timezone.utc))
    return {"weather": {k: weather[k] for k in ("value", "at", "t", "cite")} if weather else None,
            "mode": "exercise", "scenario": sid, "clock": clock, "summary": summary, "items": items[::-1],
            "partners": sorted(partners, key=lambda p: -p["t"]),
            "note": "What the exercise sources established by the replay time. Public data is never used here."}


def handover_paragraph(svc: Service, sid: str, asof: int, since: int) -> list[str]:
    """'Context at handover' lines for the handover / report (exercise only)."""
    ctx = exercise_context(svc, sid, asof)
    snap = svc.snapshot(sid, asof)
    lines = []
    changed = [i for i in ctx["items"] if i["t"] > since]
    if changed:
        lines.append("Changed since the last brief: " + "; ".join(
            f"{i['label']} {i['value']}" + (f" (was {i['previous']})" if i.get("previous") else "") + f" at {i['at']}"
            for i in changed[:4]) + ".")
    elif ctx["items"]:
        lines.append("No change in grid & market context since the last brief.")
    disputed = [c for f in snap["facts"].values() if f["predicate"] in ("imports", "load_shedding", "pv_loss",
                                                                       "offshore_loss", "load_loss")
                for c in f["conflicts"] if c["status"] == "open"]
    if disputed:
        lines.append("Still disputed: " + "; ".join(f"{c['predicate_label']} — {c['claim']['party']} says "
                                                    f"{c['claim']['value']}" for c in disputed[:3]) + ".")
    if ctx["partners"]:
        lines.append("Neighbouring operators on record: " + "; ".join(
            f"{p['party']} ({p['direction']}, {p['at']})" for p in ctx["partners"][:4]) + ".")
    if not lines:
        lines.append("No grid & market context in the exercise sources up to this time.")
    times = sorted({i["at"] for i in ctx["items"][:6]})
    if times:
        lines.append("Source times: " + ", ".join(times) + " (exercise clock).")
    return lines
