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
    sure = sorted((f for f in facts if f["status"] == "corroborated" and f["predicate"] != "installed_capacity"
                   and not f["predicate"].startswith("customers_") and not (f["predicate"] == "restoration_eta" and f["current"]["raw"] <= hm(asof))), key=lambda f: -f["last_t"])
    main = [f for f in facts if f["key"] in keys] + [f for f in sure if f["key"] not in keys][:6]
    main.sort(key=lambda f: keys.index(f["key"]) if f["key"] in keys else 99)
    md += ["", f"## {h['ver']}"] + ([f"- {said(f)} {f['current']['since'][11:16]}, {short(f['current']['party'])} {cits.ref(f['current']['cite'])}"
                                     for f in main] or [f"- {h['none']}"])
    power = _power_answer(snap, "en")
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
    md += [f"- {a['at'][11:16]} {x} — {short(a['owner']) if a['owner_known'] else h['owner_unknown']} "
           f"{cits.ref({'event': a['event'], 'at': a['at'], 'source': 'logging'})}" for a, x in zip(acts, texts)] or [f"- {h['none']}"]

    md += ["", f"## {h['gaps']}"]
    parties = {p["key"]: p["label"] for p in snap["awareness"]["parties"]}
    old = {}
    for c in snap["awareness"]["stale"]:
        f = snap["facts"].get(c["key"])
        if f and f["current"] and f["predicate"] in ("customers_affected", "fire_count", "load_shedding", "cyber_attribution",
                                                   "offshore_loss", "pv_loss"):
            old.setdefault(short(parties.get(c["party"], c["party"])), []).append((c, f))
    from .simple import label as plain_label
    md += [f"- **{who[:1].upper() + who[1:]}**: " + "; ".join(f"{plain_label(f)}: {c['value_seen'].replace(' customers', '')} → {sv(claims.get(f['current']['claim'])).replace(' customers', '')}" for c, f in cs[:2])
           + f" {cits.ref({'event': cs[0][0]['via'], 'at': cs[0][0]['at']})}" for who, cs in list(old.items())[:8]] or [f"- {h['none']}"]

    md += ["", f"## {h['rep']}"]
    rep = svc.reporting(sid, asof)
    quiet = [r for r in rep["rows"] if r["first_notified"] and not r["acknowledged"] and not r["anomalies"]]
    if quiet:
        md.append(f"- **Notified, no reply seen yet:** {', '.join(short(r['audience']) + ' (' + r['first_notified'][11:16] + ')' for r in quiet)} "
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
           "related": "No clear answer, but these messages mention it:"},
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


# what a first-time user types, and where the answer is on the map of facts
SMALLTALK_RX = re.compile(r"^\s*(thanks?( you)?|thx|merci|bedankt|dank ?je|hello|hi|hey|hallo|bonjour|ok(ay)?|great|super|help)\s*[!.?]*\s*$", re.I)
SAFE_RX = re.compile(r"\b(safe|veilig\w*|sécurisé\w*|sans danger|dangerous|gevaarlijk)\b", re.I)
POWER_RX = re.compile(
    r"(no|without|still.{0,20}(no|without|out)|zonder|geen|nog.{0,20}(zonder|geen)|sans|plus de|pas de)\s+(power|electricity|stroom|elektriciteit|courant|électricité)|"
    r"(in the dark|power (is )?back|have power|everything (restored|back)|all (restored|back)|everyone back|restored\?|re-?supplied|"
    r"alles hersteld|iedereen.*stroom|opnieuw stroom|stroom.*terug|tout.*rétabli|courant.*revenu|rétabli partout)", re.I)
OUT_RX = re.compile(r"(which|what|welke|wat|quel\w*|list)\b.*\b(substations?|lines?|circuits?|assets?|posten|onderstations?|lijnen|postes?|lignes?)\b|"
                    r"\b(out of service|buiten dienst|hors service)\b", re.I)
