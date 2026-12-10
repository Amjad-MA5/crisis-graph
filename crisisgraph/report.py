"""One-page management report (executives, NCCN/FOD liaison): built from the same as-of graph as the
screen. The opening summary is drafted by the AI when one is configured (guarded: only given facts,
no new numbers, citations kept) and otherwise assembled from the facts. Informational: nothing is sent."""
from __future__ import annotations

from typing import Any

from .experts import effective
from .experts import label as expert_label
from .handover import Citations
from .names import label_in, numbers_in, short
from .service import Service, hm, local
from .situation import power_status, situation
from .wording import label as plain_label

T = {
    "en": {"quiet": "Notified, no reply seen yet", "line": "Bottom line", "why": "Why it matters", "check": "Suggested check", "context": "Grid and market context",
           "title": "Management report", "status": "Status", "summary": "Summary", "figures": "Key figures",
           "changes": "Since the last report", "issues": "What needs attention", "comms": "Authorities and partners",
           "next": "Expected next", "actions": "Open actions (as logged)", "human": "Expert input", "sources": "Sources",
           "none": "Nothing to report.", "ai": "Summary drafted by AI ({m}) from the facts below — check before use.",
           "tpl": "Summary assembled from the facts below.", "notice": "EXERCISE — synthetic data. "
           "Written automatically from the original messages at {t}. For information only; nothing has been sent.", "owner_unknown": "owner not stated",
           "acked": "acknowledged by", "noack": "no acknowledgment evidenced"},
    "nl": {"quiet": "Verwittigd, nog geen antwoord gezien", "line": "Kort gezegd", "why": "Waarom dit belangrijk is", "check": "Voorgestelde controle", "context": "Net- en marktcontext",
           "title": "Managementrapport", "status": "Status", "summary": "Samenvatting", "figures": "Kerncijfers",
           "changes": "Sinds het vorige rapport", "issues": "Wat aandacht vraagt", "comms": "Overheden en partners",
           "next": "Verwacht", "actions": "Open acties (zoals gelogd)", "human": "Inbreng van experts",
           "sources": "Bronnen", "none": "Niets te melden.",
           "ai": "Samenvatting opgesteld door AI ({m}) op basis van de feiten hieronder — controleer vóór gebruik.",
           "tpl": "Samenvatting samengesteld uit de feiten hieronder.", "notice": "OEFENING — synthetische data. "
           "Automatisch opgesteld uit de originele berichten om {t}. Louter informatief; er is niets verzonden.", "owner_unknown": "eigenaar niet vermeld",
           "acked": "bevestigd door", "noack": "geen ontvangstbevestiging"},
    "fr": {"quiet": "Avertis, pas encore de réponse", "line": "En bref", "why": "Pourquoi c'est important", "check": "Vérification suggérée", "context": "Contexte réseau et marché",
           "title": "Rapport de direction", "status": "Statut", "summary": "Résumé", "figures": "Chiffres clés",
           "changes": "Depuis le dernier rapport", "issues": "Ce qui demande attention", "comms": "Autorités et partenaires",
           "next": "Attendu", "actions": "Actions ouvertes (telles que loguées)", "human": "Apport des experts",
           "sources": "Sources", "none": "Rien à signaler.",
           "ai": "Résumé rédigé par IA ({m}) à partir des faits ci-dessous — à vérifier avant usage.",
           "tpl": "Résumé assemblé à partir des faits ci-dessous.", "notice": "EXERCICE — données synthétiques. "
           "Rédigé automatiquement à partir des messages originaux à {t}. Purement informatif ; rien n'a été envoyé.",
           "owner_unknown": "responsable non indiqué", "acked": "accusé par", "noack": "pas d'accusé de réception"},
}


