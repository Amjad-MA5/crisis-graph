"""Handover brief and graph-constrained Q&A. Local, cited, informational only."""
from __future__ import annotations

import re
from typing import Any

from .claims import PREDICATES
from .grid import Grid
from .service import INSUFFICIENT, Service, hm, local
from .textutil import guess_lang

H = {
    "en": {"title": "Handover brief", "sit": "Situation", "prio": "Priority incidents", "ver": "Verified vs uncertain",
           "conf": "Active conflicts", "corr": "Corrected facts", "act": "Actions (as reported)",
           "gaps": "Team information gaps", "rep": "Reporting evidence", "chg": "Changes since", "cit": "Citations",
           "none": "None in the evidence.", "verified": "Corroborated", "uncertain": "Uncertain / single source",
           "owner_unknown": "owner not stated"},
    "nl": {"title": "Overdrachtsbriefing", "sit": "Situatie", "prio": "Prioritaire incidenten",
           "ver": "Bevestigd vs onzeker", "conf": "Open tegenstrijdigheden", "corr": "Gecorrigeerde feiten",
           "act": "Acties (zoals gelogd)", "gaps": "Informatiehiaten per team", "rep": "Meldingen",
           "chg": "Wijzigingen sinds", "cit": "Bronnen", "none": "Niets in de bronnen.", "verified": "Bevestigd",
           "uncertain": "Onzeker / één bron", "owner_unknown": "eigenaar niet vermeld"},
    "fr": {"title": "Brief de relève", "sit": "Situation", "prio": "Incidents prioritaires",
           "ver": "Confirmé vs incertain", "conf": "Contradictions ouvertes", "corr": "Faits corrigés",
           "act": "Actions (telles que loguées)", "gaps": "Lacunes d'information par équipe", "rep": "Notifications",
           "chg": "Changements depuis", "cit": "Sources", "none": "Rien dans les sources.", "verified": "Corroboré",
           "uncertain": "Incertain / source unique", "owner_unknown": "responsable non indiqué"},
}


class Citations:
    def __init__(self):
        self.items: list[dict] = []
        self.idx: dict[str, int] = {}

    def ref(self, c: dict | None) -> str:
        if not c or not c.get("event"):
            return ""
        if c["event"] not in self.idx:
            self.items.append(c)
            self.idx[c["event"]] = len(self.items)
        return f"[{self.idx[c['event']]}]"