WEATHER_RX = re.compile(r"\b(weather|weerbericht|weersverwachting|het weer|météo)\b", re.I)
ENERGY_RX = re.compile(r"(enough (power|energy|electricity)|run(s|ning)? out of (power|energy|electricity)|dunkelflaute|"
                       r"(if|without|no) .{0,30}(nuclear|neighbours|renewables)|genoeg (stroom|energie)|assez d.(énergie|électricité)|kernenergie|nucléaire)", re.I)
GENERAL = (
    ("confirmed", r"\b(press|pers|presse|journalist\w*|media|public|minister|tell (people|them|everyone))\b.*|tell the"),
    ("check", r"(hasn.t|not|who).*\b(told|informed)\b|old (info|number|figure|data|value)|outdated|out of date|needs? (my )?attention|(should|must|can|do) (i|we) (need to )?(check|do|know|call|tell|worry)|"
              r"what.*\b(do|to do)\b.*now|what.s wrong|wrong (info|number)|oude (info|cijfer|waarde)|verouderd|aandacht|moet(en)? (ik|we)|"
              r"ancienne|périmé|attention|dois-je|faut-il|que faire|à vérifier|wat (nu|doen)"),
    ("changes", r"what.*(chang|new\b)|latest|recent|veranderd|gewijzigd|nieuw|laatste|changé|nouveau|récent|dernièr"),
    ("overview", r"what.?s (going on|happening)|what is (going on|happening|the situation)|what happened|situation|summary|overview|status report|brief me|"
                 r"wat gebeurt er|wat is er gebeurd|stand van zaken|samenvatting|overzicht|situatie|que se passe|qu.est-ce qui.*passé|résumé|point de la situation"),
)
SAY = {
    "en": {"hello": "Ask me anything about this crisis, for example “What happened?”, “How many people have no power?” or “What should I check?”.",
           "safe": "Crisis Graph cannot tell you whether a place is safe. Only the Elia control room can confirm that. What the messages say:",
           "all": "**Everyone has power again.** {n} customers were affected.", "left": "**{n} customers** are still without power{up}, out of {m} affected.",
           "up": " at most", "back": "**{n} customers** have power again. The total still without power is not known yet.",
           "unknown": "Nobody has reported power coming back yet. {m} customers are affected.", "out": "**{n} out of service** right now:", "none_out": "Nothing is reported out of service.", "kmi": "From the weather service (KMI) at",
           "no_weather": "No weather report has come in for this exercise. For the real forecast, open “Energy outlook” at the top.",
           "energy": "That is about the real power supply, not this exercise. Open “Energy outlook” at the top: it shows the week ahead and what happens if sources run out."},
    "nl": {"hello": "Vraag me iets over deze crisis, bijvoorbeeld “Wat is er gebeurd?” of “Hoeveel mensen zitten zonder stroom?”.",
           "safe": "Crisis Graph kan niet zeggen of een plek veilig is. Alleen de controlekamer van Elia kan dat bevestigen. Wat de berichten zeggen:",
           "all": "**Iedereen heeft opnieuw stroom.** {n} klanten waren getroffen.", "left": "**{n} klanten** zitten nog zonder stroom{up}, van de {m} getroffen klanten.",
           "up": " (hoogstens)", "back": "**{n} klanten** hebben opnieuw stroom. Hoeveel er nog zonder zitten, is nog niet bekend.",
           "unknown": "Nog niemand heeft gemeld dat de stroom terug is. {m} klanten zijn getroffen.", "out": "**{n} buiten dienst** op dit moment:", "none_out": "Niets is als buiten dienst gemeld.", "kmi": "Van het KMI om",
           "no_weather": "Er is nog geen weerbericht in deze oefening. Open “Energy outlook” bovenaan voor de echte voorspelling.",
           "energy": "Dat gaat over de echte stroombevoorrading, niet over deze oefening. Open “Energy outlook” bovenaan."},
    "fr": {"hello": "Posez-moi une question sur cette crise, par exemple « Que s'est-il passé ? » ou « Combien de clients sont sans courant ? ».",
           "safe": "Crisis Graph ne peut pas dire si un lieu est sûr. Seule la salle de contrôle d'Elia peut le confirmer. Ce que disent les messages :",
           "all": "**Tout le monde a de nouveau du courant.** {n} clients étaient touchés.", "left": "**{n} clients** sont encore sans courant{up}, sur {m} touchés.",
           "up": " (au plus)", "back": "**{n} clients** ont de nouveau du courant. Le nombre de clients encore sans courant n'est pas connu.",
           "unknown": "Personne n'a encore signalé de retour du courant. {m} clients sont touchés.", "out": "**{n} hors service** en ce moment :", "none_out": "Rien n'est signalé hors service.", "kmi": "Selon l'IRM à",
           "no_weather": "Aucun bulletin météo dans cet exercice. Ouvrez « Energy outlook » en haut pour les vraies prévisions.",
           "energy": "Cela concerne l'approvisionnement réel, pas cet exercice. Ouvrez « Energy outlook » en haut."},
}
ROW = {"nl": (("everyone has power again", "iedereen heeft opnieuw stroom"), ("still without power", "nog zonder stroom"), ("affected, no news yet", "getroffen, nog geen nieuws"), (" of ", " van ")),
       "fr": (("everyone has power again", "tout le monde a du courant"), ("still without power", "encore sans courant"), ("affected, no news yet", "touchés, pas encore de nouvelles"), (" of ", " sur "))}