def translated(md: list[str], lang: str, ai, done: list[str] = ()) -> tuple[list[str], bool]:
    """The whole text in Dutch or French when an AI is configured (numbers and citations are checked line by line).

    Only lines that are still in English are sent: our own headings and notices, and the lines in `done`, stay as they are.
    """
    if lang == "en" or ai is None or not hasattr(ai, "translate"):
        return md, False
    ours = lambda x: not x or x in done or (x.startswith("## ") and "Appendix" not in x) or \
        (x.startswith("*") and not x.startswith(("**", "*Public")))
    title, dash, name = md[0].partition(" — ")
    out, any_ai = [name, *md[1:]], False
    todo = [i for i, x in enumerate(out) if i == 0 or not ours(x)]
    for k in range(0, len(todo), 40):
        part = todo[k:k + 40]
        new = ai.translate([out[i] for i in part], lang, strict=True)
        any_ai = any_ai or new is not None
        for i, x in zip(part, new or []):
            out[i] = x
    out[0] = f"{title}{dash}{out[0]}"
    return [numbers_in(x, lang) for x in out] if any_ai else out, any_ai


def in_language(lines: list[str], lang: str, ai) -> list[str]:
    """Logged texts (often Dutch or French) in the language of the report; unchanged without an AI."""
    if not lines or ai is None or not hasattr(ai, "translate"):
        return lines
    return ai.translate(lines, lang) or lines


