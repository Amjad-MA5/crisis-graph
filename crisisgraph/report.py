"""One-page management report (executives, NCCN/FOD liaison): built from the same as-of graph as the
screen. The opening summary is drafted by the AI when one is configured (guarded: only given facts,
no new numbers, citations kept) and otherwise assembled from the facts. Informational: nothing is sent."""
from __future__ import annotations

from typing import Any

from .brief import Citations
from .experts import effective
from .experts import label as expert_label
from .service import Service, hm, local
from .simple import situation, sv

T = {
    "en": {"title": "Management report", "status": "Status", "summary": "Summary", "figures": "Key figures",
           "changes": "Since the last report", "issues": "Open issues", "comms": "Authorities and partners",
           "next": "Expected next", "actions": "Open actions (as logged)", "human": "Expert input", "sources": "Sources",
           "none": "Nothing to report.", "ai": "Summary drafted by AI ({m}) from the facts below — check before use.",
           "tpl": "Summary assembled from the facts below.", "notice": "EXERCISE — synthetic data. Informational; "
           "generated {t} from the evidence graph. Nothing has been sent.", "owner_unknown": "owner not stated",
           "acked": "acknowledged by", "noack": "no acknowledgment evidenced"},
    "nl": {"title": "Managementrapport", "status": "Status", "summary": "Samenvatting", "figures": "Kerncijfers",
           "changes": "Sinds het vorige rapport", "issues": "Open punten", "comms": "Overheden en partners",
           "next": "Verwacht", "actions": "Open acties (zoals gelogd)", "human": "Inbreng van experts",
           "sources": "Bronnen", "none": "Niets te melden.",
           "ai": "Samenvatting opgesteld door AI ({m}) op basis van de feiten hieronder — controleer vóór gebruik.",
           "tpl": "Samenvatting samengesteld uit de feiten hieronder.", "notice": "OEFENING — synthetische data. "
           "Informatief; opgemaakt {t} uit de bewijsgraaf. Er is niets verzonden.", "owner_unknown": "eigenaar niet vermeld",
           "acked": "bevestigd door", "noack": "geen ontvangstbevestiging"},
    "fr": {"title": "Rapport de direction", "status": "Statut", "summary": "Résumé", "figures": "Chiffres clés",
           "changes": "Depuis le dernier rapport", "issues": "Points ouverts", "comms": "Autorités et partenaires",
           "next": "Attendu", "actions": "Actions ouvertes (telles que loguées)", "human": "Apport des experts",
           "sources": "Sources", "none": "Rien à signaler.",
           "ai": "Résumé rédigé par IA ({m}) à partir des faits ci-dessous — à vérifier avant usage.",
           "tpl": "Résumé assemblé à partir des faits ci-dessous.", "notice": "EXERCICE — données synthétiques. "
           "Informatif ; généré {t} à partir du graphe de preuves. Rien n'a été envoyé.",
           "owner_unknown": "responsable non indiqué", "acked": "accusé par", "noack": "pas d'accusé de réception"},
}