def handover(svc: Service, sid: str, asof: int, since: int | None = None, lang: str = "en") -> dict[str, Any]:
    h = H.get(lang, H["en"])
    since = since if since is not None else asof - 60 * 60000
    snap = svc.snapshot(sid, asof)
    ov = svc.overview(sid, asof)
    cits = Citations()
    md = [f"# {h['title']} — {ov['name']}", "",
          f"**EXERCISE — synthetic data.** As of {local(asof)} (Europe/Brussels). Generated automatically from the "
          f"evidence graph; informational only, no instructions.", ""]
    sections: dict[str, Any] = {}

    incs = [i for i in snap["incidents"] if not i["workstream"] and i["n_claims"]]
    md.append(f"## {h['sit']}")
    sit = []
    for i in incs[:5]:
        for f in i["facts"][:3]:
            line = f"- **{i['label']}** — {f['label']}: {f['value']} (since {f['since'][11:16] if f['since'] else '?'}, " \
                   f"confidence {f['confidence']}) {cits.ref(f['cite'])}"
            sit.append(line)
    md += sit or [f"- {h['none']}"]
    sections["situation"] = sit

    md += ["", f"## {h['prio']}"]
    prio = [f"- **{i['level'].upper()} ({i['score']})** {i['label']} — " + "; ".join(r["why"] for r in i["reasons"][:4])
            for i in incs[:8]]
    md += prio or [f"- {h['none']}"]

    md += ["", f"## {h['ver']}"]
    facts = [f for f in snap["facts"].values() if f["current"]]
    ver = [f for f in facts if f["status"] == "corroborated"]
    unc = [f for f in facts if f["status"] in ("uncertain", "reported")]
    md.append(f"**{h['verified']}:**")
    md += [f"- {f['subject_label']} · {f['predicate_label']}: {f['current']['value']} "
           f"({f['current']['confidence']['independent_sources']} independent sources) {cits.ref(f['current']['cite'])}"
           for f in sorted(ver, key=lambda f: -f["last_t"])[:8]] or [f"- {h['none']}"]
    md.append(f"**{h['uncertain']}:**")
    md += [f"- {f['subject_label']} · {f['predicate_label']}: {f['current']['value']} — "
           f"{', '.join(f['current']['confidence']['missing'][:2]) or 'single source'} {cits.ref(f['current']['cite'])}"
           for f in sorted(unc, key=lambda f: -f["last_t"])[:8]] or [f"- {h['none']}"]

    md += ["", f"## {h['conf']}"]
    confs = [c for f in snap["facts"].values() for c in f["conflicts"] if c["status"] == "open"]
    md += [f"- {c['subject_label']} · {c['predicate_label']}: **{c['claim']['value']}** ({c['claim']['party']}, {c['at'][11:16]}) "
           f"vs **{c['reference']['value']}** ({c['reference']['party']}) — {c['reason']} "
           f"{cits.ref(c['claim']['cite'])}{cits.ref(c['reference']['cite'])}" for c in confs] or [f"- {h['none']}"]

    md += ["", f"## {h['corr']}"]
    corr = [c | {"s": f["subject_label"], "p": f["predicate_label"]} for f in snap["facts"].values()
            for c in f["corrections"] if c["explicit"]]
    md += [f"- {c['s']} · {c['p']}: {c['from']} → **{c['to']}** at {c['at'][11:16]} ({c['reason']}) {cits.ref(c['cite'])}"
           for c in sorted(corr, key=lambda c: c["t"])] or [f"- {h['none']}"]

    md += ["", f"## {h['act']}"]
    acts = [a for a in svc.actions(sid, asof) if a["status"] not in ("closed", "info")]
    md += [f"- {a['at'][11:16]} {a['text']} — {a['owner'] if a['owner_known'] else h['owner_unknown']} — {a['status']} "
           f"{cits.ref({'event': a['event'], 'at': a['at'], 'source': 'logging'})}" for a in acts[-12:]] or [f"- {h['none']}"]

    md += ["", f"## {h['gaps']}"]
    parties = {p["key"]: p["label"] for p in snap["awareness"]["parties"]}
    md += [f"- **{parties.get(c['party'], c['party'])}** — {c['label']} {cits.ref({'event': c['via'], 'at': c['at']})}"
           for c in snap["awareness"]["stale"]] or [f"- {h['none']}"]

    md += ["", f"## {h['rep']}"]
    rep = svc.reporting(sid, asof)
    md += [f"- {r['audience']}: {r['status']}" + (f", first {r['first_notified'][11:16]}" if r["first_notified"] else "")
           + (f"; acknowledged by {', '.join(a['party'] for a in r['acknowledged'])}" if r["acknowledged"] else "; no acknowledgment evidenced")
           + f"; requirement: {r['requirement']}; due: {r['due']}"
           + (f"; ⚠ {r['anomalies'][0]}" if r["anomalies"] else "") for r in rep["rows"]] or [f"- {h['none']}"]

    md += ["", f"## {h['chg']} {hm(since)}"]
    chg = [r for r in snap["relations"] if r["t"] > since and r["type"] in ("SUPERSEDES", "CONFLICTS_WITH")]
    new_claims = [c for c in snap["claims"].values() if c["t"] > since]
    md.append(f"- {len(new_claims)} new statements, {sum(r['type'] == 'SUPERSEDES' for r in chg)} value changes, "
              f"{sum(r['type'] == 'CONFLICTS_WITH' for r in chg)} new conflicts.")
    for r in chg[-8:]:
        a, b = snap["claims"].get(r["src"]), snap["claims"].get(r["dst"])
        if a and b:
            from .service import fmt
            md.append(f"- {hm(r['t'])} {a['subject_label']} · {PREDICATES[a['predicate']]['label']}: {fmt(b)} → {fmt(a)} "
                      f"({r['reason']}) {cits.ref({'event': a['event_id'], 'at': local(a['t']), 'source': a.get('source')})}")

    md += ["", f"## {h['cit']}"]
    md += [f"[{n}] {c.get('at', '')[11:16] if c.get('at') else ''} {c.get('source') or ''} `{c['event']}`"
           + (f" — \"{(c.get('span') or '')[:120]}\"" if c.get("span") else "") for n, c in enumerate(cits.items, 1)]
    return {"markdown": "\n".join(md), "as_of": local(asof), "since": local(since), "lang": lang,
            "citations": cits.items, "exercise": True}


