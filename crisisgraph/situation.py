"""The one-screen situation view: key facts, bottom line, what needs attention, what changed, and why a fact is believed.

A re-wording of Service.snapshot() for people who are not specialists: nothing here decides what is true.
"""
from __future__ import annotations

from typing import Any

from .attention import GAP_KINDS, needs_attention
from .claims import PREDICATES
from .experts import effective
from .experts import label as expert_label
from .names import plain, short
from .service import Service, cite, hm, local
from .wording import ICONS, MEANING, cap, label, low, people, previous_value, ref_chain, status_of, sv


def power_status(snap: dict) -> dict[str, Any] | None:
    """Who has power again, added up from what each grid company reported (never guessed).

    left = customers still without power; up_to = True when a company has not reported yet, so its customers
    are all counted as still out. When the companies' figures do not cover the total, only 'back' is known.
    """
    claims = snap["claims"]
    by: dict[str, dict[str, Any]] = {}
    total = None
    for f in snap["facts"].values():
        if not f["current"] or not f["predicate"].startswith("customers_"):
            continue
        c = claims[f["current"]["claim"]]
        if c.get("value_num") is None:
            continue
        scope = f["scope"] or "total"
        if f["predicate"] == "customers_affected" and scope == "total":
            total = c
        by.setdefault(scope, {})[f["predicate"]] = c
    everyone = by.get("total", {}).get("customers_without_power")
    rows, left, back, up_to = [], 0.0, 0.0, False
    for scope, x in sorted(by.items()):
        aff = x.get("customers_affected")
        if scope == "total" or aff is None:
            continue
        news = [(x[p]["t"], p, x[p]) for p in ("customers_without_power", "customers_restored") if p in x]
        n = aff["value_num"]
        last = max(news, key=lambda z: z[0]) if news else None
        if everyone is not None and everyone["value_num"] == 0 and (last is None or everyone["t"] >= last[0]):
            last = (everyone["t"], "customers_without_power", everyone)
        if last is None:
            still, up_to = n, True
            text = f"{n:,.0f} affected, no news yet"
        else:
            still = last[2]["value_num"] if last[1] == "customers_without_power" else max(0.0, n - last[2]["value_num"])
            text = "everyone has power again" if still == 0 else f"{still:,.0f} of {n:,.0f} still without power"
        left += still
        back += n - still if last else 0
        src = last[2] if last else aff
        rows.append({"label": scope, "text": text, "left": still, "at": hm(src["t"]), "cite": cite(src), "reported": bool(last)})
    everyone_back = everyone is not None and everyone["value_num"] == 0
    if not rows and not everyone_back:
        return None
    whole = total["value_num"] if total else sum(by[s]["customers_affected"]["value_num"] for s in by if s != "total" and "customers_affected" in by[s])
    covered = bool(rows) and sum(by[r["label"]]["customers_affected"]["value_num"] for r in rows) >= 0.9 * whole
    out = {"affected": whole, "rows": rows, "left": None, "back": back, "up_to": False, "cite": rows[0]["cite"] if rows else cite(everyone)}
    if not any(r["reported"] for r in rows) and not everyone_back:
        return None                                   # nobody has said anything about power coming back
    if everyone_back and (not rows or all(r["left"] == 0 for r in rows)):
        out.update(left=0, cite=cite(everyone))
    elif covered:
        out.update(left=left, up_to=up_to)
    if out["left"] == 0:
        out["text"] = "All have power again"
    elif out["left"] is not None:
        out["text"] = f"{'Up to ' if out['up_to'] else ''}{out['left']:,.0f} still without power"
    else:
        out["text"] = f"{back:,.0f} have power again"
    return out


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
                      "changed": len(f["versions"]) > 1, "previous": previous_value(claims, f["key"], ref)})
    cust = newest("customers_affected", lambda f: f["scope"] == "total") or newest("customers_affected")
    add(cust)
    power = power_status(snap)
    if cust and power:
        tiles[0]["sub"], tiles[0]["sub_ok"] = power["text"], power["left"] == 0
    others = [newest("load_shedding"), newest("fire_status")]
    others += [next((f for f in map(newest, ("pv_loss", "offshore_loss") + (() if cust else ("load_loss",))) if f), None)]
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
        tile = {"key": "assets", "label": "Substations & lines", "value": f"{n_out} out of service" if n_out else "All back",
                "status": "disputed" if disputed else "single", "status_text": f"{n_in} back in service" if n_in else "None back yet",
                "since": hm(max(f["last_t"] for f in assets)), "icon": "grid", "changed": False, "previous": None}
        tiles = tiles[:3] + [tile] if len(tiles) >= 4 else tiles + [tile]
    tiles = tiles[:4]

    items = needs_attention(svc, sid, asof, snap, facts, power)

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
    for it in items:
        it["source"] = it["kind"] in GAP_KINDS          # opens the original message itself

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
                         "text": f"Solved — {short(a['party_label'])} corrected {sv(a)}", "cite": cite(a)})
        elif r["type"] == "CONFLICTS_WITH":
            feed.append({"t": r["t"], "kind": "conflict", "key": a["key"],
                         "text": f"Conflict — {cap(short(a['party_label']))} says {sv(a)}, {'but it is' if a['predicate'] in ('customers_affected', 'fire_count', 'offshore_loss', 'pv_loss') else 'others say'} {sv(b)}", "cite": cite(a)})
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
            "bottom_line": bottom_line(tiles, items, facts, claims, power), "tiles": tiles, "attention": attention, "attention_all": items[:12], "n_attention": len(items), "n_handled": n_handled,
            "experts": [{"label": expert_label(a), "kind": a["kind"], "key": a["key"], "note": a.get("note"),
                         "value": a.get("value"), "item": a.get("item"), "at": hm(a["t"]), "id": a["id"]}
                        for a in reversed(eff["all"]) if a["kind"] != "withdraw" and a["id"] not in eff["withdrawn"]][:6],
            "feed": feed[:8],
            "messages": n_msgs, "sources": len({c["source"] for c in claims.values()}), "statements": len(claims),
            "exercise": True}


