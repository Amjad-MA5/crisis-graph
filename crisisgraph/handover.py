"""The shift handover: what the next team needs to know, with numbered sources. Nothing is sent."""
from __future__ import annotations

import re
from typing import Any

from .ask import power_answer
from .names import sentence, short
from .service import Service, hm, local
from .situation import situation
from .wording import ref_chain, sv

H = {
    "en": {"quiet": "Notified, no reply seen yet", "check": "Suggested check", "title": "Shift handover", "line": "Bottom line", "ver": "Key facts", "unc": "Not confirmed yet", "att": "What needs attention",
           "corr": "Corrected", "act": "Open actions (as logged)", "gaps": "Who may have old information",
           "rep": "Authorities and partners", "chg": "What changed since", "cit": "Sources", "none": "Nothing to report.",
           "ctx": "Grid and market context", "owner_unknown": "owner not stated",
           "notice": "EXERCISE — synthetic data. Written automatically from the original messages at {t}. For information only; nothing has been sent."},
    "nl": {"quiet": "Verwittigd, nog geen antwoord gezien", "check": "Voorgestelde controle", "title": "Overdracht", "line": "Kort gezegd", "ver": "Belangrijkste feiten", "unc": "Nog niet bevestigd",
           "att": "Wat aandacht vraagt", "corr": "Gecorrigeerd", "act": "Open acties (zoals gelogd)",
           "gaps": "Wie mogelijk oude informatie heeft", "rep": "Overheden en partners", "chg": "Wat veranderde sinds",
           "cit": "Bronnen", "none": "Niets te melden.", "ctx": "Net- en marktcontext", "owner_unknown": "eigenaar niet vermeld",
           "notice": "OEFENING — synthetische data. Automatisch opgesteld uit de originele berichten om {t}. Louter informatief; er is niets verzonden."},
    "fr": {"quiet": "Avertis, pas encore de réponse", "check": "Vérification suggérée", "title": "Passage de relais", "line": "En bref", "ver": "Faits principaux", "unc": "Pas encore confirmé",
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
            md.append(f"  - {h['check']}: {a['next']}")
    if not sit["attention"]:
        md.append(f"- {h['none']}")

    # key facts: what is on the screen, then the best-confirmed facts about places
    keys = [x["key"] for x in sit["tiles"]]
    sure = sorted((f for f in facts if f["status"] == "corroborated" and f["predicate"] != "installed_capacity"
                   and not f["predicate"].startswith("customers_") and not (f["predicate"] == "restoration_eta" and f["current"]["raw"] <= hm(asof))), key=lambda f: -f["last_t"])
    main = [f for f in facts if f["key"] in keys] + [f for f in sure if f["key"] not in keys][:6]
    main.sort(key=lambda f: keys.index(f["key"]) if f["key"] in keys else 99)
    md += ["", f"## {h['ver']}"] + ([f"- {said(f)} {f['current']['since'][11:16]}, {short(f['current']['party'])} {cits.ref(f['current']['cite'])}"
                                     for f in main] or [f"- {h['none']}"])
    power = power_answer(snap, "en")
    if power and power[0]:
        for line in power[0]:
            for n in re.findall(r"\[(\d+)\]", line):
                line = line.replace(f"[{n}]", cits.ref(power[1][int(n) - 1]))
            md.append(("" if line.startswith("  -") else "- ") + line)
    unsure = [f for f in facts if f["status"] in ("uncertain", "reported") and f["key"] not in keys and f["predicate"] != "restoration_eta"
              and f["predicate"] != "installed_capacity" and not f["predicate"].startswith("customers_")]
    md += ["", f"## {h['unc']}"] + ([f"- {said(f)} Only from {short(f['current']['party'])}. {cits.ref(f['current']['cite'])}"
                                     for f in sorted(unsure, key=lambda f: -f["last_t"])[:5]] or [f"- {h['none']}"])

    # what changed: corrections and new values since the last brief
    changed = []
    for f in facts:
        chain = ref_chain(claims, f["key"])
        for old, new in zip(chain, chain[1:]):
            if new["ref_from_t"] > since and f["predicate"] not in ("installed_capacity", "customers_without_power"):
                changed.append((new["ref_from_t"], f, old, new))
    changed.sort(key=lambda x: -x[0])
    md += ["", f"## {h['chg']} {hm(since)}"] + ([f"- {hm(t)} {sentence(f, sv(new), 'en')} Before: {sv(old)}. {cits.ref({'event': new['event_id'], 'at': local(new['t']), 'source': new.get('source'), 'span': new.get('span')})}"
                                                 for t, f, old, new in changed[:8]] or [f"- {h['none']}"])

    acts = [a for a in svc.actions(sid, asof) if a["status"] not in ("closed", "info")]
    md += ["", f"## {h['act']}"]
    from .report import in_language
    acts = acts[-8:]
    texts = in_language([a["text"] for a in acts], lang, ai)
    act_lines = [f"- {a['at'][11:16]} {x} — {short(a['owner']) if a['owner_known'] else h['owner_unknown']} "
                 f"{cits.ref({'event': a['event'], 'at': a['at'], 'source': 'logging'})}" for a, x in zip(acts, texts)]
    md += act_lines or [f"- {h['none']}"]

    md += ["", f"## {h['gaps']}"]
    parties = {p["key"]: p["label"] for p in snap["awareness"]["parties"]}
    old = {}
    for c in snap["awareness"]["stale"]:
        f = snap["facts"].get(c["key"])
        if f and f["current"] and f["predicate"] in ("customers_affected", "fire_count", "load_shedding", "cyber_attribution",
                                                   "offshore_loss", "pv_loss"):
            old.setdefault(short(parties.get(c["party"], c["party"])), []).append((c, f))
    from .wording import label as plain_label
    md += [f"- **{who[:1].upper() + who[1:]}**: " + "; ".join(f"{plain_label(f)}: {c['value_seen'].replace(' customers', '')} → {sv(claims.get(f['current']['claim'])).replace(' customers', '')}" for c, f in cs[:2])
           + f" {cits.ref({'event': cs[0][0]['via'], 'at': cs[0][0]['at']})}" for who, cs in list(old.items())[:8]] or [f"- {h['none']}"]

    md += ["", f"## {h['rep']}"]
    rep = svc.reporting(sid, asof)
    quiet = [r for r in rep["rows"] if r["first_notified"] and not r["acknowledged"] and not r["anomalies"]]
    if quiet:
        md.append(f"- **{h['quiet']}:** {', '.join(short(r['audience']) + ' (' + r['first_notified'][11:16] + ')' for r in quiet)} "
                  f"{cits.ref({'event': quiet[0]['evidence'][0]['event'], 'at': quiet[0]['evidence'][0]['at']})}")
    md += [f"- **{short(r['audience'])}**: " + (f"notified {r['first_notified'][11:16]}" if r["first_notified"] else "mentioned, no message seen")
           + (", receipt confirmed" if r["acknowledged"] else "") + (f". ⚠ {r['anomalies'][0]}" if r["anomalies"] else "")
           + f" {cits.ref({'event': r['evidence'][0]['event'], 'at': r['evidence'][0]['at']}) if r['evidence'] else ''}"
           for r in rep["rows"] if r not in quiet] or ([] if quiet else [f"- {h['none']}"])

    from .exercise_context import handover_paragraph
    md += ["", f"## {h['ctx']}"] + [f"- {x}" for x in handover_paragraph(svc, sid, asof, since)]
    if public is not None:
        from .public.appendix import appendix_lines
        md += [""] + appendix_lines(public)

    from .report import translated
    md, by_ai = translated(md, lang, ai, act_lines if texts != [a["text"] for a in acts] else [])
    md += ["", f"## {h['cit']}"]
    md += [f"[{n}] {c.get('at', '')[11:16] if c.get('at') else ''} {c.get('source') or ''} `{c['event']}`"
           + (f" — \"{(c.get('span') or '')[:120]}\"" if c.get("span") else "") for n, c in enumerate(cits.items, 1)]
    sections = ["issues", "facts", "unconfirmed", "changes", "actions", "stale", "comms", "context",
                *(["public"] if public is not None else []), "sources"]
    return {"markdown": "\n".join(md), "as_of": local(asof), "since": local(since), "lang": lang, "sections": sections,
            "urgency": [a["urgency"] for a in sit["attention"]],
            "citations": cits.items, "exercise": True, "translated_by_ai": by_ai}