# --------------------------------------------------------------------------- Q&A

INTENTS = [
    ("customers", r"customer|klant|client|afnemer|household|gezin|ménage|foyer"),
    ("offshore", r"offshore|wind|éolien"),
    ("pv", r"\bpv\b|solar|zonne|solaire|photovolt|inverter|omvormer|onduleur"),
    ("load_shedding", r"load.?shed|afschakel|délestage|delestage|tranche|schijf"),
    ("fire", r"fire|brand|feu\b|incendie"),
    ("cyber", r"cyber|hack|attack|aanval|attaque"),
    ("security", r"intrusion|inbraak|sabotage|drone|shot|tirs|schot"),
    ("eta", r"when|wanneer|quand|eta|expected|verwacht|prévu|restor|herstel|rétabl"),
    ("who", r"\bwho\b|\bwie\b|\bqui\b|told|informed|know|aware|geïnformeerd|informé|weet|sait"),
    ("conflicts", r"conflict|contradict|tegenstrijd|contradiction|disagree|inconsisten"),
    ("actions", r"action|actie|todo|open task|owner|eigenaar|responsable|who is doing"),
    ("reporting", r"report|notif|melding|nccn|ccb|fod|signal"),
    ("summary", r"summary|samenvatting|résumé|situation|stand van zaken|point de situation|overview|overzicht"),
]
FAMILY_OF = {"customers": ("customers",), "offshore": ("offshore_loss", "installed_capacity"), "pv": ("pv_loss",),
             "load_shedding": ("load_shedding",), "fire": ("fire_status", "fire_count"), "cyber": ("cyber_attribution",),
             "security": ("security_event",), "eta": ("restoration_eta",)}
T = {
    "en": {"cur": "Current value", "since": "since", "by": "reported by", "conf": "confidence", "hist": "Earlier values",
           "conflict": "Open conflict", "aware": "Who has it", "caveat": "Informational answer from the exercise "
           "evidence as of {t}; the confidence score is a heuristic, not a probability.",
           "related": "No structured fact matches; these messages mention it:"},
    "nl": {"cur": "Huidige waarde", "since": "sinds", "by": "gemeld door", "conf": "betrouwbaarheid",
           "hist": "Eerdere waarden", "conflict": "Open tegenstrijdigheid", "aware": "Wie heeft het",
           "caveat": "Informatief antwoord uit de oefendata tot {t}; de score is een heuristiek, geen kans.",
           "related": "Geen gestructureerd feit gevonden; deze berichten vermelden het:"},
    "fr": {"cur": "Valeur actuelle", "since": "depuis", "by": "signalé par", "conf": "confiance",
           "hist": "Valeurs antérieures", "conflict": "Contradiction ouverte", "aware": "Qui l'a",
           "caveat": "Réponse informative issue des données d'exercice jusqu'à {t}; le score est une heuristique, "
                     "pas une probabilité.",
           "related": "Aucun fait structuré; ces messages en parlent :"},
}