def bottom_line(tiles: list[dict], items: list[dict], facts: dict, claims: dict, power: dict | None = None) -> dict[str, str]:
    """The whole situation in a few plain sentences, with what to look at first."""
    if not tiles:
        return {"level": "wait", "text": "Nothing has been reported yet."}
    said = []
    burning = False
    for t in tiles:
        f = facts.get(t["key"])
        if not f:
            continue
        p, v = f["predicate"], t["value"]
        about = "About " if t["status"] == "estimate" else ""
        if p.startswith("customers"):
            if power and power["left"] == 0:
                said.append(f"All customers have power again. {v} were affected")
            elif power:
                said.append(f"{about}{v} affected, {power['text'][:1].lower() + power['text'][1:]}")
            else:
                said.append(f"{about}{v} affected")
        elif p == "fire_status":
            state = {"Fire ongoing": "is burning", "Under control": "is under control", "Extinguished": "is out"}.get(v, v.lower())
            burning = burning or v == "Fire ongoing"
            said.append(f"The fire at {f['subject_label']} {state}")
        elif p == "load_shedding" and (t["status"] == "disputed" or v == "ACTIVATED"):
            said.append(f"Planned power cuts are {'ON' if v == 'ACTIVATED' else 'prepared but NOT started'}")
        elif p in ("pv_loss", "offshore_loss", "load_loss"):
            said.append(f"{v} of { {'pv_loss': 'solar power', 'offshore_loss': 'offshore wind power'}.get(p, 'load') } lost")
        elif p == "cyber_attribution":
            said.append("A cyber attack is confirmed" if v == "Confirmed attack" else "A cyber attack is not confirmed")
    if not said:
        t = tiles[0]
        said = [f"Substations and lines: {t['value'].lower()}" if t["key"] == "assets" else f"{t['label']}: {t['value']}"]
    text = ". ".join(cap(x) for x in said[:2]) + "."
    urgent = [i for i in items if i["urgency"] == "high"]
    if not items:
        over = bool(power and power["left"] == 0 and not burning)
        return {"level": "ok" if over else "info", "text": text + " No conflicting information."}
    lead = items[0]["title"]
    if len(items) == 1:
        return {"level": "act" if urgent else "watch", "text": f"{text} One thing to check: {low(lead)}."}
    return {"level": "act" if urgent else "watch", "text": f"{text} {len(items)} things to check. First: {lead}."}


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
        parts.append(f"Confirmed by {people([plain(o) for o in others], 4)[0]}.")
    explicit = [c for c in f["corrections"] if c["explicit"]]
    if explicit:
        last = explicit[-1]
        parts.append(f"It replaces {last['from']}, which was wrong.")
    for c in f["conflicts"]:
        if c["status"] == "open":
            parts.append(f"⚠ {cap(plain(c['claim']['party']))} says {sv(claims.get(c['claim']['id']))}.")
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
            "explanation": " ".join(parts), "meaning": MEANING.get(f["predicate"]),
            "weather": _weather(svc, sid, asof) if f["predicate"] in ("offshore_loss", "pv_loss", "shortfall", "load_shedding") or f["subject_type"] == "circuit" else None,
            "power": power_status(snap) if f["predicate"].startswith("customers") else None, "confidence": conf, "sources": sources, "history": hist,
            "up_to_date": up, "outdated": old, "confirmed_receipt": confirmed,
            "note": "'Up to date' means the current value reached them (sent, posted or told); "
                    "only phone calls and explicit replies count as confirmed receipt."}


def _weather(svc: Service, sid: str, asof: int) -> dict | None:
    from .exercise_context import exercise_weather
    w = exercise_weather(svc.store.messages_upto(sid, asof))
    return {k: w[k] for k in ("value", "at", "cite")} if w else None