def management_report(svc: Service, sid: str, asof: int, lang: str = "en", since: int | None = None,
                      ai=None) -> dict[str, Any]:
    t = T.get(lang, T["en"])
    since = since if since is not None else asof - 60 * 60000
    sit = situation(svc, sid, asof)
    prev = situation(svc, sid, since) if since > svc.scenario(sid)["start_t"] else None
    prev_vals = {x["key"]: x["value"] for x in (prev["tiles"] if prev else [])}
    snap = svc.snapshot(sid, asof)
    cits = Citations()
    facts_for_ai: list[str] = []
    md = [f"# {t['title']} — {sit['name']}", "", f"*{t['notice'].format(t=local(asof))}*", ""]

    # status line
    status = "; ".join(f"{x['label']}: {x['value']}" for x in sit["tiles"][:3]) or t["none"]
    md += [f"**{t['status']} {hm(asof)}:** {status}.", ""]

    # key figures (with how sure, and the trend since the last report)
    fig = []
    for x in sit["tiles"]:
        f = snap["facts"].get(x["key"])
        c = cits.ref(f["current"]["cite"]) if f and f.get("current") else ""
        was = prev_vals.get(x["key"])
        trend = f" (was {was})" if was and was != x["value"] else ""
        fig.append(f"- **{x['label']}:** {x['value']}{trend} — {x['status_text']} {c}")
        facts_for_ai.append(f"{x['label']}: {x['value']}{trend}; {x['status_text']} {c}")

    # open issues
    issues = []
    for a in sit["attention"]:
        c = cits.ref(a.get("cite")) if a.get("cite") else ""
        issues.append(f"- **{a['title']}** — {a['text']} {c}")
        facts_for_ai.append(f"Open issue: {a['title']}. {a['text']} {c}")
    if sit["n_attention"] > len(sit["attention"]):
        issues.append(f"- … +{sit['n_attention'] - len(sit['attention'])}")

    # changes since the last report
    changes = [f"- {x['at']} {x['text']} {cits.ref(x['cite'])}" for x in sit["feed"] if x["t"] > since][:8]
    facts_for_ai += [f"Change at {x['at']}: {x['text']}" for x in sit["feed"] if x["t"] > since][:5]

    # authorities and partners
    comms = []
    for r in svc.reporting(sid, asof)["rows"]:
        ack = (f"{t['acked']} {', '.join(a['party'] for a in r['acknowledged'])}" if r["acknowledged"] else t["noack"])
        when = f" {r['first_notified'][11:16]}" if r.get("first_notified") else ""
        comms.append(f"- **{r['audience']}**: {r['status']}{when}; {ack} {cits.ref({'event': r['evidence'][0]['event'], 'at': r['evidence'][0]['at']})}")
    # expected next: restoration times
    nxt = []
    for f in snap["facts"].values():
        if f["predicate"] == "restoration_eta" and f["current"]:
            nxt.append(f"- {f['subject_label']}: {f['current']['value']} ({f['current']['party']}) {cits.ref(f['current']['cite'])}")
            facts_for_ai.append(f"Expected: {f['subject_label']} back around {f['current']['value']} {cits.ref(f['current']['cite'])}")
    acts = [a for a in svc.actions(sid, asof) if a["status"] not in ("closed", "info") and a["kind"] == "ACTIES"][-6:]
    act_lines = [f"- {a['text']} — {a['owner'] if a['owner_known'] else t['owner_unknown']} ({a['status']})" for a in acts]

    # expert input
    eff = effective(svc.store.annotations(sid, asof))
    human = [f"- {hm(a['t'])} {expert_label(a)}: {a['key'].split('|')[1] if '|' in a['key'] else a['key']}"
             + (f" = {a['value']}" if a.get("value") else "") + (f" — “{a['note']}”" if a.get("note") else "")
             for a in eff["all"] if a["kind"] != "withdraw" and a["id"] not in eff["withdrawn"]]
    facts_for_ai += [f"Expert input: {h[2:]}" for h in human[:4]]

    # summary: AI draft if available and grounded, else assembled
    summary, by_ai = None, False
    if ai is not None and getattr(ai, "name", "rules") != "rules" and facts_for_ai:
        summary = ai.draft(facts_for_ai, lang)
        by_ai = summary is not None
    if not summary:
        top = "; ".join(f"{x['label']}: {x['value']} ({x['status_text']})" for x in sit["tiles"][:3])
        summary = (f"{hm(asof)}: {top}." if top else t["none"]) + \
                  (f" {sit['n_attention']} open issue(s) need attention." if sit["n_attention"] else "")
    md += [f"## {t['summary']}", summary, "", f"*{t['ai'].format(m=getattr(ai, 'model', '')) if by_ai else t['tpl']}*", ""]
    md += [f"## {t['figures']}"] + (fig or [f"- {t['none']}"])
    md += ["", f"## {t['changes']} {hm(since)}"] + (changes or [f"- {t['none']}"])
    md += ["", f"## {t['issues']}"] + (issues or [f"- {t['none']}"])
    md += ["", f"## {t['comms']}"] + (comms or [f"- {t['none']}"])
    md += ["", f"## {t['next']}"] + (nxt + act_lines or [f"- {t['none']}"])
    if human:
        md += ["", f"## {t['human']}"] + human
    md += ["", f"## {t['sources']}"]
    md += [f"[{n}] {(c.get('at') or '')[11:16]} {c.get('source') or ''} `{c['event']}`"
           + (f" — \"{(c.get('span') or '')[:110]}\"" if c.get("span") else "") for n, c in enumerate(cits.items, 1)]
    return {"markdown": "\n".join(md), "citations": cits.items, "summary_by_ai": by_ai,
            "ai": getattr(ai, "model", None) if by_ai else None, "as_of": local(asof), "since": local(since),
            "lang": lang, "exercise": True}