def _power_answer(snap: dict, lang: str) -> tuple[list[str], list[dict]] | None:
    """Who still has no power: from the grid companies' own reports, added up and shown line by line."""
    from .simple import power_status
    p = power_status(snap)
    y, num = SAY[lang], lambda v: value_in(f"{v:,.0f}", lang)
    if p is None:
        cust = next((f for f in snap["facts"].values() if f["predicate"] == "customers_affected" and f["current"]
                     and f["scope"] in (None, "total")), None)
        if not cust:
            return None
        return [y["unknown"].format(m=num(snap["claims"][cust["current"]["claim"]]["value_num"])) + " [1]"], [cust["current"]["cite"]]
    cites = [p["cite"]]
    if p["left"] == 0:
        head = y["all"].format(n=num(p["affected"]))
    elif p["left"] is not None:
        head = y["left"].format(n=num(p["left"]), up=y["up"] if p["up_to"] else "", m=num(p["affected"]))
    else:
        head = y["back"].format(n=num(p["back"]))
    lines = [head + (" [1]" if p["left"] == 0 else "")]
    if p["left"] != 0:
        cites = []
    for r in p["rows"] if p["left"] != 0 else []:
        cites.append(r["cite"])
        t = r["text"]
        for en, other in ROW.get(lang, ()):
            t = t.replace(en, other)
        lines.append(f"  - {r['label']}: {value_in(t, lang)} ({r['at']}) [{len(cites)}]")
    return lines, cites


def _out_answer(snap: dict, lang: str) -> tuple[list[str], list[dict]]:
    out = [f for f in snap["facts"].values() if f["predicate"] == "asset_status" and f["current"] and f["current"]["raw"] == "out"]
    out.sort(key=lambda f: (f["subject_type"] != "site", f["subject_label"]))
    if not out:
        return [SAY[lang]["none_out"]], []
    lines, cites = [SAY[lang]["out"].format(n=len(out))], []
    for f in out[:8]:
        cites.append(f["current"]["cite"])
        lines.append(f"  - {f['subject_label']} ({f['current']['since'][11:16]}) [{len(cites)}]")
    if len(out) > 8:
        lines.append(f"  - +{len(out) - 8}")
    return lines, cites


