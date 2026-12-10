"""Plain names for people outside the crisis room, and question-language detection."""
from __future__ import annotations

import re

# internal label -> (short plain name, plain name with the code people know)
PLAIN: dict[str, tuple[str, str]] = {
    "NCCN": ("National Crisis Centre", "the National Crisis Centre (NCCN)"),
    "FOD Economie": ("Ministry of Economy", "the Ministry of Economy (FOD Economie)"),
    "Federal Cabinet Energy": ("Energy minister's office", "the energy minister's office"),
    "Centre for Cybersecurity Belgium": ("Cyber security centre", "the national cyber security centre (CCB)"),
    "Gouverneur Vlaams-Brabant": ("Governor of Flemish Brabant", "the Governor of Flemish Brabant"),
    "CCP": ("Elia control room", "Elia's control room (CCP)"),
    "NCC": ("Elia national dispatching", "Elia's national dispatching (NCC)"),
    "CCC": ("Elia communications", "Elia's communications team (CCC)"),
    "CCI": ("Elia infrastructure", "Elia's infrastructure team (CCI)"),
    "CCNO": ("Elia North", "Elia's northern regional team (CCNO)"),
    "CC-Sud": ("Elia South", "Elia's southern regional team (CC-Sud)"),
    "SOC": ("Elia security", "Elia's security centre (SOC)"),
    "Cyber cell": ("Elia cyber team", "Elia's cyber team"),
    "NCCN liaison": ("Elia liaison officer", "Elia's liaison at the National Crisis Centre"),
    "Main crisis room": ("Elia crisis room", "Elia's crisis room"),
    "Field North": ("Field teams North", "Elia's field teams in the north"),
    "Field South": ("Field teams South", "Elia's field teams in the south"),
    "IT": ("Elia IT", "Elia IT"),
    "Public / social media": ("social media", "social media"),
    "Elia (corporate)": ("an Elia press draft", "an Elia press draft"),
}


def short(label: str | None) -> str:
    return PLAIN.get(label or "", (label or "", ""))[0]


def plain(label: str | None) -> str:
    return PLAIN.get(label or "", ("", label or ""))[1]


# the same names in Dutch and French, for answers in those languages
PLAIN_NL = {
    "NCCN": "het Nationaal Crisiscentrum (NCCN)", "FOD Economie": "de FOD Economie",
    "Federal Cabinet Energy": "het kabinet van de minister van Energie",
    "Centre for Cybersecurity Belgium": "het Centrum voor Cybersecurity (CCB)",
    "Gouverneur Vlaams-Brabant": "de gouverneur van Vlaams-Brabant", "CCP": "de controlekamer van Elia (CCP)",
    "NCC": "de nationale dispatching van Elia (NCC)", "CCC": "het communicatieteam van Elia (CCC)",
    "CCI": "het infrastructuurteam van Elia (CCI)", "CCNO": "het regioteam Noord van Elia (CCNO)",
    "CC-Sud": "het regioteam Zuid van Elia (CC-Sud)", "SOC": "het veiligheidscentrum van Elia (SOC)",
    "Cyber cell": "het cyberteam van Elia", "NCCN liaison": "de verbindingspersoon van Elia bij het Crisiscentrum",
    "Main crisis room": "de crisiskamer van Elia", "Field North": "de veldploegen Noord van Elia",
    "Field South": "de veldploegen Zuid van Elia", "IT": "de IT-dienst van Elia",
    "Public / social media": "sociale media", "Elia (corporate)": "een persontwerp van Elia",
}
PLAIN_FR = {
    "NCCN": "le Centre de crise national (NCCN)", "FOD Economie": "le SPF Économie",
    "Federal Cabinet Energy": "le cabinet du ministre de l'Énergie",
    "Centre for Cybersecurity Belgium": "le Centre pour la cybersécurité (CCB)",
    "Gouverneur Vlaams-Brabant": "le gouverneur du Brabant flamand", "CCP": "la salle de contrôle d'Elia (CCP)",
    "NCC": "le dispatching national d'Elia (NCC)", "CCC": "l'équipe communication d'Elia (CCC)",
    "CCI": "l'équipe infrastructure d'Elia (CCI)", "CCNO": "l'équipe régionale Nord d'Elia (CCNO)",
    "CC-Sud": "l'équipe régionale Sud d'Elia (CC-Sud)", "SOC": "le centre de sécurité d'Elia (SOC)",
    "Cyber cell": "l'équipe cyber d'Elia", "NCCN liaison": "l'agent de liaison d'Elia au Centre de crise",
    "Main crisis room": "la salle de crise d'Elia", "Field North": "les équipes de terrain Nord d'Elia",
    "Field South": "les équipes de terrain Sud d'Elia", "IT": "le service informatique d'Elia",
    "Public / social media": "les réseaux sociaux", "Elia (corporate)": "un projet de communiqué d'Elia",
}


