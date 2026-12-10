"""Handover brief and graph-constrained Q&A. Local, cited, informational only."""
from __future__ import annotations

import re
from typing import Any

from .claims import PREDICATES
from .grid import Grid
from .service import INSUFFICIENT, Service, hm, local
from .names import plain, plain_in, question_lang, sentence, short, value_in

H = {
    "en": {"title": "Shift handover", "line": "Bottom line", "ver": "Key facts", "unc": "Not confirmed yet", "att": "What needs attention",
           "corr": "Corrected", "act": "Open actions (as logged)", "gaps": "Who may have old information",
           "rep": "Authorities and partners", "chg": "What changed since", "cit": "Sources", "none": "Nothing to report.",
           "ctx": "Grid and market context", "owner_unknown": "owner not stated",
           "notice": "EXERCISE — synthetic data. Written automatically from the original messages at {t}. For information only; nothing has been sent."},
    "nl": {"title": "Overdracht", "line": "Kort gezegd", "ver": "Belangrijkste feiten", "unc": "Nog niet bevestigd",
           "att": "Wat aandacht vraagt", "corr": "Gecorrigeerd", "act": "Open acties (zoals gelogd)",
           "gaps": "Wie mogelijk oude informatie heeft", "rep": "Overheden en partners", "chg": "Wat veranderde sinds",
           "cit": "Bronnen", "none": "Niets te melden.", "ctx": "Net- en marktcontext", "owner_unknown": "eigenaar niet vermeld",
           "notice": "OEFENING — synthetische data. Automatisch opgesteld uit de originele berichten om {t}. Louter informatief; er is niets verzonden."},
    "fr": {"title": "Passage de relais", "line": "En bref", "ver": "Faits principaux", "unc": "Pas encore confirmé",
           "att": "Ce qui demande attention", "corr": "Corrigé", "act": "Actions ouvertes (telles que loguées)",
           "gaps": "Qui a peut-être une ancienne information", "rep": "Autorités et partenaires", "chg": "Ce qui a changé depuis",
           "cit": "Sources", "none": "Rien à signaler.", "ctx": "Contexte réseau et marché", "owner_unknown": "responsable non indiqué",
           "notice": "EXERCICE — données synthétiques. Rédigé automatiquement à partir des messages originaux à {t}. Purement informatif ; rien n'a été envoyé."},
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


def handover(svc: Service, sid: str, asof: int, since: int | None = None, lang: str = "en",
             public: dict | None = None, ai=None) -> dict[str, Any]:
    h = H.get(lang, H["en"])
    since = since if since is not None else asof - 60 * 60000
    from .simple import ref_chain, situation, sv
    snap = svc.snapshot(sid, asof)
    sit = situation(svc, sid, asof)
    cits = Citations()
    facts = [f for f in snap["facts"].values() if f["current"]]
    claims = snap["claims"]
    said = lambda f: sentence(f, sv(claims.get(f["current"]["claim"])), "en")
    md = [f"# {h['title']} — {sit['name']}", "", f"*{h['notice'].format(t=hm(asof))}*", "",
          f"**{h['line']} ({hm(asof)}):** {sit['bottom_line']['text']}", ""]

    md.append(f"## {h['att']}")
    for a in sit["attention"]:
        md.append(f"- **{a['title']}.** {a['text']} {cits.ref(a.get('cite'))}")
        if a.get("next"):
            md.append(f"  - Suggested check: {a['next']}")
    if not sit["attention"]:
        md.append(f"- {h['none']}")

    # key facts: what is on the screen, then the best-confirmed facts about places
    keys = [x["key"] for x in sit["tiles"]]
    sure = sorted((f for f in facts if f["status"] == "corroborated" and f["predicate"] != "installed_capacity"), key=lambda f: -f["last_t"])
    main = [f for f in facts if f["key"] in keys] + [f for f in sure if f["key"] not in keys][:6]
    main.sort(key=lambda f: keys.index(f["key"]) if f["key"] in keys else 99)
    md += ["", f"## {h['ver']}"] + ([f"- {said(f)} {f['current']['since'][11:16]}, {short(f['current']['party'])} {cits.ref(f['current']['cite'])}"
                                     for f in main] or [f"- {h['none']}"])
    unsure = [f for f in facts if f["status"] in ("uncertain", "reported") and f["key"] not in keys and f["predicate"] != "restoration_eta"
              and f["predicate"] != "installed_capacity"]
    md += ["", f"## {h['unc']}"] + ([f"- {said(f)} Only from {short(f['current']['party'])}. {cits.ref(f['current']['cite'])}"
                                     for f in sorted(unsure, key=lambda f: -f["last_t"])[:5]] or [f"- {h['none']}"])

    # what changed: corrections and new values since the last brief
    changed = []
    for f in facts:
        chain = ref_chain(claims, f["key"])
        for old, new in zip(chain, chain[1:]):
            if new["ref_from_t"] > since and f["predicate"] not in ("installed_capacity",):
                changed.append((new["ref_from_t"], f, old, new))
    changed.sort(key=lambda x: -x[0])
    md += ["", f"## {h['chg']} {hm(since)}"] + ([f"- {hm(t)} {sentence(f, sv(new), 'en')} Before: {sv(old)}. {cits.ref({'event': new['event_id'], 'at': local(new['t']), 'source': new.get('source'), 'span': new.get('span')})}"
                                                 for t, f, old, new in changed[:8]] or [f"- {h['none']}"])

    acts = [a for a in svc.actions(sid, asof) if a["status"] not in ("closed", "info")]
    md += ["", f"## {h['act']}"]
    md += [f"- {a['at'][11:16]} {a['text']} — {short(a['owner']) if a['owner_known'] else h['owner_unknown']} "
           f"{cits.ref({'event': a['event'], 'at': a['at'], 'source': 'logging'})}" for a in acts[-8:]] or [f"- {h['none']}"]

    md += ["", f"## {h['gaps']}"]
    parties = {p["key"]: p["label"] for p in snap["awareness"]["parties"]}
    old = {}
    for c in snap["awareness"]["stale"]:
        f = snap["facts"].get(c["key"])
        if f and f["current"]:
            old.setdefault(short(parties.get(c["party"], c["party"])), []).append((c, f))
    from .simple import label as plain_label
    md += [f"- **{who}**: " + "; ".join(f"{plain_label(f).lower()} {c['value_seen']} → {sv(claims.get(f['current']['claim']))}" for c, f in cs[:2])
           + f" {cits.ref({'event': cs[0][0]['via'], 'at': cs[0][0]['at']})}" for who, cs in list(old.items())[:8]] or [f"- {h['none']}"]

    md += ["", f"## {h['rep']}"]
    rep = svc.reporting(sid, asof)
    md += [f"- **{plain(r['audience'])}**: " + (f"notified {r['first_notified'][11:16]}" if r["first_notified"] else r["status"])
           + (f", receipt confirmed by {', '.join(short(a['party']) for a in r['acknowledged'])}" if r["acknowledged"] else ", no receipt seen")
           + (f". ⚠ {r['anomalies'][0]}" if r["anomalies"] else "")
           + f" {cits.ref({'event': r['evidence'][0]['event'], 'at': r['evidence'][0]['at']}) if r['evidence'] else ''}"
           for r in rep["rows"]] or [f"- {h['none']}"]

    from .exercise_context import handover_paragraph
    md += ["", f"## {h['ctx']}"] + [f"- {x}" for x in handover_paragraph(svc, sid, asof, since)]
    if public is not None:
        from .public.appendix import appendix_lines
        md += [""] + appendix_lines(public)

    from .report import translated
    md, by_ai = translated(md, lang, ai)
    md += ["", f"## {h['cit']}"]
    md += [f"[{n}] {c.get('at', '')[11:16] if c.get('at') else ''} {c.get('source') or ''} `{c['event']}`"
           + (f" — \"{(c.get('span') or '')[:120]}\"" if c.get("span") else "") for n, c in enumerate(cits.items, 1)]
    return {"markdown": "\n".join(md), "as_of": local(asof), "since": local(since), "lang": lang,
            "citations": cits.items, "exercise": True, "translated_by_ai": by_ai}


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


GENERAL = (
    ("check", r"old (info|number|figure|data|value)|outdated|out of date|needs? (my )?attention|should (i|we) (check|do|know)|what.s wrong|"
              r"wrong (info|number)|oude (info|cijfer|waarde)|verouderd|aandacht|moet(en)? (ik|we) (doen|weten|nakijken)|"
              r"ancienne|périmé|attention|dois-je|faut-il|à vérifier"),
    ("changes", r"what.*(chang|new\b)|latest|recent|veranderd|gewijzigd|nieuw|laatste|changé|nouveau|récent|dernièr"),
    ("overview", r"what.?s (going on|happening)|what is (going on|happening|the situation)|situation|summary|overview|status report|brief me|"
                 r"wat gebeurt er|stand van zaken|samenvatting|overzicht|situatie|que se passe|résumé|point de la situation"),
)


def _general(svc: Service, sid: str, asof: int, q: str, w: dict) -> tuple[list[str], list[dict]] | None:
    """Questions about the whole situation: what needs attention, what changed, what is going on."""
    kind = next((k for k, rx in GENERAL if re.search(rx, q, re.I)), None)
    if not kind:
        return None
    from .simple import situation
    s = situation(svc, sid, asof)
    lines, cites = [], []
    if kind == "check":
        for a in s["attention"]:
            cites.append(a["cite"]) if a.get("cite") else None
            lines.append(f"**{a['title']}.** {a['text']}" + (f" [{len(cites)}]" if a.get("cite") else ""))
            lines.append(f"  - Suggested check: {a['next']}")
        lines = lines or [w["nothing"]]
    elif kind == "changes":
        for x in s["feed"][:4]:
            cites.append(x["cite"])
            lines.append(f"{x['at']} — {x['text']} [{len(cites)}]")
        lines = lines or [w["none_new"]]
    else:
        lines.append(s["bottom_line"]["text"])
        for x in s["tiles"]:
            lines.append(f"  - {x['label']}: **{x['value']}** ({x['status_text'].lower()})")
    return lines, cites


def ask(svc: Service, grid: Grid, sid: str, asof: int, question: str, lang: str | None = None,
        llm=None) -> dict[str, Any]:
    q = (question or "").strip()[:500]
    lang = lang if lang in ("en", "nl", "fr") else question_lang(q)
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
        0 if (f["scope"] in (None, "total") and (f["predicate"] == "customers_affected" or (f["predicate"] == "fire_count" and how_many)))
        else 2 if f["predicate"] in ("installed_capacity", "fire_count") else 1,
        0 if (how_many and f["predicate"] in ("fire_count", "customers_affected")) else 1,
        -(f["current"]["confidence"]["score"] if f["current"]["confidence"] else 0), -f["last_t"]))
    uniq, seen_v = [], set()
    for f in facts:                                   # the same value for the same place once
        k = (f["predicate"], f["subject_label"] if f["subject_type"] != "topic" else "", f["scope"], f["current"]["value"])
        if k not in seen_v:
            seen_v.add(k)
            uniq.append(f)
    facts = uniq
    lines, cites = [], []
    w = WORDS[lang]
    if not facts or (not preds and not subjects):
        g = _general(svc, sid, asof, q, w)
        if g:
            lines, cites = g
            answer, mode = "\n".join(lines), "graph"
            translated = llm.translate(lines, lang) if llm is not None and lang != "en" else None
            if translated:
                answer, mode = "\n".join(translated), f"graph+ai:{llm.model}"
            return {"answer": answer, "citations": cites, "lang": lang, "mode": mode, "as_of": local(asof),
                    "caveat": t["caveat"].format(t=local(asof)[11:16])}
    for f in facts[:5]:
        cur = f["current"]
        ref = snap["claims"].get(cur["claim"]) or {}
        from .simple import ref_chain, sv
        n_ind = cur["confidence"]["independent_sources"] if cur["confidence"] else 0
        conf = w["confirmed" if n_ind > 1 else "confirmed1"].format(n=n_ind) if n_ind else w["single"]
        if ref.get("modality") == "estimate":
            conf = w["estimate"]
        val = sv(ref) if ref else cur["value"]
        lines.append(f"{sentence(f, val, lang)} {w['by']} {plain_in(cur['party'], lang)} {w['at']} {cur['since'][11:16]}, "
                     f"{conf}. [{len(cites) + 1}]")
        cites.append(cur["cite"])
        chain = [c for c in ref_chain(snap["claims"], f["key"]) if sv(c) != val] if ref else []
        if chain:
            lines.append(f"  - {w['before']}: {value_in(sv(chain[-1]), lang)} ({hm(chain[-1]['t'])})")
        for c in f["conflicts"]:
            if c["status"] == "open":
                wrong = sv(snap["claims"].get(c["claim"]["id"])) if c["claim"]["id"] in snap["claims"] else c["claim"]["value"]
                lines.append(f"  - {w['but'].format(who=plain_in(c['claim']['party'], lang), v=value_in(wrong, lang))} [{len(cites) + 1}]")
                cites.append(c["claim"]["cite"])
        if "who" in intents:
            cells = [c for k, c in snap["awareness"]["cells"].items() if c["key"] == f["key"]]
            if cells:
                lab = {p["key"]: p["label"] for p in snap["awareness"]["parties"]}
                old_ones = [plain_in(lab.get(c["party"], c["party"]), lang) for c in cells if c["status"] == "outdated"]
                ok_ones = [plain_in(lab.get(c["party"], c["party"]), lang) for c in cells if c["status"] != "outdated"]
                if old_ones:
                    lines.append(f"  - ⚠ {w['old']}: " + ", ".join(old_ones[:8]))
                if ok_ones:
                    lines.append(f"  - {w['ok']}: " + ", ".join(ok_ones[:10]))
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
    if llm is not None and mode == "graph" and lang != "en" and not facts:   # facts are already in the asked language
        phrased = llm.phrase(q, answer, cites, lang)
        if phrased:
            answer, mode = phrased, f"graph+ai:{llm.model}"
    return {"answer": answer, "citations": cites, "lang": lang, "mode": mode, "as_of": local(asof),
            "caveat": t["caveat"].format(t=local(asof)[11:16])}