def management_report(svc: Service, sid: str, asof: int, lang: str = "en", since: int | None = None,
                      ai=None, public: dict | None = None) -> dict[str, Any]:
    t = T.get(lang, T["en"])
    since = since if since is not None else asof - 60 * 60000
    sit = situation(svc, sid, asof)
    prev = situation(svc, sid, since) if since > svc.scenario(sid)["start_t"] else None
    prev_vals = {x["key"]: x["value"] for x in (prev["tiles"] if prev else [])}
    snap = svc.snapshot(sid, asof)
    power = power_status(snap)
    cits = Citations()
    facts_for_ai: list[str] = []
    md = [f"# {t['title']} — {sit['name']}", "", f"*{t['notice'].format(t=hm(asof))}*", ""]

    md += [f"**{t['line']} ({hm(asof)}):** {sit['bottom_line']['text']}", ""]

    # key figures (with how sure, and the trend since the last report)
    fig = []
    for x in sit["tiles"]:
        f = snap["facts"].get(x["key"])
        c = cits.ref(f["current"]["cite"]) if f and f.get("current") else ""
        was = prev_vals.get(x["key"])
        trend = f" (was {was})" if was and was != x["value"] else ""
        fig.append(f"- **{label_in(x['label'], lang)}:** {x['value']}{trend}{', ' + x['sub'][:1].lower() + x['sub'][1:] if x.get('sub') else ''} — {x['status_text']} {c}")
        sure = "latest value; some sources still report another one" if x["status"] == "disputed" else x["status_text"]
        facts_for_ai.append(f"{x['label']}: {x['value']}; {sure} {c}")
        if x.get("sub"):
            facts_for_ai.append(f"Power coming back, counted from the grid companies' reports: {x['sub']}")

    # open issues
    issues = []
    for a in sit["attention"]:
        c = cits.ref(a.get("cite")) if a.get("cite") else ""
        issues.append(f"- **{a['title']}.** {a['text']} {c}")
        if a.get("meaning"):
            issues.append(f"  - {t['why']}: {a['meaning']}")
        if a.get("next"):
            issues.append(f"  - {t['check']}: {a['next']}")
        facts_for_ai.append(f"Open issue: {a['title']}. {a['text']} {c}")
    if sit["n_attention"] > len(sit["attention"]):
        issues.append(f"- … +{sit['n_attention'] - len(sit['attention'])}")

    # changes since the last report
    changes = [f"- {x['at']} {x['text']} {cits.ref(x['cite'])}" for x in sit["feed"] if x["t"] > since][:8]
    facts_for_ai += [f"Change at {x['at']}: {x['text']}" for x in sit["feed"] if x["t"] > since and x["kind"] in ("correction", "update", "state")][:4]

    # authorities and partners
    comms, quiet = [], []
    for r in svc.reporting(sid, asof)["rows"]:
        if r.get("first_notified") and not r["acknowledged"]:
            quiet.append((r["first_notified"][11:16], short(r["audience"]), cits.ref({"event": r["evidence"][0]["event"], "at": r["evidence"][0]["at"]})))
            continue
        ack = "receipt confirmed" if r["acknowledged"] else "no receipt seen"
        when = f"notified {r['first_notified'][11:16]}" if r.get("first_notified") else r["status"]
        comms.append(f"- **{short(r['audience'])}**: {when}, {ack} {cits.ref({'event': r['evidence'][0]['event'], 'at': r['evidence'][0]['at']})}")
    if quiet:
        comms.append(f"- **{t['quiet']}:** {', '.join(f'{n} ({w})' for w, n, _ in quiet)} {quiet[0][2]}")
    # expected next: restoration times still ahead
    nxt = []
    for f in snap["facts"].values():
        if f["predicate"] == "restoration_eta" and f["current"] and f["current"]["raw"] > hm(asof) and not (power and power["left"] == 0):
            nxt.append(f"- Power expected back, {f['subject_label'].replace('Restoration ', '')}: {f['current']['value']} ({short(f['current']['party'])}) {cits.ref(f['current']['cite'])}")
            facts_for_ai.append(f"Expected time (not yet reached): power back in {f['subject_label'].replace('Restoration ', '')} around {f['current']['value']} {cits.ref(f['current']['cite'])}")
    acts = [a for a in svc.actions(sid, asof) if a["status"] not in ("closed", "info") and a["kind"] == "ACTIES"][-6:]
    said = in_language([a["text"] for a in acts], lang, ai)
    act_lines = [f"- {x} — {short(a['owner']) if a['owner_known'] else t['owner_unknown']}" for a, x in zip(acts, said)]

    # expert input
    eff = effective(svc.store.annotations(sid, asof))
    about = lambda key: plain_label(snap["facts"][key]) if key in snap["facts"] else key.split("|")[1] if "|" in key else key
    human = [f"- {hm(a['t'])} {expert_label(a)}: {about(a['key'])}"
             + (f" = {a['value']}" if a.get("value") else "") + (f" — “{a['note']}”" if a.get("note") else "")
             for a in eff["all"] if a["kind"] != "withdraw" and a["id"] not in eff["withdrawn"]]
    facts_for_ai += [f"Expert input: {h[2:]}" for h in human[:4]]

    # summary: AI draft if available and grounded, else assembled
    summary, by_ai = None, False
    if ai is not None and getattr(ai, "name", "rules") != "rules" and facts_for_ai:
        # drafted once in English; a Dutch or French report translates the checked text, so all three say the same
        summary = ai.draft(facts_for_ai, "en" if hasattr(ai, "translate") else lang)
        summary = summary and summary.replace(" []", "").replace("[]", "")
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
    from .exercise_context import handover_paragraph
    md += ["", f"## {t['context']}"] + [f"- {x}" for x in handover_paragraph(svc, sid, asof, since)]
    if public is not None:
        from .public.appendix import appendix_lines
        md += [""] + appendix_lines(public)
    md, tr = translated(md, lang, ai, act_lines if said != [a["text"] for a in acts] else [])
    md += ["", f"## {t['sources']}"]
    md += [f"[{n}] {(c.get('at') or '')[11:16]} {c.get('source') or ''} `{c['event']}`"
           + (f" — \"{(c.get('span') or '')[:110]}\"" if c.get("span") else "") for n, c in enumerate(cits.items, 1)]
    sections = ["summary", "figures", "changes", "issues", "comms", "next", *(["human"] if human else []), "context",
                *(["public"] if public is not None else []), "sources"]
    return {"markdown": "\n".join(md), "citations": cits.items, "summary_by_ai": by_ai, "sections": sections,
            "statuses": [x["status"] for x in sit["tiles"]], "urgency": [a["urgency"] for a in sit["attention"]],
            "ai": getattr(ai, "model", None) if by_ai else None, "as_of": local(asof), "since": local(since),
            "lang": lang, "exercise": True, "translated_by_ai": tr}