def plain_in(label: str | None, lang: str) -> str:
    return {"nl": PLAIN_NL, "fr": PLAIN_FR}.get(lang, {}).get(label or "") or plain(label)


# plain values in Dutch and French (the keys are what the screen shows in English)
VALUES = {
    "nl": {"Out of service": "buiten dienst", "Back in service": "terug in dienst", "Fire ongoing": "nog aan de gang",
           "Under control": "onder controle", "Extinguished": "geblust", "ACTIVATED": "GEACTIVEERD",
           "Prepared, not activated": "voorbereid, niet geactiveerd", "Confirmed attack": "bevestigd",
           "Not confirmed": "niet bevestigd", "Confirmed": "bevestigd", "Reported, unverified": "gemeld, niet bevestigd",
           "False alarm": "vals alarm"},
    "fr": {"Out of service": "hors service", "Back in service": "de nouveau en service", "Fire ongoing": "toujours en cours",
           "Under control": "sous contrôle", "Extinguished": "éteint", "ACTIVATED": "ACTIVÉ",
           "Prepared, not activated": "préparé, pas activé", "Confirmed attack": "confirmée",
           "Not confirmed": "non confirmée", "Confirmed": "confirmé", "Reported, unverified": "signalé, non vérifié",
           "False alarm": "fausse alerte"},
}


def value_in(v: str, lang: str) -> str:
    """'525,000 customers' -> '525.000 klanten' / '525 000 clients'; fixed values are translated."""
    if lang not in VALUES:
        return v
    if v in VALUES[lang]:
        return VALUES[lang][v]
    sep = "." if lang == "nl" else "\u202f"
    v = re.sub(r"(?<=\d),(?=\d{3}\b)", "\0", v)
    v = re.sub(r"(?<=\d)\.(?=\d)", ",", v).replace("\0", sep)
    v = re.sub(r"\bfire(s?)\b", lambda m: ("branden" if m.group(1) else "brand") if lang == "nl" else "incendie" + m.group(1), v)
    return v.replace("customers", "klanten" if lang == "nl" else "clients")


def numbers_in(text: str, lang: str) -> str:
    """525,000 -> 525.000 / 525 000 and 1.9 GW -> 1,9 GW, as Dutch and French readers write them (codes untouched)."""
    if lang not in ("nl", "fr"):
        return text
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "." if lang == "nl" else "\u202f", text)
    return re.sub(r"(?<=\d)\.(?=\d+\s?(GW|MW|Hz|gigawatts?|megawatts?)\b)", ",", text)


# labels of the key figures (a scope or place after the label is kept)
LABELS_IN = {
    "nl": {"Customers affected": "Getroffen klanten", "Customers still without power": "Klanten nog zonder stroom", "Customers back": "Klanten met opnieuw stroom",
           "Fire": "Brand", "Security": "Veiligheid", "Status": "Status", "Offshore wind lost": "Verlies windenergie op zee", "Solar power lost": "Verlies zonne-energie",
           "Load lost": "Weggevallen verbruik", "Load shedding": "Afschakelplan", "Cyber attack": "Cyberaanval", "Substations & lines": "Onderstations en lijnen"},
    "fr": {"Customers affected": "Clients touchés", "Customers still without power": "Clients encore sans courant", "Customers back": "Clients rétablis",
           "Fire": "Incendie", "Security": "Sécurité", "Status": "Statut", "Offshore wind lost": "Éolien en mer perdu", "Solar power lost": "Production solaire perdue",
           "Load lost": "Consommation perdue", "Load shedding": "Plan de délestage", "Cyber attack": "Cyberattaque", "Substations & lines": "Postes et lignes"},
}


def label_in(label: str, lang: str) -> str:
    for en, other in sorted(LABELS_IN.get(lang, {}).items(), key=lambda x: -len(x[0])):
        if label == en or label.startswith((en + " ", en + " ·")):
            return other + label[len(en):]
    return label