WORDS = {
    "en": {"by": "Reported by", "at": "at", "confirmed": "confirmed by {n} other sources", "confirmed1": "confirmed by 1 other source",
           "single": "one source so far", "estimate": "this is an estimate", "before": "Before that",
           "but": "⚠ But {who} says {v}", "old": "May still have the old value", "ok": "Have the current value",
           "nothing": "Nothing needs attention right now: everyone has the same picture.",
           "none_new": "Nothing has changed yet."},
    "nl": {"by": "Gemeld door", "at": "om", "confirmed": "bevestigd door {n} andere bronnen", "confirmed1": "bevestigd door 1 andere bron",
           "single": "voorlopig één bron", "estimate": "dit is een schatting", "before": "Daarvoor",
           "but": "⚠ Maar {who} zegt {v}", "old": "Hebben mogelijk nog de oude waarde", "ok": "Hebben de huidige waarde",
           "nothing": "Niets vraagt nu aandacht: iedereen heeft hetzelfde beeld.",
           "none_new": "Er is nog niets veranderd."},
    "fr": {"by": "Signalé par", "at": "à", "confirmed": "confirmé par {n} autres sources", "confirmed1": "confirmé par 1 autre source",
           "single": "une seule source pour l'instant", "estimate": "c'est une estimation", "before": "Avant cela",
           "but": "⚠ Mais {who} dit {v}", "old": "Ont peut-être encore l'ancienne valeur", "ok": "Ont la valeur actuelle",
           "nothing": "Rien ne demande d'attention : tout le monde a la même image.",
           "none_new": "Rien n'a encore changé."},
}

_STOP = {"what", "wat", "quoi", "the", "het", "les", "des", "and", "een", "une", "est", "is", "are", "zijn", "sont",
         "how", "hoe", "comment", "many", "veel", "combien", "who", "wie", "qui", "was", "were", "did", "does", "now",
         "nu", "maintenant", "there", "er", "van", "for", "voor", "pour", "with", "met", "avec", "about", "over",
         "why", "waarom", "pourquoi", "explain", "happened", "problem", "probleem", "problème", "come"}