def ask(svc: Service, grid: Grid, sid: str, asof: int, question: str, lang: str | None = None,
        llm=None) -> dict[str, Any]:
    q = (question or "").strip()[:500]
    lang = lang if lang in ("en", "nl", "fr") else (guess_lang(q) or "en")
    lang = lang if lang in T else "en"
    t = T[lang]
    snap = svc.snapshot(sid, asof)
    intents = [name for name, rx in INTENTS if re.search(rx, q, re.I)]
    explain = re.search(r"\b(why|how come|what happened|explain|waarom|hoe komt|wat is er gebeurd|pourquoi|"
                        r"comment|que s'est-il passé|expliqu)\b", q, re.I)
    if explain and llm is not None:
        words = [w for w in re.findall(r"[\wÀ-ÿ.-]{3,}", q) if w.lower() not in _STOP]
        hits = svc.search(sid, asof, " OR ".join(words[:8])) if words else []
        if hits:
            evidence = [{"text": m["text"] or "", "who": m.get("party_label") or m.get("author_person") or "",
                         "at": m["at"][11:16]} for m in hits[:8]]
            ai_text = llm.answer(q, evidence, lang)
            if ai_text:
                cites = [{"event": m["id"], "at": m["at"], "source": m["source"], "span": (m["text"] or "")[:200]}
                         for m in hits[:8]]
                return {"answer": ai_text, "citations": cites, "lang": lang, "mode": f"ai:{llm.model}",
                        "as_of": local(asof), "caveat": T[lang]["caveat"].format(t=local(asof)[11:16]) +
                        " Answer written by AI from the cited messages only."}
    mentions = grid.find_mentions(q)
    subjects = set()
    for m in mentions:
        if m.kind == "circuit":
            subjects |= {f"circuit:{c}" for c in m.ids}
        else:
            subjects |= {f"site:{s}" for s in m.ids}
    preds = {p for i in intents for p in FAMILY_OF.get(i, ())}
    facts = [f for f in snap["facts"].values() if f["current"] and (
        f["subject"] in subjects or f["predicate"] in preds or
        ("customers" in preds and f["predicate"].startswith("customers_")))]
    if subjects:
        facts = [f for f in facts if f["subject"] in subjects] or facts
    how_many = bool(re.search(r"how many|hoeveel|combien|number of|aantal|nombre", q, re.I))
    facts.sort(key=lambda f: (
        0 if (f["scope"] in (None, "total") and f["predicate"] in ("customers_affected", "fire_count")) else 1,
        0 if (how_many and f["predicate"] in ("fire_count", "customers_affected")) else 1,
        -(f["current"]["confidence"]["score"] if f["current"]["confidence"] else 0), -f["last_t"]))
    lines, cites = [], []
    for f in facts[:5]:
        cur = f["current"]
        scope = f" ({f['scope']})" if f["scope"] and f["scope"] != "total" else ""
        name = f["predicate_label"] if f["subject_type"] == "topic" else f"{f['subject_label']} · {f['predicate_label']}"
        lines.append(f"**{name}{scope}** — {t['cur']}: **{cur['value']}** "
                     f"({t['since']} {cur['since'][11:16]}, {t['by']} {cur['party']}, {t['conf']} "
                     f"{cur['confidence']['score']}/100) [{len(cites) + 1}]")
        cites.append(cur["cite"])
        older = [v for v in f["versions"] if v["value"] != cur["value"]]
        if older:
            lines.append(f"  - {t['hist']}: " + "; ".join(f"{v['value']} ({v['at'][11:16]}, {v['party']})" for v in older[-3:]))
        for c in f["conflicts"]:
            if c["status"] == "open":
                lines.append(f"  - {t['conflict']}: {c['claim']['value']} ({c['claim']['party']}) — {c['reason']} [{len(cites) + 1}]")
                cites.append(c["claim"]["cite"])
        if "who" in intents:
            cells = [c for k, c in snap["awareness"]["cells"].items() if c["key"] == f["key"]]
            if cells:
                lab = {p["key"]: p["label"] for p in snap["awareness"]["parties"]}
                lines.append(f"  - {t['aware']}: " + "; ".join(f"{lab.get(c['party'], c['party'])}: {c['label']}" for c in cells[:10]))
    if not facts and "conflicts" in intents:
        for c in svc.conflicts(sid, asof)["conflicts"][:5]:
            lines.append(f"- {c['subject_label']} · {c['predicate_label']}: {c['claim']['value']} vs {c['reference']['value']} "
                         f"({c['status']}) — {c['reason']} [{len(cites) + 1}]")
            cites.append(c["claim"]["cite"])
    if not facts and "actions" in intents:
        for a in [a for a in svc.actions(sid, asof) if a["status"] not in ("closed",)][-6:]:
            lines.append(f"- {a['at'][11:16]} {a['text']} — {a['owner']} — {a['status']} [{len(cites) + 1}]")
            cites.append({"event": a["event"], "at": a["at"], "source": "logging"})
    if not facts and "reporting" in intents:
        for r in svc.reporting(sid, asof)["rows"]:
            lines.append(f"- {r['audience']}: {r['status']}; {r['requirement']} [{len(cites) + 1}]")
            cites.append({"event": r["evidence"][0]["event"], "at": r["evidence"][0]["at"]})
    if not lines and "summary" in intents:
        for i in [i for i in snap["incidents"] if not i["workstream"] and i["n_claims"]][:5]:
            f0 = i["facts"][0] if i["facts"] else None
            lines.append(f"- {i['label']} ({i['level']}): " + (f"{f0['label']} = {f0['value']} [{len(cites) + 1}]" if f0 else ""))
            if f0:
                cites.append(f0["cite"])
    mode = "graph"
    if not lines:
        words = [w for w in re.findall(r"[\wÀ-ÿ.-]{3,}", q) if w.lower() not in _STOP]
        hits = svc.search(sid, asof, " OR ".join(words[:8])) if words else []
        if hits and llm is not None:
            evidence = [{"text": m["text"] or "", "who": m.get("party_label") or m.get("author_person") or "",
                         "at": m["at"][11:16]} for m in hits[:8]]
            ai_text = llm.answer(q, evidence, lang)
            if ai_text:
                cites = [{"event": m["id"], "at": m["at"], "source": m["source"], "span": (m["text"] or "")[:200]}
                         for m in hits[:8]]
                return {"answer": ai_text, "citations": cites, "lang": lang, "mode": f"ai:{llm.model}",
                        "as_of": local(asof), "caveat": t["caveat"].format(t=local(asof)[11:16]) +
                        " Answer written by AI from the cited messages only."}
        if hits:
            mode = "search"
            lines.append(t["related"])
            for m in hits[:5]:
                lines.append(f"- {m['at'][11:16]} {m.get('party_label') or ''} ({m['source']}): "
                             f"\"{(m['text'] or '')[:160]}\" [{len(cites) + 1}]")
                cites.append({"event": m["id"], "at": m["at"], "source": m["source"], "span": (m["text"] or "")[:200]})
    if not lines:
        return {"answer": INSUFFICIENT[lang], "citations": [], "lang": lang, "mode": "none", "as_of": local(asof)}
    answer = "\n".join(lines)
    if llm is not None and mode == "graph" and lang != "en":
        phrased = llm.phrase(q, answer, cites, lang)
        if phrased:
            answer, mode = phrased, f"graph+ai:{llm.model}"
    return {"answer": answer, "citations": cites, "lang": lang, "mode": mode, "as_of": local(asof),
            "caveat": t["caveat"].format(t=local(asof)[11:16])}


_STOP = {"what", "wat", "quoi", "the", "het", "les", "des", "and", "een", "une", "est", "is", "are", "zijn", "sont",
         "how", "hoe", "comment", "many", "veel", "combien", "who", "wie", "qui", "was", "were", "did", "does", "now",
         "nu", "maintenant", "there", "er", "van", "for", "voor", "pour", "with", "met", "avec", "about", "over",
         "why", "waarom", "pourquoi", "explain", "happened", "problem", "probleem", "problème", "come"}