# one plain sentence per kind of fact ({v} value, {s} place, {sc} scope in brackets)
SENTENCES = {
    "en": {"customers_affected": "**{v}** are affected{sc}.", "customers_without_power": "**{v}** are still without power{sc}.",
           "customers_restored": "**{v}** have power again{sc}.", "offshore_loss": "**{v}** of offshore wind power was lost{sc}.",
           "pv_loss": "**{v}** of solar power was lost{sc}.", "load_loss": "**{v}** of electricity demand was lost{sc}.",
           "imports": "Belgium is importing **{v}**{sc}.", "installed_capacity": "The installed capacity is **{v}**{sc}.",
           "shortfall": "Expected shortage: **{v}**{sc}.", "fire_count": "Number of fires: **{v}**.",
           "fire_status": "Fire at {s}: **{v}**.", "asset_status": "{s}: **{v}**.", "load_shedding": "Planned power cuts: **{v}**.",
           "cyber_attribution": "Cyber attack: **{v}**.", "security_event": "Security at {s}: **{v}**.",
           "restoration_eta": "Power expected back{at_s}: **{v}**."},
    "nl": {"customers_affected": "**{v}** zijn getroffen{sc}.", "customers_without_power": "**{v}** zitten nog zonder stroom{sc}.",
           "customers_restored": "**{v}** hebben opnieuw stroom{sc}.", "offshore_loss": "Er viel **{v}** windenergie op zee weg{sc}.",
           "pv_loss": "Er viel **{v}** zonne-energie weg{sc}.", "load_loss": "Er viel **{v}** stroomverbruik weg{sc}.",
           "imports": "België voert **{v}** in{sc}.", "installed_capacity": "Het geïnstalleerd vermogen is **{v}**{sc}.",
           "shortfall": "Verwacht tekort: **{v}**{sc}.", "fire_count": "Aantal branden: **{v}**.",
           "fire_status": "Brand in {s}: **{v}**.", "asset_status": "{s}: **{v}**.", "load_shedding": "Afschakelplan: **{v}**.",
           "cyber_attribution": "Cyberaanval: **{v}**.", "security_event": "Veiligheid in {s}: **{v}**.",
           "restoration_eta": "Stroom verwacht terug{at_s}: **{v}**."},
    "fr": {"customers_affected": "**{v}** sont touchés{sc}.", "customers_without_power": "**{v}** sont encore sans courant{sc}.",
           "customers_restored": "**{v}** ont de nouveau du courant{sc}.", "offshore_loss": "**{v}** d'éolien en mer ont été perdus{sc}.",
           "pv_loss": "**{v}** de production solaire ont été perdus{sc}.", "load_loss": "**{v}** de consommation ont été perdus{sc}.",
           "imports": "La Belgique importe **{v}**{sc}.", "installed_capacity": "La capacité installée est de **{v}**{sc}.",
           "shortfall": "Déficit attendu : **{v}**{sc}.", "fire_count": "Nombre d'incendies : **{v}**.",
           "fire_status": "Incendie à {s} : **{v}**.", "asset_status": "{s} : **{v}**.", "load_shedding": "Plan de délestage : **{v}**.",
           "cyber_attribution": "Cyberattaque : **{v}**.", "security_event": "Sécurité à {s} : **{v}**.",
           "restoration_eta": "Retour du courant prévu{at_s} : **{v}**."},
}


def sentence(f: dict, value: str, lang: str) -> str:
    sc = f" ({f['scope']})" if f.get("scope") and f["scope"] != "total" else ""
    place = "" if f["subject_type"] == "topic" else f["subject_label"]
    tmpl = SENTENCES.get(lang, SENTENCES["en"]).get(f["predicate"], "{s}: **{v}**.")
    return tmpl.format(v=value_in(value, lang), s=place or f["predicate_label"], sc=sc, at_s=f" ({place})" if place else sc)


# ------------------------------------------------------------------ language of a question
# Only words that clearly belong to one of the three languages (shared words like 'is', 'in', 'de' are left out).
_EN = ("the what which who whose how why when where many much are was were does did do there have has had been of and "
       "to for with customers people lost still now affected confirmed happened about any show tell list wrong "
       "figure number date outdated report status fire currently right this that they their").split()
_NL = ("hoeveel wat wie waarom wanneer waar welke hoe zijn het een van klanten getroffen branden nog heeft worden "
       "moet kan ons deze die dat op naar met voor over bij zonder niet geen afschakeling actief bevestigd "
       "stroom hersteld wordt er al hebben oude informatie maar ook wel hier nu gezegd weet krijgt meer "
       "minder zal zou kunnen dit zij wij ons jullie").split()
_FR = ("combien quoi quel quelle quels quelles qui pourquoi quand où comment sont les des une du la le un au aux "
       "clients touchés encore était étaient il elle y pas sur dans pour avec sans ce cette ces est délestage feu "
       "incendie confirmé rétabli courant l d").split()
_SETS = {"en": set(_EN), "nl": set(_NL), "fr": set(_FR)}


def question_lang(text: str) -> str:
    """Language of a question: English unless Dutch or French clearly wins."""
    t = (text or "").lower()
    words = re.findall(r"[a-zà-ÿ]+", t)
    score = {k: sum(2 for w in words if w in s) for k, s in _SETS.items()}
    if re.search(r"[éèêàçùîôœ]", t):
        score["fr"] += 3
    if re.search(r"\b(est-ce|qu'|l'|d'|n'|c'|s'|j'|y a-t-il|quest-ce)", t):
        score["fr"] += 2
    if re.search(r"\b(ij|ë|ï)\b|ij", t) and score["nl"]:
        score["nl"] += 1
    best = max(score, key=score.get)
    if best != "en" and score[best] > score["en"]:
        return best
    return "en"