def _current(snap: dict) -> list[dict]:
    """The verified picture as evidence for the AI, so it can never prefer an older message over it."""
    from .simple import sv
    out = []
    facts = [f for f in snap["facts"].values() if f["current"] and f["predicate"] in (
        "customers_affected", "fire_status", "fire_count", "load_shedding", "cyber_attribution", "offshore_loss", "pv_loss")
        and (f["predicate"] != "customers_affected" or f["scope"] in (None, "total"))]
    for f in facts[:7]:
        c = f["current"]["cite"]
        out.append({"text": "CURRENT: " + sentence(f, sv(snap["claims"][f["current"]["claim"]]), "en").replace("**", ""), "who": f["current"]["party"],
                    "at": f["current"]["since"][11:16], "cite": c})
    p = _power_answer(snap, "en")
    if p and p[1]:
        out.append({"text": "CURRENT: " + re.sub(r"\s*\[\d+\]|\*\*", "", " ".join(p[0])), "who": "Crisis Graph", "at": (p[1][0].get("at") or "")[11:16], "cite": p[1][0]})
    return out


def _outdated_numbers(snap: dict, text: str) -> bool:
    """Does the text state a figure that was corrected, without the current one? (e.g. 650,000 instead of 525,000)"""
    from .llm import _numbers
    said = _numbers(text)
    for f in snap["facts"].values():
        if not f["current"] or f["predicate"] not in ("customers_affected", "offshore_loss", "pv_loss") or f["scope"] not in (None, "total"):
            continue
        cur = snap["claims"][f["current"]["claim"]]
        old = {c["value"] for c in snap["claims"].values() if c["key"] == f["key"] and c["value"] != cur["value"]}
        if said & old and cur["value"] not in said:
            return True
    return False


def _ai_answer(llm, q: str, hits: list[dict], snap: dict, lang: str) -> tuple[str, list[dict]] | None:
    msgs = [{"text": m["text"] or "", "who": m.get("party_label") or m.get("author_person") or "", "at": m["at"][11:16]} for m in hits[:8]]
    for cur in (_current(snap), []):                 # with the verified picture first; then the messages alone
        text = llm.answer(q, [{k: e[k] for k in ("text", "who", "at")} for e in cur] + msgs, lang)
        if text and not _outdated_numbers(snap, text):
            break
    else:
        return None
    cites = [e["cite"] for e in cur] + [{"event": m["id"], "at": m["at"], "source": m["source"], "span": (m["text"] or "")[:200]} for m in hits[:8]]
    # only the sources it used, renumbered from 1
    used = list(dict.fromkeys(int(x) for grp in re.findall(r"\[([\d, ]+)\]", text) for x in re.findall(r"\d+", grp)))
    text = re.sub(r"\[([\d, ]+)\]", lambda m: "".join(f"[{used.index(int(x)) + 1}]" for x in re.findall(r"\d+", m.group(1))), text)
    return text, [cites[i - 1] for i in used if 0 < i <= len(cites)]


def _general(svc: Service, sid: str, asof: int, q: str, w: dict) -> tuple[list[str], list[dict]] | None:
    """Questions about the whole situation: what needs attention, what changed, what is going on."""
    kind = next((k for k, rx in GENERAL if re.search(rx, q, re.I)), None)
    if not kind:
        return None
    from .simple import situation
    s = situation(svc, sid, asof)
    lines, cites = [], []
    if kind == "confirmed":
        facts = {k: f for k, f in svc.snapshot(sid, asof)["facts"].items() if f["current"]}
        lines.append("What is known now. Elia communications decides what is said publicly:")
        for x in s["tiles"]:
            f = facts.get(x["key"])
            if f:
                cites.append(f["current"]["cite"])
            extra = f", {x['sub'][:1].lower() + x['sub'][1:]}" if x.get("sub") else ""
            lines.append(f"  - {x['label']}: **{x['value']}**{extra}. {x['status_text']}." + (f" [{len(cites)}]" if f else ""))
    elif kind == "check":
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
        for x in s["feed"][:3]:
            cites.append(x["cite"])
            lines.append(f"  - {x['at']} — {x['text']} [{len(cites)}]")
    return lines, cites


