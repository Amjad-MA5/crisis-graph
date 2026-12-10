"""As-of views over the Neo4j graph. Read-only, informational, scenario-scoped.

Every function takes a scenario id and an as-of time (epoch ms). Data comes from Cypher
queries that filter t <= as_of; the derivations here (current value, confidence, team
awareness, priority) only use what those queries return, so nothing from the future leaks in.
None of these functions sends anything anywhere or recommends an operational action.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo

from .analysis import t_ms
from .claims import PREDICATES, VALUE_LABELS
from .config import settings
from .store import Store

TZ = ZoneInfo("Europe/Brussels")
WEIGHTS = {"role": 35, "evidence": 25, "freshness": 20, "corroboration": 20}
INSUFFICIENT = {"en": "Insufficient evidence: the messages so far do not say.",
                "nl": "Onvoldoende bewijs: de berichten zeggen dit voorlopig niet.",
                "fr": "Preuves insuffisantes : les messages reçus jusqu'ici ne le disent pas."}


def local(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).astimezone(TZ).isoformat(timespec="minutes")


def hm(ms: int | None) -> str:
    return local(ms)[11:16] if ms else "--:--"


def fmt(c: dict) -> str:
    unit, n = c.get("unit"), c.get("value_num")
    if unit == "MW" and n is not None:
        return f"{n / 1000:.1f} GW" if n >= 1000 else f"{int(n)} MW"
    if unit == "customers" and n is not None:
        lo, hi = c.get("value_low"), c.get("value_high")
        if lo and hi and lo != hi:
            return f"{int(lo):,}–{int(hi):,} customers"
        return f"{int(n):,} customers"
    if unit == "count" and n is not None:
        return f"{int(n)}"
    return VALUE_LABELS.get((c.get("predicate"), c.get("value"))) or VALUE_LABELS.get(c.get("value"), c.get("value"))


def same(a: dict, b: dict) -> bool:
    if a.get("value_num") is not None and b.get("value_num") is not None:
        lo1, hi1 = a.get("value_low") or a["value_num"], a.get("value_high") or a["value_num"]
        lo2, hi2 = b.get("value_low") or b["value_num"], b.get("value_high") or b["value_num"]
        if lo1 <= hi2 and lo2 <= hi1:
            return True
        return abs(a["value_num"] - b["value_num"]) <= 0.1 * max(abs(a["value_num"]), abs(b["value_num"]), 1)
    return a.get("value") == b.get("value")


def cite(c: dict) -> dict:
    loc = c.get("locator")
    try:
        loc = json.loads(loc) if isinstance(loc, str) else loc
    except ValueError:
        pass
    return {"event": c["event_id"], "source": c.get("source"), "channel": c.get("channel"), "file": c.get("file"),
            "locator": loc, "at": c.get("reported_at"), "author": c.get("author") or c.get("party_label"),
            "party": c.get("party_label"), "span": c.get("span"), "span_start": c.get("span_start"),
            "span_end": c.get("span_end")}


class Service:
    def __init__(self, store: Store | None = None):
        self.store = store or Store(settings())
        self._scen: dict[str, dict] = {}

    # ------------------------------------------------------------------ scenarios
    def scenarios(self) -> list[dict]:
        out = []
        for r in self.store.scenarios():
            s = r["s"]
            s["counts"] = json.loads(s.get("counts") or "{}")
            self._scen[s["id"]] = s
            out.append(s)
        return out

    def scenario(self, sid: str) -> dict:
        if sid not in self._scen:
            self.scenarios()
        if sid not in self._scen:
            raise KeyError(sid)
        return self._scen[sid]

    def clamp(self, sid: str, asof: int | None) -> int:
        s = self.scenario(sid)
        if asof is None:
            return s["end_t"]
        return int(asof)

    # ------------------------------------------------------------------ snapshot
    @lru_cache(maxsize=256)
    def snapshot(self, sid: str, asof: int) -> dict[str, Any]:
        claims = {c["id"]: c for c in self.store.claims(sid, asof)}
        rels = self.store.relations(sid, asof)
        incoming = defaultdict(list)
        outgoing = defaultdict(list)
        for r in rels:
            outgoing[r["src"]].append(r)
            incoming[r["dst"]].append(r)
        by_key = defaultdict(list)
        for c in claims.values():
            by_key[c["key"]].append(c)
        for cs in by_key.values():
            cs.sort(key=lambda c: c["t"])
        open_conf = [r for r in rels if r["type"] == "CONFLICTS_WITH" and r["resolved_t"] is None]
        facts = {}
        for key, cs in by_key.items():
            facts[key] = self._fact(key, cs, claims, outgoing, incoming, asof)
        aw = self._awareness(sid, asof, facts, claims)
        snap = {"claims": claims, "relations": rels, "out": outgoing, "in": incoming, "facts": facts,
                "open_conflicts": open_conf, "awareness": aw}
        snap["incidents"] = self._incidents(sid, asof, snap)
        return snap

    def _ref(self, cs: list[dict], asof: int) -> dict | None:
        cur = [c for c in cs if c.get("ref_from_t") is not None and c["ref_from_t"] <= asof
               and (c.get("ref_until_t") is None or c["ref_until_t"] > asof)]
        return cur[-1] if cur else None

    def confidence(self, c: dict, asof: int, cs: list[dict], superseded: bool) -> dict:
        meta = PREDICATES[c["predicate"]]
        age_min = max(0.0, (asof - c["t"]) / 60000)
        th = meta["fresh_min"]
        fresh = 0.0 if superseded else (1.0 if age_min <= th else max(0.0, 1 - (age_min - th) / (3 * th)))
        parties = {x["party"] for x in cs if x["id"] != c["id"] and x["t"] <= asof and x.get("assertive")
                   and x["party"] != c["party"] and same(x, c) and "copy-of-earlier-version" not in (x.get("qualifiers") or [])}
        n = len(parties)
        corr = 0.0 if n == 0 else 0.5 if n == 1 else 0.8 if n == 2 else 1.0
        comp = {"role": c.get("authority") or 0, "evidence": c.get("directness") or 0, "freshness": fresh,
                "corroboration": corr}
        score = round(sum(WEIGHTS[k] * v for k, v in comp.items()))
        missing = []
        if (c.get("party") or "").startswith(("unresolved:", "unknown")):
            missing.append("sender not resolved in roster")
        if n == 0:
            missing.append("no independent corroboration yet")
        if fresh < 0.5 and not superseded:
            missing.append(f"no update for {int(age_min)} min (freshness threshold {th} min)")
        if c.get("extraction_confidence", 1) < 0.7:
            missing.append("extraction uncertain (inferred or ambiguous subject)")
        return {"score": score, "components": {k: {"value": round(v, 2), "weight": WEIGHTS[k],
                                                   "points": round(WEIGHTS[k] * v, 1)} for k, v in comp.items()},
                "independent_sources": n, "age_min": round(age_min), "missing": missing,
                "note": "Heuristic score from source role, evidence, freshness and corroboration. Not a probability."}

    def _fact(self, key, cs, claims, outgoing, incoming, asof) -> dict:
        c0 = cs[0]
        ref = self._ref(cs, asof)
        versions = []
        for c in cs:
            if not c.get("assertive") or c.get("modality") in ("worst-case", "forecast", "planned", "requested") \
                    and c["predicate"] != "restoration_eta":
                continue
            if not versions or not same(versions[-1]["claim"], c):
                versions.append({"value": fmt(c), "first_t": c["t"], "at": local(c["t"]), "claim": c})
        special = [{"value": fmt(c), "modality": c["modality"], "at": local(c["t"]), "party": c["party_label"],
                    "cite": cite(c)} for c in cs if c.get("modality") in ("worst-case", "forecast", "planned")
                   and c["predicate"] != "restoration_eta" and c.get("assertive")]
        conflicts = []
        for c in cs:
            for r in outgoing.get(c["id"], []):
                if r["type"] == "CONFLICTS_WITH":
                    conflicts.append(self._conflict_view(r, claims))
        corrections = []
        for c in cs:
            for r in outgoing.get(c["id"], []):
                if r["type"] == "SUPERSEDES":
                    old = claims.get(r["dst"])
                    corrections.append({"at": local(r["t"]), "t": r["t"], "from": fmt(old) if old else None,
                                        "to": fmt(c), "reason": r["reason"], "by": c["party_label"],
                                        "explicit": "correction" in (r["reason"] or "") or "refined" in (r["reason"] or ""),
                                        "cite": cite(c), "old_cite": cite(old) if old else None})
        conf = self.confidence(ref, asof, cs, False) if ref else None
        status = "no reference"
        if ref:
            if any(x["status"] == "open" for x in conflicts):
                status = "conflicted"
            elif conf and conf["independent_sources"] >= 1:
                status = "corroborated"
            elif set(ref.get("qualifiers") or []) & {"approximate", "speech-to-text"} or ref.get("modality") == "estimate":
                status = "uncertain"
            else:
                status = "reported"
        return {"key": key, "subject": c0["subject"], "subject_label": c0["subject_label"],
                "subject_type": c0["subject_type"], "predicate": c0["predicate"],
                "predicate_label": PREDICATES[c0["predicate"]]["label"], "scope": c0.get("scope"),
                "incident": (ref or cs[-1]).get("incident"),
                "current": ({"value": fmt(ref), "raw": ref["value"], "modality": ref["modality"], "since": local(ref["ref_from_t"]),
                             "reported_at": local(ref["t"]), "party": ref["party_label"], "claim": ref["id"],
                             "cite": cite(ref), "confidence": conf} if ref else None),
                "status": status, "versions": [{k: v for k, v in x.items() if k != "claim"} | {"cite": cite(x["claim"]),
                                                                                             "party": x["claim"]["party_label"]}
                                               for x in versions],
                "n_values": len({v["value"] for v in versions}), "special": special, "conflicts": conflicts,
                "corrections": corrections, "n_claims": len(cs), "last_t": cs[-1]["t"],
                "excluded": [{"value": fmt(c), "why": c.get("exclusion"), "cite": cite(c)} for c in cs
                             if not c.get("assertive")]}

    def _conflict_view(self, r: dict, claims: dict) -> dict:
        a, b = claims.get(r["src"]), claims.get(r["dst"])
        return {"id": f"{r['src']}>{r['dst']}", "t": r["t"], "at": local(r["t"]), "reason": r["reason"],
                "status": "open" if r["resolved_t"] is None else "resolved",
                "resolved_at": local(r["resolved_t"]), "resolution": r["resolved_reason"],
                "claim": {"value": fmt(a), "party": a["party_label"], "cite": cite(a), "id": a["id"]} if a else None,
                "reference": {"value": fmt(b), "party": b["party_label"], "cite": cite(b), "id": b["id"]} if b else None,
                "subject_label": a["subject_label"] if a else None,
                "predicate_label": PREDICATES[a["predicate"]]["label"] if a else None,
                "scope": a.get("scope") if a else None, "key": a["key"] if a else None}

    # ------------------------------------------------------------------ awareness
    STRENGTH = {"ack": 6, "receipt": 5, "source": 4, "addressed": 3, "broadcast": 2, "public": 1}
    LABEL = {"ack": "explicit acknowledgment", "receipt": "explicit receipt (phone call)", "source": "stated it (source)",
             "addressed": "addressed – no proof of receipt", "broadcast": "broadcast – no proof of receipt",
             "public": "public post – no proof of receipt"}

    def _awareness(self, sid: str, asof: int, facts: dict, claims: dict) -> dict:
        rows = self.store.awareness(sid, asof)
        important = [k for k, f in facts.items() if f["current"] and (f["n_values"] >= 2 or f["conflicts"])]
        cells: dict[tuple[str, str], list[dict]] = defaultdict(list)
        parties: dict[str, dict] = {}
        for r in rows:
            if r["key"] not in important or r["type"] in ("system", "channel", "unknown", "public", "official-account"):
                continue
            parties[r["party"]] = {"key": r["party"], "label": r["label"], "type": r["type"], "category": r["category"]}
            cells[(r["party"], r["key"])].append(r)
        matrix = {}
        stale = []
        for (pk, key), entries in cells.items():
            f = facts[key]
            ref = claims[f["current"]["claim"]]
            entries.sort(key=lambda e: (e["t"], self.STRENGTH.get(e["evidence"], 0)))
            latest = entries[-1]
            lc = claims[latest["claim"]]
            has_ref = [e for e in entries if same(claims[e["claim"]], ref)]
            best_ref = max(has_ref, key=lambda e: self.STRENGTH.get(e["evidence"], 0)) if has_ref else None
            shown = entries[-6:]
            if same(lc, ref) or (best_ref and best_ref["t"] >= latest["t"]):
                e = best_ref or latest
                if e not in shown:
                    shown = [e] + shown[-5:]
                status, label = e["evidence"], self.LABEL.get(e["evidence"], e["evidence"])
                outdated = False
            else:
                status, label, outdated = "outdated", (f"possibly outdated: last evidence is {fmt(lc)} "
                                                       f"({hm(latest['t'])}), current value is {fmt(ref)}"), True
            cell = {"party": pk, "key": key, "status": status, "label": label, "value_seen": fmt(lc),
                    "current": fmt(ref), "t": latest["t"], "at": local(latest["t"]), "via": latest["via"],
                    "evidence": [{"evidence": e["evidence"], "at": local(e["t"]), "via": e["via"],
                                  "value": fmt(claims[e["claim"]])} for e in shown]}
            matrix[f"{pk}|{key}"] = cell
            if outdated:
                stale.append(cell)
        cols = [{"key": k, "label": f"{facts[k]['subject_label']} · {facts[k]['predicate_label']}"
                                   + (f" ({facts[k]['scope']})" if facts[k]["scope"] and facts[k]["scope"] != "total" else ""),
                 "current": facts[k]["current"]["value"]} for k in important]
        return {"parties": sorted(parties.values(), key=lambda p: (p["type"] != "internal", p["label"])),
                "columns": cols, "cells": matrix, "stale": stale,
                "rules": ["An addressed e-mail, Teams/WhatsApp membership, public post or SMS broadcast is not proof of receipt.",
                          "Explicit receipt: the party was spoken to on a logged phone call.",
                          "Acknowledgment: the party's own message explicitly confirms (e.g. 'Ontvangen 38.000', 'Confirmed').",
                          "Possibly outdated: the party's latest evidence carries an older or different value than the "
                          "current reference, and there is no later evidence that the current value reached them.",
                          "Only facts that changed value or were contested are shown."]}

    # ------------------------------------------------------------------ incidents & priority
    def _incidents(self, sid: str, asof: int, snap: dict) -> list[dict]:
        incs = self.store.incidents(sid, asof)
        facts_by_inc = defaultdict(list)
        for f in snap["facts"].values():
            if f["incident"]:
                facts_by_inc[f["incident"]].append(f)
        claims_by_inc = defaultdict(list)
        for c in snap["claims"].values():
            if c.get("incident"):
                claims_by_inc[c["incident"]].append(c)
        stale_keys = defaultdict(int)
        for cell in snap["awareness"]["stale"]:
            stale_keys[cell["key"]] += 1
        site_ids = {x[5:] for i in incs for x in (i.get("subjects") or []) if x.startswith("site:")}
        for c in snap["claims"].values():
            if c["subject"].startswith("site:"):
                site_ids.add(c["subject"][5:])
        regions = {k: v.get("region") for k, v in self.store.grid_sites(sorted(site_ids)).items()}
        out = []
        for i in incs:
            fs = facts_by_inc.get(i["id"], [])
            cs = claims_by_inc.get(i["id"], [])
            score, reasons = 0, []

            def add(points, why):
                nonlocal score
                score += points
                reasons.append({"points": points, "why": why})
            cur = {f["key"]: f for f in fs if f["current"]}
            fire = [f for f in cur.values() if f["predicate"] == "fire_status" and f["current"]["raw"] in ("burning", "under_control")]
            if fire:
                add(30, f"fire reported ({fire[0]['current']['value']}) at {fire[0]['subject_label']}")
            sec = [f for f in cur.values() if f["predicate"] == "security_event" and f["current"]["raw"] in ("confirmed", "suspected")]
            if sec:
                add(30 if any(f["current"]["raw"] == "confirmed" for f in sec) else 15,
                    f"security event at {sec[0]['subject_label']} ({sec[0]['current']['value']})")
            cust = [f for f in cur.values() if f["predicate"].startswith("customers_") and f["predicate"] != "customers_restored"]
            if cust:
                mx = max((snap["claims"][f["current"]["claim"]].get("value_num") or 0) for f in cust)
                if mx >= 100000:
                    add(30, f"{int(mx):,} customers affected (reported)")
                elif mx >= 10000:
                    add(20, f"{int(mx):,} customers affected (reported)")
                elif mx > 0:
                    add(10, f"{int(mx):,} customers affected (reported)")
            powr = [f for f in cur.values() if f["predicate"] in ("offshore_loss", "pv_loss", "load_loss")]
            if powr:
                mx = max((snap["claims"][f["current"]["claim"]].get("value_num") or 0) for f in powr)
                if mx >= 1000:
                    add(25, f"{mx / 1000:.1f} GW production/load lost (reported)")
                elif mx >= 300:
                    add(15, f"{int(mx)} MW lost (reported)")
            outs = [f for f in cur.values() if f["predicate"] == "asset_status" and f["current"]["raw"] == "out"]
            ins = [f for f in cur.values() if f["predicate"] == "asset_status" and f["current"]["raw"] == "in_service"]
            if outs:
                kvs = [int(m.group(1)) for f in outs for m in [re.search(r"\b(380|220|150|110|70)\b", f["subject_label"])] if m]
                top = max(kvs) if kvs else 0
                add({380: 20, 220: 15}.get(top, 10), f"{len(outs)} asset(s) reported out of service"
                    + (f" (up to {top} kV)" if top else ""))
            ls = [f for f in cur.values() if f["predicate"] == "load_shedding"]
            if ls:
                add(25 if ls[0]["current"]["raw"] == "activated" else 10, f"load-shedding plan: {ls[0]['current']['value']}")
            cy = [f for f in cur.values() if f["predicate"] == "cyber_attribution"]
            if cy:
                add(15, f"cyber qualification: {cy[0]['current']['value']}")
            n_conf = sum(1 for f in fs for c in f["conflicts"] if c["status"] == "open")
            if n_conf:
                add(min(36, 12 * n_conf), f"{n_conf} unresolved conflicting claim(s)")
            n_stale = sum(stale_keys.get(f["key"], 0) for f in fs)
            if n_stale:
                add(min(20, 4 * n_stale), f"{n_stale} team(s) possibly working with an outdated value")
            last = max([c["t"] for c in cs] + [i["t"]])
            if asof - last <= 20 * 60000:
                add(10, f"new evidence in the last 20 min ({hm(last)})")
            elif asof - last <= 60 * 60000:
                add(5, f"evidence in the last hour ({hm(last)})")
            unsure = [c for c in cs if not c.get("assertive")]
            if cs and len(unsure) / len(cs) > 0.3:
                add(5, f"{len(unsure)} of {len(cs)} statements are questions, hearsay or ambiguous")
            if (ins and not outs) and not fire and not sec and not ls:
                add(-15, "assets reported back in service")
            ext = [f for f in cur.values() if f["predicate"] == "fire_status" and f["current"]["raw"] == "extinguished"]
            if ext and not fire:
                add(-10, f"fire reported extinguished at {ext[0]['subject_label']}")
            score = max(0, score)
            level = "critical" if score >= 70 else "high" if score >= 45 else "medium" if score >= 25 else "low"
            summary = [{"label": f"{f['subject_label']} · {f['predicate_label']}" + (f" ({f['scope']})" if f["scope"] and f["scope"] != "total" else ""),
                        "value": f["current"]["value"], "status": f["status"], "since": f["current"]["since"],
                        "confidence": f["current"]["confidence"]["score"] if f["current"]["confidence"] else None,
                        "cite": f["current"]["cite"], "key": f["key"]}
                       for f in sorted(cur.values(), key=lambda f: -f["last_t"])][:8]
            owners = sorted({c["party_label"] for c in cs if c.get("assertive")})
            out.append({"id": i["id"], "label": i["label"], "kind": i["kind"], "workstream": i.get("workstream"),
                        "first_at": local(i["t"]), "last_at": local(last), "score": score, "level": level,
                        "reasons": reasons, "facts": summary, "n_claims": len(cs), "open_conflicts": n_conf,
                        "stale_teams": n_stale, "reported_by": owners[:8], "subjects": i.get("subjects") or [],
                        "regions": sorted({regions.get(c["subject"][5:]) for c in cs if c["subject"].startswith("site:")
                                           and regions.get(c["subject"][5:])} |
                                          {regions.get(x[5:]) for x in (i.get("subjects") or [])
                                           if x.startswith("site:") and regions.get(x[5:])})})
        out.sort(key=lambda x: (-x["score"], x["label"]))
        return out

    # ------------------------------------------------------------------ public views
    def overview(self, sid: str, asof: int) -> dict:
        snap = self.snapshot(sid, asof)
        s = self.scenario(sid)
        counts = self.store.channel_counts(sid, asof)
        total = sum(json.loads(s["counts"]).values()) if isinstance(s["counts"], str) else sum(s["counts"].values())
        ingested = sum(c["n"] for c in counts)
        active = [i for i in snap["incidents"] if not i["workstream"] and i["n_claims"] > 0]
        ambiguous = [c for c in snap["claims"].values() if not c.get("assertive")]
        changes = []
        for r in snap["relations"]:
            if r["type"] in ("SUPERSEDES", "CONFLICTS_WITH"):
                a, b = snap["claims"].get(r["src"]), snap["claims"].get(r["dst"])
                if a and b:
                    changes.append({"t": r["t"], "at": local(r["t"]), "type": r["type"], "subject": a["subject_label"],
                                    "predicate": PREDICATES[a["predicate"]]["label"], "from": fmt(b), "to": fmt(a),
                                    "reason": r["reason"], "cite": cite(a)})
        changes.sort(key=lambda x: -x["t"])
        last = max([c["t"] for c in snap["claims"].values()] + [s["start_t"]])
        return {"scenario": s["id"], "name": s["name"], "as_of": local(asof), "as_of_ms": asof,
                "kpis": {"incidents": len(active),
                         "critical_high": sum(1 for i in active if i["level"] in ("critical", "high")),
                         "unresolved_conflicts": len(snap["open_conflicts"]),
                         "stale_teams": len(snap["awareness"]["stale"]),
                         "ambiguous_claims": len(ambiguous), "claims": len(snap["claims"]),
                         "sources_ingested": ingested, "sources_total": total},
                "channels": counts, "attention": active[:12], "changes": changes[:15],
                "last_updated": local(last), "exercise": True}

    def facts(self, sid: str, asof: int) -> list[dict]:
        snap = self.snapshot(sid, asof)
        return sorted(snap["facts"].values(), key=lambda f: -f["last_t"])

    def conflicts(self, sid: str, asof: int) -> dict:
        snap = self.snapshot(sid, asof)
        confs = [c for f in snap["facts"].values() for c in f["conflicts"]]
        confs.sort(key=lambda c: (c["status"] != "open", -c["t"]))
        corr = [dict(c, subject=f["subject_label"], predicate=f["predicate_label"], scope=f["scope"])
                for f in snap["facts"].values() for c in f["corrections"]]
        corr.sort(key=lambda c: -c["t"])
        multi = [f for f in snap["facts"].values() if f["n_values"] >= 2 or f["conflicts"] or f["special"]]
        multi.sort(key=lambda f: -f["last_t"])
        return {"conflicts": confs, "corrections": corr, "facts": multi}

    def teams(self, sid: str, asof: int) -> dict:
        return self.snapshot(sid, asof)["awareness"]

    def incidents(self, sid: str, asof: int) -> list[dict]:
        return self.snapshot(sid, asof)["incidents"]

    def incident(self, sid: str, iid: str, asof: int) -> dict | None:
        snap = self.snapshot(sid, asof)
        inc = next((i for i in snap["incidents"] if i["id"] == iid), None)
        if not inc:
            return None
        facts = [f for f in snap["facts"].values() if f["incident"] == iid]
        claims = sorted([c for c in snap["claims"].values() if c.get("incident") == iid], key=lambda c: c["t"])
        return {**inc, "all_facts": facts,
                "timeline": [{"at": local(c["t"]), "value": fmt(c), "predicate": PREDICATES[c["predicate"]]["label"],
                              "subject": c["subject_label"], "party": c["party_label"], "assertive": c.get("assertive"),
                              "exclusion": c.get("exclusion"), "modality": c["modality"], "cite": cite(c)} for c in claims]}

    def actions(self, sid: str, asof: int) -> list[dict]:
        out = []
        for a in self.store.actions(sid, asof):
            if a.get("status_t") is not None and a["status_t"] <= asof:
                status = a.get("status_norm") or "unknown"
                raw = a.get("status_raw") or "not stated"
                note = (f"status '{raw}' recorded {hm(a['status_t'])}" if a.get("status_time_known")
                        else f"status '{raw}' from the workbook export ({hm(a['status_t'])}); time of change unknown")
            else:
                status = "logged – status not yet evidenced"
                note = "the action is logged; no status evidence up to this time"
            out.append({"id": a["id"], "at": local(a["t"]), "text": a["text"], "kind": a["kind"],
                        "owner": a.get("owner_label") or "Unknown (not stated)", "owner_role": a.get("owner_role"),
                        "owner_known": a.get("owner", "unknown") != "unknown" and not str(a.get("owner")).startswith("unresolved:"),
                        "status": status, "status_note": note, "event": a["event"]})
        return out

    def reporting(self, sid: str, asof: int) -> dict:
        reps = self.store.reports(sid, asof)
        by_aud = defaultdict(list)
        for r in reps:
            by_aud[r["audience"]].append(r)
        rows = []
        for aud, rs in by_aud.items():
            sent = [r for r in rs if r["kind"] != "mentioned in internal message"]
            ments = [r for r in rs if r["kind"] == "mentioned in internal message"]
            acks = [a for r in rs for a in json.loads(r.get("acks") or "[]") if a.get("t") and (t_ms(a["t"]) or 0) <= asof]
            obligations = sorted({r["obligation"] for r in rs if r.get("obligation")})
            dues = sorted({r["due"] for r in rs if r.get("due")})
            rows.append({
                "audience": aud,
                "requirement": "; ".join(obligations) or "No obligation stated in the exercise data",
                "due": "; ".join(dues) or "Not stated in the exercise data",
                "status": ("notification evidenced" if sent else "mentioned only (no sent record)" if ments else "no evidence"),
                "first_notified": local(min(r["t"] for r in sent)) if sent else None,
                "acknowledged": [{"party": a["party"], "at": a["t"], "span": a["span"], "event": a["event"]} for a in acks],
                "evidence": [{"kind": r["kind"], "at": local(r["t"]), "event": r["event"], "text": r["text"],
                              "stated_time": r.get("stated_time"), "anomaly": r.get("anomaly")} for r in rs],
                "anomalies": [r["anomaly"] for r in rs if r.get("anomaly")]})
        rows.sort(key=lambda r: r["first_notified"] or "9")
        return {"rows": rows, "caveat": "Built only from forms, messages and notes in the exercise data. "
                                       "No legal thresholds, deadlines or recipients are inferred; nothing is submitted."}

    def evidence(self, sid: str, eid: str, asof: int) -> dict | None:
        r = self.store.message(sid, eid, asof)
        if not r:
            return None
        m = r["m"]
        for k in ("locator", "recipients", "fields"):
            try:
                m[k] = json.loads(m.get(k) or "null")
            except ValueError:
                pass
        for rec in m.get("recipients") or []:
            rec.pop("phone", None)
        return {"message": m, "at": local(m["t"]), "delivered_to": [d for d in r["deliv"] if d.get("party")],
                "claims": r["claims"], "exercise": True}

    def search(self, sid: str, asof: int, q: str) -> list[dict]:
        q2 = " ".join(re.findall(r"[\wÀ-ÿ.-]+", q))[:200]
        if not q2.strip():
            return []
        try:
            rows = self.store.search(sid, asof, q2)
        except Exception:
            return []
        return [{**r["m"], "at": local(r["m"]["t"]), "score": round(r["score"], 2)} for r in rows]

    def quality(self, sid: str, asof: int) -> dict:
        snap = self.snapshot(sid, asof)
        q = self.store.quality(sid)
        unresolved = [{"text": c["subject_label"], "candidates": c.get("candidates"), "cite": cite(c)}
                      for c in snap["claims"].values() if c["subject_type"] == "unresolved"]
        excluded = defaultdict(int)
        for c in snap["claims"].values():
            if not c.get("assertive"):
                excluded[c.get("exclusion") or "?"] += 1
        anachronisms = [{"what": f"{c['subject_label']}: {fmt(c)} said to apply from {c['valid_from'][11:16]}, "
                                 f"after the message itself ({hm(c['t'])})",
                         "cite": cite(c)} for c in snap["claims"].values()
                        if c.get("valid_from_t") and c["valid_from_t"] > c["t"] + 2 * 60000]
        for r in self.store.reports(sid, asof):
            if r.get("anomaly"):
                anachronisms.append({"what": r["anomaly"], "cite": {"event": r["event"], "at": local(r["t"])}})
        # similar asset names used for the same kind of event (e.g. 'Seraing' vs 'Seraing-Zoning')
        names = defaultdict(set)
        for c in snap["claims"].values():
            if c["subject_type"] == "site":
                names[PREDICATES[c["predicate"]]["family"]].add(c["subject_label"])
        similar = []
        for fam, ns in names.items():
            for a in ns:
                for b in ns:
                    if a != b and b.startswith(a + "-"):
                        similar.append({"family": fam, "names": [a, b],
                                        "note": f"both '{a}' and '{b}' are used for {fam} events: check which asset is meant"})
        return {"time_quality": q["time_quality"], "unresolved_senders": q["unresolved_senders"],
                "unresolved_assets": unresolved, "excluded_statements": dict(excluded),
                "anachronisms": anachronisms, "similar_names": similar}

    def asset(self, sid: str, subject: str, asof: int) -> dict:
        snap = self.snapshot(sid, asof)
        facts = [f for f in snap["facts"].values() if f["subject"] == subject]
        claims = sorted([c for c in snap["claims"].values() if c["subject"] == subject], key=lambda c: c["t"])
        info, neigh = {}, []
        if subject.startswith("site:"):
            sid_ = subject[5:]
            info = self.store.grid_sites([sid_]).get(sid_, {})
            neigh = self.store.neighbours(sid_)
        elif subject.startswith("circuit:"):
            rows = self.store.run("MATCH (c:Circuit {uid:$u}) RETURN c {.*} AS c", u=subject)
            info = rows[0]["c"] if rows else {}
        label = (claims[0]["subject_label"] if claims else info.get("name") or info.get("circuit_id") or subject)
        acts = [a for a in self.actions(sid, asof) if label.split(" ")[0].lower() in a["text"].lower()]
        return {"subject": subject, "label": label, "grid": info, "neighbours": neigh[:12], "facts": facts,
                "history": [{"at": local(c["t"]), "predicate": PREDICATES[c["predicate"]]["label"], "value": fmt(c),
                             "party": c["party_label"], "assertive": c.get("assertive"), "exclusion": c.get("exclusion"),
                             "cite": cite(c)} for c in claims],
                "actions": acts[-5:], "note": "Reported statuses from the exercise messages, not live grid state."}

    def map_overlay(self, sid: str, asof: int, grid_lines: dict[str, Any]) -> dict:
        snap = self.snapshot(sid, asof)
        per_subject: dict[str, dict] = {}
        for f in snap["facts"].values():
            if f["subject_type"] not in ("site", "circuit"):
                continue
            d = per_subject.setdefault(f["subject"], {"subject": f["subject"], "label": f["subject_label"],
                                                      "type": f["subject_type"], "status": "mentioned",
                                                      "detail": [], "conflict": False, "last_t": 0, "key": f["key"]})
            d["last_t"] = max(d["last_t"], f["last_t"])
            if f["current"]:
                d["detail"].append(f"{f['predicate_label']}: {f['current']['value']}")
                raw = f["current"]["raw"]
                if f["predicate"] == "fire_status" and raw in ("burning", "under_control"):
                    d["status"], d["key"] = "fire", f["key"]
                elif f["predicate"] == "security_event" and raw in ("confirmed", "suspected") and d["status"] != "fire":
                    d["status"], d["key"] = "security", f["key"]
                elif f["predicate"] == "asset_status" and d["status"] not in ("fire", "security"):
                    d["status"], d["key"] = ("out" if raw == "out" else "in_service"), f["key"]
            if any(c["status"] == "open" for c in f["conflicts"]):
                d["conflict"] = True
        sites = self.store.grid_sites([s[5:] for s in per_subject if s.startswith("site:")])
        feats = []
        for subj, d in per_subject.items():
            props = {k: v for k, v in d.items() if k != "detail"} | {"detail": " · ".join(d["detail"]) or "mentioned, no status reported",
                                                                     "at": local(d["last_t"])}
            if subj.startswith("site:") and subj[5:] in sites:
                st = sites[subj[5:]]
                feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [st["lon"], st["lat"]]},
                              "properties": props})
            elif subj.startswith("circuit:") and subj[8:] in grid_lines:
                feats.append({"type": "Feature", "geometry": grid_lines[subj[8:]], "properties": props})
        return {"type": "FeatureCollection", "features": feats}