def ask(svc: Service, grid: Grid, sid: str, asof: int, question: str, lang: str | None = None,
        llm=None) -> dict[str, Any]:
    q = (question or "").strip()[:500]
    lang = lang if lang in ("en", "nl", "fr") else question_lang(q)
    lang = lang if lang in T else "en"
    t = T[lang]
    snap = svc.snapshot(sid, asof)
    intents = [name for name, rx in INTENTS if re.search(rx, q, re.I)]

    def reply(lines, cites, mode="graph", translate=False):
        out = lines
        if translate and lang != "en" and llm is not None:
            tr = llm.translate(lines, lang)
            out, mode = (tr, f"{mode}+ai:{llm.model}") if tr else (lines, mode)
        return {"answer": "\n".join(out), "citations": cites, "lang": lang, "mode": mode, "as_of": local(asof),
                "caveat": t["caveat"].format(t=local(asof)[11:16])}
    if SMALLTALK_RX.match(q):
        return reply([SAY[lang]["hello"]], [], "none")
    if WEATHER_RX.search(q):
        from .exercise_context import exercise_weather
        wx = exercise_weather(svc.store.messages_upto(sid, asof))
        if wx:
            return reply([f"{wx['value']} [1]", f"  - {SAY[lang]['kmi']} {wx['at']}"], [wx["cite"]], translate=True)
        return reply([SAY[lang]["no_weather"]], [], "none")
    if ENERGY_RX.search(q):
        short_f = next((f for f in snap["facts"].values() if f["predicate"] == "shortfall" and f["current"]), None)
        if short_f:                                   # the exercise itself talks about a shortage: that comes first
            from .simple import sv
            c = short_f["current"]
            return reply([f"{sentence(short_f, sv(snap['claims'][c['claim']]), lang)} {WORDS[lang]['by']} {plain_in(c['party'], lang)} "
                          f"{WORDS[lang]['at']} {c['since'][11:16]}. [1]"], [c["cite"]])
        return reply([SAY[lang]["energy"]], [], "none")
    if POWER_RX.search(q) and not re.search(r"\b(when|wanneer|quand)\b", q, re.I):
        got = _power_answer(snap, lang)
        if got:
            return reply(*got)
    if re.search(r"\b(know|told|informed|aware|weet|weten|verwittigd|op de hoogte|geïnformeerd|sait|savent|au courant|informé\w*|prévenu\w*)\b", q, re.I):
        from .gaps import about
        told = about(svc, sid, asof, q)
        if told:
            lines = [x for i, it in enumerate(told, 1) for x in (f"**{it['title']}.** {it['text']} [{i}]", f"  - Suggested check: {it['next']}")]
            return reply(lines, [it["cite"] for it in told], translate=True)
    if OUT_RX.search(q) and not grid.find_mentions(q):
        return reply(*_out_answer(snap, lang))
    general = _general(svc, sid, asof, q, WORDS[lang])
    if general and re.search(r"\b(i|we|ik|je|nous)\b|happen|gebeur|passe|going on|\btell\b", q, re.I):
        return reply(*general, translate=True)
    explain = re.search(r"\b(why|how come|what happened|explain|waarom|hoe komt|wat is er gebeurd|pourquoi|"
                        r"comment|que s'est-il passé|expliqu\w*|caused?|cause|oorzaak|veroorzaakt\w*)\b", q, re.I)
    if explain and llm is not None:
        words = [w for w in re.findall(r"[\wÀ-ÿ.-]{3,}", q) if w.lower() not in _STOP]
        hits = svc.search(sid, asof, " OR ".join(words[:8])) if words else []
        if hits:
            got = _ai_answer(llm, q, hits, snap, lang)
            if got:
                return reply([got[0]], got[1], f"ai:{llm.model}")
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
    if general and (not facts or (not preds and not subjects)):
        return reply(*general, translate=True)
    if SAFE_RX.search(q):
        lines.append(SAY[lang]["safe"])
    # "when ...?" about a place is about people getting power back, not about one substation
    if re.search(r"\b(when|wanneer|quand|how long|hoe lang)\b", q, re.I):
        from .claims import _SCOPE_RX, DSOS, REGIONS, REGION_DSO
        names = {DSOS.get(x.group(1).lower()) or REGIONS.get(x.group(1).lower()) for x in _SCOPE_RX.finditer(q)}
        names |= {REGION_DSO.get(n) for n in names}
        etas = [f for f in snap["facts"].values() if f["current"] and f["predicate"] == "restoration_eta" and f["subject_type"] == "topic"]
        etas = [f for f in etas if any(n and n in f["subject_label"] for n in names)] or ([] if names else etas)
        power = _power_answer(snap, lang)
        from .simple import power_status
        ps = power_status(snap)
        if ps and ps["left"] == 0 and power:
            return reply(*power)
        if etas:
            facts = [max(etas, key=lambda f: f["last_t"])]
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
        rows = svc.reporting(sid, asof)["rows"]
        asked = [r for r in rows if re.search(rf"\b{re.escape(r['audience'])}\b", q, re.I) or
                 (r["audience"] == "NCCN" and re.search(r"crisis ?cent", q, re.I))]
        for r in asked or rows:
            said = f"notified at {r['first_notified'][11:16]}" if r["first_notified"] else "no message to them seen yet"
            got = ", and they confirmed it" if r["acknowledged"] else ", no reply seen yet" if r["first_notified"] else ""
            name = plain(r["audience"])
            lines.append(f"**{name[:1].upper() + name[1:]}**: {said}{got}. [{len(cites) + 1}]")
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
            got = _ai_answer(llm, q, hits, snap, lang)
            if got:
                return reply([got[0]], got[1], f"ai:{llm.model}")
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
           "nothing": "Nothing to check right now: no conflicting or outdated information found.",
           "none_new": "Nothing has changed yet."},
    "nl": {"by": "Gemeld door", "at": "om", "confirmed": "bevestigd door {n} andere bronnen", "confirmed1": "bevestigd door 1 andere bron",
           "single": "voorlopig één bron", "estimate": "dit is een schatting", "before": "Daarvoor",
           "but": "⚠ Maar {who} zegt {v}", "old": "Hebben mogelijk nog de oude waarde", "ok": "Hebben de huidige waarde",
           "nothing": "Niets na te kijken: geen tegenstrijdige of verouderde informatie gevonden.",
           "none_new": "Er is nog niets veranderd."},
    "fr": {"by": "Signalé par", "at": "à", "confirmed": "confirmé par {n} autres sources", "confirmed1": "confirmé par 1 autre source",
           "single": "une seule source pour l'instant", "estimate": "c'est une estimation", "before": "Avant cela",
           "but": "⚠ Mais {who} dit {v}", "old": "Ont peut-être encore l'ancienne valeur", "ok": "Ont la valeur actuelle",
           "nothing": "Rien à vérifier : aucune information contradictoire ou périmée trouvée.",
           "none_new": "Rien n'a encore changé."},
}

_STOP = {"what", "wat", "quoi", "the", "het", "les", "des", "and", "een", "une", "est", "is", "are", "zijn", "sont",
         "how", "hoe", "comment", "many", "veel", "combien", "who", "wie", "qui", "was", "were", "did", "does", "now",
         "nu", "maintenant", "there", "er", "van", "for", "voor", "pour", "with", "met", "avec", "about", "over",
         "why", "waarom", "pourquoi", "explain", "happened", "problem", "probleem", "problème", "come"}
