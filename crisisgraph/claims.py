"""Rule-based claim extraction: one MessageEvent -> atomic, sourced claims.

A claim is one statement about one thing at one time: "Courcelles 380 kV is back in service",
"650,000 customers affected (estimate)", "load-shedding tranches are NOT activated".
Every claim keeps the exact clause it came from (span + offsets), the event it came from,
its modality (observed / estimate / forecast / worst-case / planned / requested / denied /
unknown) and whether the message presents it as a correction of an earlier value.

The rules are deterministic and multilingual (EN/NL/FR). They never invent an asset: a
name that matches several stations, or a town name used without grid words, stays
unresolved with its candidates listed.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from .grid import Grid, Mention
from .textutil import fold

RULES_VERSION = "rules-2027.1"

# --------------------------------------------------------------------------- predicates

PREDICATES: dict[str, dict[str, Any]] = {
    # stateful: the true value can change over time, so a later authoritative value is a state
    # change (supersession), not a contradiction.
    "asset_status": {"label": "Asset status", "family": "asset", "stateful": True, "fresh_min": 30},
    "security_event": {"label": "Security event", "family": "security", "stateful": True, "fresh_min": 60},
    "fire_status": {"label": "Fire status", "family": "fire", "stateful": True, "fresh_min": 30},
    "fire_count": {"label": "Number of fires", "family": "fire", "stateful": False, "fresh_min": 240},
    "customers_affected": {"label": "Customers affected", "family": "customers", "stateful": False,
                           "fresh_min": 90, "unit": "customers"},
    "customers_without_power": {"label": "Customers still without power", "family": "customers",
                                "stateful": True, "fresh_min": 45, "unit": "customers"},
    "customers_restored": {"label": "Customers re-supplied", "family": "customers", "stateful": True,
                           "fresh_min": 45, "unit": "customers"},
    "offshore_loss": {"label": "Offshore wind production lost", "family": "power", "stateful": False,
                      "fresh_min": 90, "unit": "MW"},
    "pv_loss": {"label": "Solar (PV) production lost", "family": "power", "stateful": False,
                "fresh_min": 90, "unit": "MW"},
    "load_loss": {"label": "Load lost", "family": "power", "stateful": False, "fresh_min": 90, "unit": "MW"},
    "imports": {"label": "Imports", "family": "power", "stateful": True, "fresh_min": 45, "unit": "MW"},
    "installed_capacity": {"label": "Installed capacity", "family": "power", "stateful": False,
                           "fresh_min": 600, "unit": "MW"},
    "shortfall": {"label": "Adequacy shortfall", "family": "power", "stateful": True, "fresh_min": 60, "unit": "MW"},
    "load_shedding": {"label": "Load-shedding plan", "family": "load_shedding", "stateful": True, "fresh_min": 60},
    "cyber_attribution": {"label": "Cyber-attack qualification", "family": "cyber", "stateful": False,
                          "fresh_min": 240},
    "restoration_eta": {"label": "Expected restoration / end time", "family": "eta", "stateful": True,
                        "fresh_min": 90},
}

MODALITIES = ("observed", "estimate", "forecast", "worst-case", "planned", "requested", "denied", "unknown")

VALUE_LABELS = {
    "out": "out of service / de-energised", "in_service": "in service / re-energised",
    "burning": "fire ongoing", "under_control": "fire under control", "extinguished": "fire extinguished",
    "activated": "ACTIVATED", "not_activated": "prepared, NOT activated",
    ("cyber_attribution", "confirmed"): "confirmed cyber-attack",
    ("cyber_attribution", "unconfirmed"): "not confirmed / under investigation",
    ("security_event", "confirmed"): "intrusion / attack confirmed",
    "confirmed": "confirmed", "unconfirmed": "not confirmed / under investigation",
    "suspected": "suspected / reported", "false_alarm": "false alarm",
}


@dataclass
class Claim:
    id: str
    scenario: str
    event_id: str
    subject: str                 # site:<id> | circuit:<id> | topic:<name> | unresolved:<text>
    subject_label: str
    subject_type: str            # site | circuit | topic | unresolved
    predicate: str
    scope: str | None            # e.g. DSO or region for customer figures
    value: str                   # normalised value (category or number as text)
    value_num: float | None
    value_low: float | None
    value_high: float | None
    unit: str | None
    modality: str
    polarity: str                # affirmed | negated
    reported_at: str             # ISO local time the claim entered the record
    valid_from: str | None       # ISO local time the statement is about, when stated
    span: str                    # exact clause from the original text
    span_start: int
    span_end: int
    extraction_confidence: float
    qualifiers: list[str] = field(default_factory=list)   # approximate, question, hearsay, inferred-subject, ai-extracted
    is_correction: bool = False
    corrects_values: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)   # for unresolved / ambiguous subjects
    method: str = RULES_VERSION

    @property
    def key(self) -> str:
        return f"{self.subject}|{self.predicate}|{self.scope or '-'}"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["key"] = self.key
        return d


@dataclass
class Ack:
    """Explicit acknowledgment / receipt evidence found in a message."""
    event_id: str
    party: str          # cell or organisation of the acknowledging author
    party_label: str
    kind: str           # ack | receipt
    refers_to: str | None
    span: str
    at: str


# --------------------------------------------------------------------------- vocab

_I = re.IGNORECASE
CORRECTION_RX = re.compile(
    r"\b(correct(ion|ie|ief|ed|eur|ing)?|rectif\w*|erratum|was wrong|is wrong|was fout|klopt niet|"
    r"is fout|faux|incorrect|wrong|en fait|actually|stop using|from now on|vanaf nu|"
    r"désormais|not what we lost)\b", _I)
QUESTION_RX = re.compile(r"\?\s*[!?]*\s*$")
HEARSAY_RX = re.compile(r"\b(says?|said|zegt|zeggen|dit|disent|according to|volgens|selon|reports?|"
                        r"rapporte|meldt|claims?|rumou?r|gerucht|rumeur|thinks?|denkt|denken|pense\w*|aurait|zou)\b", _I)
REPORTED_RX = re.compile(r"(still (says|talks|lists|mentions|has|writes)|\blists\b|\bmentions?\b|talks about|"
                         r"heeft het over|parle de|tweeted|getweet|a tweeté|thinks there|denkt dat|pense qu|"
                         r"writing \"|already writing|schrijft|écrit|op X:|on X:|sur X:)", _I)
QUOTED_RX = re.compile(r"[\"“'‘][^\"”'’]{8,}[\"”'’]")
NEG_BEFORE_RX = re.compile(r"(\bnot|\bniet|\bpas|\bgeen|\bno|\bnon|\binstead of|\bau lieu de|"
                           r"\bin plaats van|\bstop using|\bnot yet|\bnog niet|\bpas encore)\s*[\"'“]?\s*$", _I)

MOD_WORST = re.compile(r"\b(worst[- ]?case|pire cas|scénario du pire|slechtste geval|in het ergste geval)\b", _I)
MOD_FORECAST = re.compile(r"\b(forecast|expected|expect|verwacht|prévu|prévision|attendu|could|might|"
                          r"possible|mogelijk|risk|risque|risico|peak|piek|pointe|ETA)\b", _I)
MOD_ESTIMATE = re.compile(r"\b(estimate[sd]?|estimation|estimé\w*|estime|schatting|geschat|grootteorde|"
                          r"based on MW|op basis van MW|first estimate|eerste schatting)\b", _I)
MOD_APPROX = re.compile(r"(~|\bapprox\w*|\bca\.|\bcirca|\benviron|\bongeveer|\babout\b|\bsome\b|"
                        r"\bplus de\b|\bmeer dan\b|\bmore than\b|\baround\b|\brond de\b)", _I)
MOD_PLANNED = re.compile(r"\b(plan(ned)?|step \d|stap \d|étape \d|will|zal|zullen|sera|to be|"
                         r"prepare|voorbereid|préparé|scheduled|gepland)\b", _I)
MOD_REQUESTED = re.compile(r"\b(request(ed|s)?|asks?|asked|vraagt|gevraagd|demande\w*|please|gelieve)\b", _I)

DSOS = {"fluvius": "Fluvius", "sibelga": "Sibelga", "ores": "ORES", "resa": "RESA", "aieg": "AIEG",
        "aiesh": "AIESH", "rew": "REW"}
REGIONS = {"kempen": "Kempen", "charleroi": "Charleroi", "brussel": "Brussels", "brussels": "Brussels",
           "bruxelles": "Brussels", "halle": "Halle", "pajottenland": "Halle", "luxembourg": "Luxembourg",
           "luxemburg": "Luxembourg", "arlon": "Arlon", "antwerpen": "Antwerp", "antwerp": "Antwerp",
           "liege": "Liège", "liège": "Liège", "hainaut": "Hainaut", "henegouwen": "Hainaut",
           "limburg": "Limburg", "vlaams-brabant": "Flemish Brabant", "flemish brabant": "Flemish Brabant",
           "herstal": "Herstal", "seraing": "Seraing", "mol": "Kempen", "balen": "Kempen", "dessel": "Kempen"}
# Which DSO serves a region (public knowledge, used only to group customer figures).
REGION_DSO = {"Kempen": "Fluvius", "Halle": "Fluvius", "Antwerp": "Fluvius", "Limburg": "Fluvius",
              "Flemish Brabant": "Fluvius", "Charleroi": "ORES", "Hainaut": "ORES", "Luxembourg": "ORES",
              "Arlon": "ORES", "Brussels": "Sibelga", "Liège": "RESA", "Herstal": "RESA", "Seraing": "RESA"}
_SCOPE_RX = re.compile(r"\b(" + "|".join(sorted(map(re.escape, list(DSOS) + list(REGIONS)), key=len, reverse=True))
                       + r")\b", _I)

CUSTOMER_RX = re.compile(r"\b(customers?|klanten|clients?|afnemers|households|gezinnen|ménages|foyers|"
                         r"aansluitingen|EANs?|DSO[- ]cijfers|DSO figures?)\b", _I)
CUST_RESTORED_RX = re.compile(r"(re-?supplied|réalimenté\w*|\bterug\b|\bback\b|restored|hersteld|weer stroom|"
                              r"opnieuw stroom|reconnected|rebranché\w*)", _I)
CUST_STILL_RX = re.compile(r"\b(still|nog|encore|remaining|resterend|restant\w*|toujours)\b", _I)
CUST_TOTAL_RX = re.compile(r"\b(total|totaal|in totaal|au total|in all)\b|=", _I)

# "all customers have power again": the end of an outage is usually said in words, without a number
_BACK = (r"(back|re-?supplied|restored|supplied|have\s+power|terug|gevoed|opnieuw\s+stroom|weer\s+stroom|hebben\s+stroom|"
         r"hersteld|réalimentés?|alimentés?)")
ALL_BACK_RX = re.compile(r"\b(all|alle|tous\s+(les|nos)|tous)\s+([\d.,]+\s+|(fluvius|sibelga|ores|resa)\W+(sibelga|fluvius|ores|resa)?\s*)?"
                         r"(customers?|klanten|clients?)\b[^.;|]{0,70}?\b" + _BACK + r"\b|\ball\s+load\s+restored\b", _I)
REGION_BACK_RX = re.compile(r"\b(brussels?|bruxelles|halle|kempen|charleroi|herstal)\s+(is\s+)?(fully|volledig|completely|all|entièrement)\s+"
                            r"(back|restored|terug|hersteld|rétablie?)\b", _I)
NOT_YET_RX = re.compile(r"\b(almost|nearly|bijna|presque|not|niet|pas|nog|until|tot|when|once|zodra|wanneer|dès|if|als|will|zal|zullen|sera|seront|"
                        r"expect\w*|verwacht\w*|prévu\w*|before|within|binnen)\b", _I)

POWER_UNIT_RX = re.compile(r"(?P<num>\d{1,3}(?:[\u202f\u00a0 ]\d{3})+|\d+(?:[.,]\d+)*)\s*(?P<unit>GW|MW|gigawatts?|megawatts?)\b", _I)
TOPIC_RX = {
    "offshore": re.compile(r"\b(offshore|wind|éolien\w*|windproductie|wind op zee|windparken)\b", _I),
    "pv": re.compile(r"\b(PV|solar|zonne\w*|photovolt\w*|solaire|inverters?|omvormers?|onduleurs?|SunLink)\b", _I),
    "imports": re.compile(r"\b(imports?|invoer|importations?)\b", _I),
    "shortfall": re.compile(r"\b(shortfall|tekort|déficit|deficit)\b", _I),
    "load": re.compile(r"\b(load|charge|belasting|verbruik)\b", _I),
    "installed": re.compile(r"\b(installed|geïnstalleerd|installée?s?|capacity|capaciteit|capacité)\b", _I),
    "loss": re.compile(r"\b(lost?|loss|figure|cijfer|chiffre|verlies|perte|perdu|uitval|uitgevallen|drop|dropped|wegvallen|valt\s+\w*\s*weg|"
                       r"weg|shutdown|cut-out|disconnected|afgeschakeld|déconnecté\w*|off)\b", _I),
}

LS_RX = re.compile(r"(load[- ]?shedding|afschakel\w*|schijven|schijf|tranches?|délestage|delestage)", _I)
LS_NOT_RX = re.compile(r"(not activated|niet geactiveerd|geen activering|geen afschakeling|pas activé|non activé|"
                       r"prépar\w*|pas d'activation|geen activatie|no activation|"
                       r"prepared only|PREPARED|is prepared|voorbereid|préparé|prepare\b|no load[- ]?shedding|"
                       r"NOT activated|aucun délestage)", _I)
LS_YES_RX = re.compile(r"\b(activated|geactiveerd|activé|actief|in werking|afgeschakeld wordt)\b", _I)

CYBER_RX = re.compile(r"(cyber[- ]?attac?k\w*|cyberaanval\w*|cyberattaque\w*|hack\w*|gehackt|piraté\w*|"
                      r"cyber incident|cyberincident)", _I)
CYBER_NOT_RX = re.compile(r"(not confirmed|niet bevestigd|pas confirmé|non confirmé|unconfirmed|under investigation|"
                          r"onderzoek loopt|en cours d'investigation|do not say|don't confirm|not use|niet gebruiken|"
                          r"we do not use|geen cijfer|still under investigation|not aligned)", _I)
CYBER_YES_RX = re.compile(r"(confirmed|bevestigd|confirmé\w*|confirms|due to a cyber|caused by a cyber|"
                          r"by a cyber|door een cyber|suite à une cyber)", _I)

FIRE_RX = re.compile(r"\b(fire|brand|vuur|incendie|feu|brandweer(?= is nog bezig))\b(?!\s+de signalisation)", _I)
FIRE_COUNT_RX = re.compile(r"\b(?P<n>one|two|three|ONE|TWO|1|2|3|één|twee|drie|un seul|une seule|deux|trois|only one|seulement un)\s+"
                           r"(?:\w+\s+){0,1}(?P<w>fires?|branden|brand|incendies?|feux)\b", _I)
FIRE_OUT_RX = re.compile(r"(extinguished|geblust|éteint|fire is out|brand is uit|vuur\b[^.]{0,25}\bis uit|fire\b[^.]{0,25}\bis out|is out\b(?! of)|put out)", _I)
FIRE_NEG_RX = re.compile(r"(not|niet|NIET|pas|nog niet|not yet|pas encore|non)\s+(\w+\s+)?$", _I)
FIRE_COND_RX = re.compile(r"\b(after|na|après|once|zodra|as soon as|dès que|when|wanneer|lorsque|until|tot|jusqu\w*|if|als|si|kunnen we|can we|peut-on)\b[^.]{0,30}$", _I)
FIRE_CTRL_RX = re.compile(r"(under control|onder controle|maîtrisé|sous contrôle)", _I)
FIRE_ON_RX = re.compile(r"(still burning|nog bezig|brandt nog|toujours en feu|en cours|ongoing|is burning|"
                        r"on site|ter plaatse|sur place|bezig in|still on fire|"
                        r"fire brigade (is )?(still )?(working|busy))", _I)

SEC_RX = re.compile(r"(intrusion|intrusie|inbraak|sabotage|sabotag\w*|shots?\b|tirs?\b|schoten|geschoten|"
                    r"drone\s+(above|boven|au-dessus|over|sighting|spotted|gezien|observed|waargenomen)|"
                    r"(second|tweede|deuxième)?\s*(short\s+)?drone sighting|survol|doorgeknipt|cut fence|clôture coupée|"
                    r"break-?in)", _I)
SEC_FALSE_RX = re.compile(r"(false alarm|vals alarm|fausse alerte|no intrusion|geen inbraak|pas d'intrusion|"
                          r"nothing found|niets gevonden|rien trouvé|no sign|geen sporen|aucune trace|nothing abnormal|"
                          r"niets abnormaals|rien d'anormal|maintenance team|onderhoudsploeg|équipe de maintenance|= maintenance|"
                          r"geen sabotage|no sabotage|pas de sabotage|no indication of sabotage|geen indicatie|"
                          r"aucune indication)", _I)
SEC_CONF_RX = re.compile(r"(confirm\w*|bevestigd|BEVESTIGD|confirmé\w*)", _I)

ASSET_OUT_RX = re.compile(r"(\btrip(ped|s)?\b|\bout\b|\bOUT\b|\buit\b|uit dienst|buiten dienst|hors service|"
                          r"hors tension|d[ée]clench\w*|spanningsloos|zonder spanning|sans tension|\blost\b|verloren|"
                          r"\bperdu\w*|mislukt|(mise |mis )?à la terre|\bperte d\w+|\bloss of\b|verlies van|geaard|\bearthed\b|\bgrounded\b|consign[ée]\w*|"
                          r"vrijgeschakeld|out of service|\bfailed\b|échoué|\bdown\b|in the dark|dans le noir|uitgevallen|"
                          r"\bopen\b|opened|geopend|ouvert\w*|N-0\b)", _I)
ASSET_IN_RX = re.compile(r"(\bback\b|in service|en service|remis\w* en service|\bterug\b|weer in dienst|in dienst\b|"
                         r"réalimenté\w*|re-?energi[sz]ed|onder spanning|sous tension|\brestored\b|\bhersteld\b|"
                         r"ingeschakeld|available|beschikbaar|disponible|restituée?|\brepris\w*|\breprise\b|back in service)", _I)
ASSET_NOT_IN_RX = re.compile(r"(not|niet|pas|nog niet|not yet|pas encore|non|bijna|almost|presque|nearly|quasi)\s+(\w+\s+)?$", _I)
INDIRECT_Q_RX = re.compile(r"\b(asks?|asked|vraagt|vragen|demande\w*|wil(len)? weten|wants? to know)\b.{0,40}?"
                           r"\b(when|wanneer|quand|whether|if|of|si|how|hoe|comment|why|waarom|pourquoi)\b", _I)
GRID_WORDS_RX = re.compile(r"\b(kV|post|substation|poste|station|circuit|line|lijn|ligne|bay|veld|travée|busbar|"
                           r"rail|TR\d|transfo\w*|cable|kabel|câble)\b", _I)
CLOCK_RX = re.compile(r"(?<![\d.,])(?P<h>[01]?\d|2[0-3])\s?(?:[:hu]|\.(?=\d{2}\b))\s?(?P<m>[0-5]\d)(?!\d)")
ETA_RX = re.compile(r"\b(expected|verwacht|prévu\w*|attendu\w*|ETA|ready|klaar|einde|end|fin|around|rond|vers|"
                    r"completion|terminé|voltooid)\b[^.;/|]{0,30}?(?<!\d)(?P<h>[01]?\d|2[0-3])\s?[:hu](?![a-z])\s?(?P<m>[0-5]\d)?",
                    _I)
# a time that is not an expected end time: a duration ("at least 4 hours", "min 24h"), something that already
# happened ("in service 18:52", "thawed 18:20"), or two times compared in a post-mortem ("11:00 vs 13:00")
NOT_ETA_BEFORE_RX = re.compile(r"\b(at least|min|minimum|minstens|au moins|binnen|within|dans les|gedurende|pendant|take|duurt|"
                               r"in service|in dienst|en service|thawed|since|sinds|depuis|restored|hersteld)\s*(at|om|à|:)?\s*$", _I)
NOT_ETA_AFTER_RX = re.compile(r"^\s*(hours?|uur|heures?|vs\b)", _I)
# a limit or an extra amount is not how much is being imported
NOT_IMPORT_RX = re.compile(r"\b(limit\w*|max\w*|additional|extra|bijkomend\w*|supplémentaire\w*|plafond|capacity|capaciteit)\b", _I)


def is_eta(text: str, start: int, end: int) -> bool:
    """Is the time at text[start:end] an expected end time (and not a duration or a past event)?"""
    return not (NOT_ETA_BEFORE_RX.search(text[max(0, start - 24):start]) or NOT_ETA_AFTER_RX.search(text[end:end + 8]))

ACK_RX = re.compile(r"(acknowledg\w*|\back(ed)?\b|bien reçu|goed ontvangen|\bontvangen\b|\breceived\b|\bnoted\b|"
                    r"genoteerd|\bnoté\b|copy that|\broger\b|understood|begrepen|\bcompris\b|accusé de réception|"
                    r"bevestigt ontvangst|confirms receipt|^\s*(confirmed|correct|klopt|bevestigd|d'accord|akkoord)\b[.!,]|"
                    r"^\s*(ok|okay|oké),?\s+(thanks|merci|bedankt|noted|clear|duidelijk|understood|begrepen|compris)\b)", _I)
RECEIPT_RX = re.compile(r"(passen (hun|het) \w+ aan|adapts?|updated? (their|its)|corrigeert|corrected in|"
                        r"will send a correction|stuurt correctie|krijgt|gets|receives|reçoit)", _I)

# spoken numbers in speech-to-text transcripts
_UNITS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
          "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
          "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_SCALES = {"hundred": 100, "thousand": 1000, "million": 1_000_000}
_NUMWORD = r"(?:" + "|".join(list(_UNITS) + list(_TENS) + list(_SCALES)) + r")"
_SPOKEN_RX = re.compile(
    r"\b(?P<int>" + _NUMWORD + r"(?:[\s-]+(?:and\s+)?" + _NUMWORD + r")*)"
    r"(?:\s+point\s+(?P<dec>(?:" + "|".join(_UNITS) + r")(?:\s+(?:" + "|".join(_UNITS) + r"))*)"
    r"|\s+and\s+a\s+(?P<half>half))?\b", _I)


def _words_to_int(words: str) -> int | None:
    total, current = 0, 0
    for w in re.split(r"[\s-]+", words.lower()):
        if w == "and" or not w:
            continue
        if w in _UNITS:
            current += _UNITS[w]
        elif w in _TENS:
            current += _TENS[w]
        elif w == "hundred":
            current = max(current, 1) * 100
        elif w in ("thousand", "million"):
            total += max(current, 1) * _SCALES[w]
            current = 0
        else:
            return None
    return total + current


_KV_WORDS = {"three eighty": "380", "two twenty": "220", "one fifty": "150", "one ten": "110"}
_KV_SPOKEN_RX = re.compile(r"\b(three eighty|two twenty|one fifty|one ten)(?:\s+(?P<num>(?:" + "|".join(
    list(_UNITS) + list(_TENS)) + r")(?:[\s-](?:" + "|".join(list(_UNITS)) + r"))?))?\b", re.I)


def _normalise_kv(text: str) -> str:
    def repl(m: re.Match) -> str:
        kv = _KV_WORDS[m.group(1).lower()]
        out = kv
        if m.group("num"):
            n = _words_to_int(m.group("num"))
            if n is not None:
                out = f"{kv}.{n}"
        return out.ljust(len(m.group(0)))
    return _KV_SPOKEN_RX.sub(repl, text)


def normalise_spoken(text: str) -> str:
    """'one point nine gigawatt' -> '1.9 gigawatt'; 'six hundred fifty thousand' -> '650000'.

    Keeps the string length identical by padding, so offsets into the original stay valid."""
    def repl(m: re.Match) -> str:
        n = _words_to_int(m.group("int"))
        if n is None:
            return m.group(0)
        if m.group("dec"):
            digits = "".join(str(_UNITS[w]) for w in m.group("dec").lower().split())
            out = f"{n}.{digits}"
        elif m.group("half"):
            out = f"{n}.5"
        else:
            out = str(n)
        return out.ljust(len(m.group(0)))
    return _SPOKEN_RX.sub(repl, _normalise_kv(text))


# --------------------------------------------------------------------------- numbers

def parse_number(raw: str, unit: str | None = None) -> float | None:
    s = raw.strip().replace(" ", "").replace(" ", "").replace(" ", "")
    s = s.lstrip("~")
    k = 1.0
    if s.lower().endswith("k"):
        k, s = 1000.0, s[:-1]
    if not s:
        return None
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", s):        # 650,000 / 650.000 / 1,900
        return float(re.sub(r"[.,]", "", s)) * k
    if re.fullmatch(r"\d+[.,]\d+", s):
        return float(s.replace(",", ".")) * k
    if re.fullmatch(r"\d+", s):
        return float(s) * k
    return None


def to_mw(value: float, unit: str) -> float:
    return value * 1000 if unit.lower().startswith("g") else value


_CUST_NUM_RX = re.compile(
    r"(?<![\w.,:])(?P<a>~?\d{1,3}(?:[.,   ]\d{3})+|~?\d+(?:[.,]\d+)?\s?[kK]\b|~?\d{4,7})"
    r"(?:\s*(?:à|a|to|tot|-|–)\s*(?P<b>\d{1,3}(?:[.,   ]\d{3})+|\d+\s?[kK]\b|\d{4,7}))?")


# --------------------------------------------------------------------------- clause splitting

_ABBREV_END = re.compile(r"\b(ca|approx|env|vs|nr|no|cf|incl|min|max|e\.g|i\.e|Mr|Mrs|Dr|St|resp)\.$", _I)


def split_clauses(text: str) -> list[tuple[int, int]]:
    """Clause boundaries: newlines, ' / ' (joined rows), ';', and sentence ends ('ca. 30.000' stays whole)."""
    pieces: list[list[int]] = []
    start, prev_sep = 0, ""
    for m in list(re.finditer(r"\n+|\s/\s|;\s|(?<=[.!?])\s+(?=[A-Z0-9\"'(!\[À-Ý~])", text)) + [None]:
        end = m.start() if m else len(text)
        if text[start:end].strip():
            if pieces and prev_sep.strip() == "" and "\n" not in prev_sep and \
                    _ABBREV_END.search(text[pieces[-1][0]:pieces[-1][1]].rstrip()):
                pieces[-1][1] = end
            else:
                pieces.append([start, end])
        if m:
            start, prev_sep = m.end(), m.group(0)
    return [(a, b) for a, b in pieces]


# --------------------------------------------------------------------------- extractor

@dataclass
class _Clause:
    start: int
    end: int
    raw: str      # original text
    norm: str     # same length; spoken numbers normalised
    mentions: list[Mention]


class Extractor:
    """Deterministic claim extraction for one scenario. Keeps a little discourse state
    (the site of the fire currently discussed) so 'the fire is out' can be bound, and
    marks such bindings as inferred."""

    def __init__(self, grid: Grid, scenario: str, scenario_date: str):
        self.grid = grid
        self.scenario = scenario
        self.date = scenario_date
        self.fire_sites: list[tuple[str, str]] = []   # (subject, label)
        self._msg_pred: tuple[str, str | None] | None = None
        self._off = "+01:00"

    # ---- helpers
    def _clock(self, h: str, m: str | None) -> str:
        return f"{self.date}T{int(h):02d}:{int(m or 0):02d}:00{self._off}"

    def _mk(self, ev: dict, cl: _Clause, n: int, **kw) -> Claim:
        cid = hashlib.sha1(f"{ev['scenario']}|{ev['id']}|{cl.start}|{n}|{kw['predicate']}|{kw['subject']}|"
                           f"{kw.get('scope')}|{kw['value']}".encode()).hexdigest()[:16]
        span = cl.raw.strip()
        lead = len(cl.raw) - len(cl.raw.lstrip())
        kw.setdefault("qualifiers", [])
        kw.setdefault("value_num", None)
        kw.setdefault("value_low", None)
        kw.setdefault("value_high", None)
        kw.setdefault("unit", PREDICATES[kw["predicate"]].get("unit"))
        kw.setdefault("scope", None)
        kw.setdefault("polarity", "affirmed")
        kw.setdefault("valid_from", None)
        return Claim(id=f"c-{cid}", scenario=ev["scenario"], event_id=ev["id"], reported_at=ev["sent_at"],
                     span=span, span_start=cl.start + lead, span_end=cl.start + lead + len(span), **kw)

    def _modality(self, text: str, default: str = "observed") -> str:
        if MOD_WORST.search(text):
            return "worst-case"
        if MOD_ESTIMATE.search(text):
            return "estimate"
        if MOD_FORECAST.search(text):
            return "forecast"
        return default

    def _quals(self, ev: dict, text: str) -> list[str]:
        q = []
        if QUESTION_RX.search(text.strip()) or re.search(r"\?(\s|$|[!?])", text) or INDIRECT_Q_RX.search(text):
            q.append("question")
        if HEARSAY_RX.search(text):
            q.append("hearsay")
        if MOD_APPROX.search(text):
            q.append("approximate")
        if REPORTED_RX.search(text) or QUOTED_RX.search(text):
            q.append("reported-speech")
        if ev.get("source") == "transcript":
            q.append("speech-to-text")
        if ev.get("source") in ("press", "social") and ev.get("kind") == "publication" or \
                (ev.get("source") == "social" and not (ev.get("fields") or {}).get("official")):
            q.append("secondary-source")
        if (ev.get("fields") or {}).get("status") == "draft":
            q.append("draft")
        if ev.get("time_quality") == "export" and ev.get("source") in ("logging", "notes"):
            q.append("summary-snapshot")
        return q

    def _site_subject(self, site_id: str) -> tuple[str, str]:
        st = self.grid.stations[site_id]
        return f"site:{site_id}", st.name

    def _circuit_label(self, cid: str) -> str:
        cs = self.grid.by_circuit.get(cid, [])
        if cs:
            c = cs[0]
            return f"{cid} {c.from_name} - {c.to_name}"
        return cid

    def _pair_circuits(self, a: Mention, b: Mention) -> list[str]:
        if len(a.ids) != 1 or len(b.ids) != 1:
            return []
        sa, sb = a.ids[0], b.ids[0]
        out = sorted({c.circuit_id for c in self.grid.circuits if c.kind == "line" and
                      {c.from_site, c.to_site} == {sa, sb}})
        return out

    def _targets(self, cl: _Clause) -> list[tuple[int, int, str, str, str, list[str], bool]]:
        """Assets named in a clause: (start, end, subject, label, type, candidates, place_only)."""
        ms = cl.mentions
        has_circuit = any(m.kind == "circuit" for m in ms)
        out = []
        i = 0
        while i < len(ms):
            m = ms[i]
            if m.kind == "circuit":
                for cid in m.ids:
                    out.append((m.start, m.end, f"circuit:{cid}", self._circuit_label(cid), "circuit", [], False))
                i += 1
                continue
            nxt = ms[i + 1] if i + 1 < len(ms) else None
            if (not has_circuit and nxt is not None and nxt.kind == "station"
                    and re.fullmatch(r"\s*[-–/]?\s*", cl.norm[m.end - cl.start:nxt.start - cl.start] or "")):
                cids = self._pair_circuits(m, nxt)
                if cids:
                    if re.search(r"\b(one of|une des|één van|l'une des|un des)\b", cl.norm, _I):
                        out.append((m.start, nxt.end, f"unresolved:{m.text}-{nxt.text}",
                                    f"{m.text}-{nxt.text} (which circuit?)", "unresolved",
                                    [f"circuit:{c}" for c in cids], False))
                    else:
                        for cid in cids:
                            out.append((m.start, nxt.end, f"circuit:{cid}", self._circuit_label(cid), "circuit", [],
                                        False))
                    i += 2
                    continue
            if len(m.ids) > 1:
                out.append((m.start, m.end, f"unresolved:{m.text}", f"{m.text} (ambiguous)", "unresolved",
                            [f"site:{s}" for s in m.ids], False))
            else:
                subj, label = self._site_subject(m.ids[0])
                place_only = m.place_name and (not GRID_WORDS_RX.search(cl.norm) or re.search(
                    r"(région|regio|region|province|provincie|ville|stad|town|city|commune|gemeente)\s+(de\s+|van\s+)?$",
                    cl.norm[:m.start - cl.start], _I))
                out.append((m.start, m.end, subj, label, "site", [], place_only))
            i += 1
        return out

    # ---- per predicate
    def _asset_status(self, ev, cl, out):
        targets = self._targets(cl)
        if not targets:
            return
        if re.search(r"\b(fire|brand|vuur|feu|incendie)\b[^.]{0,30}\bis (out|uit)\b", cl.norm, _I):
            return                        # the fire is out, not the substation
        header = re.match(r"^\W*([^:|]{2,32}):", cl.norm)
        head_val = None
        if header and header.end() <= targets[0][0] - cl.start + 1:
            hi, ho = ASSET_IN_RX.search(header.group(1)), ASSET_OUT_RX.search(header.group(1))
            head_val = "out" if ho and not hi else ("in_service" if hi and not ho else None)
        prev_value = None
        for idx, (s, e, subj, label, typ, cands, place_only) in enumerate(targets):
            if place_only:
                continue
            if re.search(r"(côté|kant|zijde|\bside|direction|richting|\bvers|depuis|\bvia|\bfrom|vanuit|van uit)\s*$",
                         cl.norm[max(0, s - cl.start - 14): s - cl.start], _I):
                continue              # a reference point ('energised from Fleurus', 'Quaregnon side'), not the subject
            seg_end = targets[idx + 1][0] if idx + 1 < len(targets) and targets[idx + 1][0] > e else cl.end
            after = cl.norm[e - cl.start: seg_end - cl.start]
            before = cl.norm[: s - cl.start] if idx == 0 else ""
            parts = re.split(r"[,;]", after)
            seg = parts[0]
            if len(seg.strip(" .:-()")) < 3 and len(parts) > 1:
                seg = parts[1]
            seg = seg[:80]
            value = None
            mi = ASSET_IN_RX.search(seg)
            mo = ASSET_OUT_RX.search(seg)
            if mi and (not mo or mi.start() <= mo.start()):
                value = "out" if ASSET_NOT_IN_RX.search(seg[:mi.start()]) else "in_service"
            elif mo:
                value = "out"
            elif before:
                mi, mo = ASSET_IN_RX.search(before), ASSET_OUT_RX.search(before)
                if mo and not mi:
                    value = "out"
                elif mi and not mo:
                    value = "out" if ASSET_NOT_IN_RX.search(before[:mi.start()]) else "in_service"
            if value is None and idx and prev_value and re.fullmatch(r"\s*(et|en|and|,|/|&|\+)\s*", cl.norm[targets[idx - 1][1] - cl.start: s - cl.start]):
                value = prev_value        # '220.142 et 220.143': what is said about one is said about both
            if value is None and head_val:
                value = head_val
            prev_value = value
            if value is None:
                continue
            modality = "observed"
            if MOD_PLANNED.search(seg[:50]) and not re.search(r"\b(back|terug|in service|tripped|lost)\b", seg, _I):
                modality = "planned"
            if re.search(r"\b(expected|verwacht|prévu|ETA|ready ~|klaar|dans quelques minutes|in a few minutes|"
                         r"binnen enkele minuten|soon|bientôt|straks)\b", seg, _I):
                modality = "forecast"
            vf = None
            mc = CLOCK_RX.search(seg)
            if mc:
                vf = self._clock(mc.group("h"), mc.group("m"))
            else:
                lead = re.match(r"^\W*(?P<h>[01]?\d|2[0-3])\s?[:hu]\s?(?P<m>[0-5]\d)\b", cl.norm[: s - cl.start])
                if lead:
                    vf = self._clock(lead.group("h"), lead.group("m"))
            quals = self._quals(ev, cl.raw)
            conf = 0.85 if typ != "unresolved" else 0.5
            out.append(self._mk(ev, cl, len(out), subject=subj, subject_label=label, subject_type=typ,
                                predicate="asset_status", value=value, modality=modality, valid_from=vf,
                                qualifiers=quals, candidates=cands, extraction_confidence=conf))

    def _security(self, ev, cl, out):
        if not SEC_RX.search(cl.norm):
            return
        all_t = self._targets(cl)
        targets = [t for t in all_t if not t[6] and t[4] == "site"] or [t for t in all_t if t[4] == "site"] or \
            [t for t in all_t if not t[6]]
        value = "false_alarm" if SEC_FALSE_RX.search(cl.norm) else (
            "confirmed" if SEC_CONF_RX.search(cl.norm) and not re.search(r"\b(not|niet|pas|non)\s+confirm", cl.norm, _I)
            else "suspected")
        if not targets:
            return
        for (s, e, subj, label, typ, cands, _p) in targets[:2]:
            out.append(self._mk(ev, cl, len(out), subject=subj, subject_label=label, subject_type=typ,
                                predicate="security_event", value=value, modality="observed",
                                qualifiers=self._quals(ev, cl.raw), candidates=cands,
                                extraction_confidence=0.75 if typ != "unresolved" else 0.5))

    def _fire(self, ev, cl, out):
        t = cl.norm
        mcount = FIRE_COUNT_RX.search(t)
        if mcount:
            n = {"one": 1, "1": 1, "één": 1, "een": 1, "un": 1, "une": 1, "two": 2, "2": 2, "twee": 2, "deux": 2,
                 "three": 3, "3": 3, "drie": 3, "trois": 3}.get(mcount.group("n").lower())
            if n and not re.search(r"feux\b", mcount.group("w"), _I):
                out.append(self._mk(ev, cl, len(out), subject="topic:fires", subject_label="Fires in the incident",
                                    subject_type="topic", predicate="fire_count", value=str(n), value_num=float(n),
                                    unit="count", modality="observed", qualifiers=self._quals(ev, cl.raw),
                                    extraction_confidence=0.85))
        if not FIRE_RX.search(t):
            return
        # a fire on a road is not a fire in a substation ('E40 brand bijna geblust')
        where = f"{t} {ev.get('channel') or ''} {ev.get('title') or ''}"
        if re.search(r"\b[EAN]\d{1,3}\b", where) and not any(x[4] == "site" and x[2] in {s for s, _ in self.fire_sites} for x in self._targets(cl)):
            return
        # 'the fire brigade' alone says nothing about a fire, unless it is said about a place that is burning
        bare = re.sub(r"\bfire (brigade|service|fighters?)\b", "", t, flags=_I)
        burning = {x for x, _ in self.fire_sites}
        here = {x[2] for x in self._targets(cl) if x[4] == "site"}
        if not FIRE_RX.search(bare) and here and not here & burning and burning:
            return
        # a logbook tab or chat group about another place ('380-141 Nevele') is not about the burning substation
        tab = {f"site:{i}" for m in self.grid.find_mentions(f"{ev.get('channel') or ''} {ev.get('title') or ''}") if m.kind != "circuit" for i in m.ids}
        if tab and not here and not tab & burning and burning:
            return
        if re.search(r"\b(extinguished|geblust|éteint)\b\s*(is\s+)?(expected|verwacht|prévu)", t, _I):
            return
        value = None
        mo = FIRE_OUT_RX.search(t)
        if mo and FIRE_COND_RX.search(t[:mo.start()]):
            return
        if mo and FIRE_NEG_RX.search(t[:mo.start()]):
            mo = None
        if mo and re.search(r"\b(bijna|almost|presque|nearly|quasi)\s+$", t[:mo.start()], _I):
            value = "under_control"
        elif mo:
            value = "extinguished"
        elif FIRE_CTRL_RX.search(t):
            value = "under_control"
        elif FIRE_ON_RX.search(t):
            value = "burning"
        if value is None and FIRE_OUT_RX.search(t) and FIRE_COND_RX.search(t[:FIRE_OUT_RX.search(t).start()]):
            return
        fw = FIRE_RX.search(t)
        sites = [x for x in self._targets(cl) if x[4] == "site" and not x[6]]
        known = {s for s, _ in self.fire_sites}
        quals = self._quals(ev, cl.raw)
        asserted = not ({"question", "hearsay", "reported-speech"} & set(quals))
        pick = None
        for x in sites:
            if x[2] in known:
                pick = x
                break
        if pick is None and sites:
            near = min(sites, key=lambda x: abs((x[0] - cl.start) - fw.start()))
            limit = 15 if self.fire_sites else 45
            if abs((near[0] - cl.start) - fw.start()) <= limit:
                pick = near
        if pick is not None:
            subj, label = pick[2], pick[3]
            if value is None:
                if re.search(r"\b(fire|brand|incendie)\s+(TR\d|transfo\w*|in|at|à|op|dans)\b", t, _I) and \
                        not re.search(r"\b(after|na|après|suite à|following|door een|following a)\b", t, _I):
                    value = "burning"
                else:
                    return
            if value == "burning" and asserted:
                self.fire_sites.append((subj, label))
        else:
            if value is None or not self.fire_sites:
                return
            counts: dict[tuple[str, str], int] = {}
            for fs in self.fire_sites:
                counts[fs] = counts.get(fs, 0) + 1
            subj, label = max(counts, key=counts.get)
            quals = quals + ["inferred-subject"]
        if "feu" in t.lower() and re.search(r"feux (de signalisation|tricolores)?\s*(sont\s+)?éteints", t, _I):
            return
        mc = CLOCK_RX.search(t)
        vf = self._clock(mc.group("h"), mc.group("m")) if (mc and value == "extinguished") else None
        out.append(self._mk(ev, cl, len(out), subject=subj, subject_label=label, subject_type="site",
                            predicate="fire_status", value=value, modality="observed", valid_from=vf,
                            qualifiers=quals, extraction_confidence=0.6 if "inferred-subject" in quals else 0.8))

    def _scope(self, text: str, pos: int) -> str | None:
        """DSO or region a customer figure is about: the nearest name before it, with no other
        number and no 'total' in between. A DSO named in the clause wins over a region."""
        best_dso = best_reg = None
        n_figs = sum(1 for x in _CUST_NUM_RX.finditer(text) if (parse_number(x.group("a")) or 0) >= 1000)
        for m in _SCOPE_RX.finditer(text[:pos]):
            gap = text[m.end():pos]
            if (CUST_TOTAL_RX.search(gap) and n_figs > 1) or any((parse_number(x.group("a")) or 0) >= 1000
                                                 for x in _CUST_NUM_RX.finditer(gap)):
                continue
            if re.search(r"\d", gap) and m.group(1).lower() not in DSOS:
                continue
            w = m.group(1).lower()
            if w in DSOS and len(gap) <= 60:
                best_dso = DSOS[w]
            elif w in REGIONS and len(gap) <= 80:
                best_reg = REGIONS[w]
        return best_dso or best_reg

    def _customers(self, ev, cl, out):
        t = cl.norm
        carried = False
        if not CUSTOMER_RX.search(t):
            prev = self._prev_norm or ""
            dso_back = any(re.search(rf"\b{d}\b", t, _I) for d in DSOS) and any(
                (parse_number(x.group("a")) or 0) >= 10000 and re.match(r"\s*(réalimenté\w*|re-?supplied)", t[x.end():], _I)
                for x in _CUST_NUM_RX.finditer(t))                 # "ORES: 230.000 réalimentés."
            if not dso_back and not (CUSTOMER_RX.search(prev) and _SCOPE_RX.search(t) and
                                     any((parse_number(x.group("a")) or 0) >= 10000 for x in _CUST_NUM_RX.finditer(t))):
                return
            carried = not dso_back
        nums = list(_CUST_NUM_RX.finditer(t))
        for i, m in enumerate(nums):
            a = parse_number(m.group("a"))
            b = parse_number(m.group("b")) if m.group("b") else None
            if a is not None and b and a < 1000 <= b:
                a *= 1000
            if a is None or a < 1000:
                continue
            if re.search(r"(>|<|≥|more than|plus de|meer dan|over|above|boven|au-delà de)\s*$", t[max(0, m.start() - 14):m.start()], _I):
                continue
            # skip clock-like and year-like numbers
            if re.fullmatch(r"20\d\d", m.group("a")):
                continue
            if any(g.start <= m.start() + cl.start < g.end for g in cl.mentions) or \
                    re.match(r"(380|220|150|110|70|36|30)\.\d", m.group("a")):
                continue
            lo, hi = (a, b) if b else (a, a)
            val = (lo + hi) / 2
            pre = t[max(0, m.start() - 60):m.start()]
            post = t[m.end():m.end() + 45]
            ctx = pre[-25:] + " " + post[:12] + (" " + (self._prev_norm or "") if carried else "")
            metric = "customers_affected"
            if CUST_RESTORED_RX.search(post[:30]) or re.search(r"(re-?supplied|réalimenté|terug|back)\s*:?\s*$", pre, _I):
                metric = "customers_restored"
            elif CUST_STILL_RX.search(ctx):
                metric = "customers_without_power"
            scope = self._scope(t, m.start())
            if scope is None:
                rest = t[m.end():]
                regs = {REGIONS.get(x.group(1).lower()) or DSOS.get(x.group(1).lower()) for x in _SCOPE_RX.finditer(rest)}
                first = _SCOPE_RX.search(rest[:40])
                if first and len(regs) == 1 and re.search(r"\b(in|à|dans|en|op)\s+(de\s+|la\s+|le\s+)?$",
                                                         rest[:first.start()], _I):
                    scope = regs.pop()
            if scope is None and ((ev.get("author") or {}).get("org") in DSOS.values()):
                scope = ev["author"]["org"]          # a DSO reporting its own total
            scope = REGION_DSO.get(scope, scope) or "total"
            neg = bool(NEG_BEFORE_RX.search(t[:m.start()][-25:])) or bool(
                re.search(r"(->|→)\s*$", t[:m.start()]) is None and re.search(r"^\s*(->|→)", post))
            modality = "estimate" if MOD_ESTIMATE.search(t) else "observed"
            if re.search(r"\b(earlier|eerder|précédent|was an estimate)\b", ctx, _I):
                neg = True
            out.append(self._mk(ev, cl, len(out), subject="topic:customers", subject_label="Customers",
                                subject_type="topic", predicate=metric, scope=scope, value=str(int(round(val))),
                                value_num=val, value_low=lo, value_high=hi, unit="customers", modality=modality,
                                polarity="negated" if neg else "affirmed",
                                qualifiers=self._quals(ev, cl.raw), extraction_confidence=0.8))

    def _all_back(self, ev, cl, out):
        """'Fluvius: alle klanten terug' -> 0 customers still without power, for that grid company (or in total)."""
        t = cl.norm
        for rx in (ALL_BACK_RX, REGION_BACK_RX):
            m = rx.search(t)
            if not m or NOT_YET_RX.search(m.group(0)) or NOT_YET_RX.search(t[max(0, m.start() - 22):m.start()]):
                continue
            # which customers: places named in the statement itself, else the grid company speaking, else everybody
            area = t[:m.start()][-30:] + m.group(0) if rx is ALL_BACK_RX else m.group(0)
            names = [DSOS.get(x.group(1).lower()) or REGION_DSO.get(REGIONS.get(x.group(1).lower(), "")) for x in _SCOPE_RX.finditer(area)]
            scopes = list(dict.fromkeys(n for n in names if n))
            if not scopes and (ev.get("author") or {}).get("org") in DSOS.values():
                scopes = [ev["author"]["org"]]
            for scope in scopes or ["total"]:
                out.append(self._mk(ev, cl, len(out), subject="topic:customers", subject_label="Customers",
                                    subject_type="topic", predicate="customers_without_power", scope=scope, value="0",
                                    value_num=0.0, value_low=0.0, value_high=0.0, unit="customers", modality="observed",
                                    qualifiers=self._quals(ev, cl.raw), extraction_confidence=0.8))
            return

    def _power(self, ev, cl, out):
        t = cl.norm
        ms = list(POWER_UNIT_RX.finditer(t))
        # bare numbers after 'not' inherit the unit of the clause: "1.9 GW not 2.8"
        if ms:
            unit = ms[0].group("unit")
            for bm in re.finditer(r"\b(not|niet|pas|instead of)\s+(?P<num>\d+[.,]\d+)\b(?!\s*(GW|MW|giga|mega))", t, _I):
                ms.append(_Fake(bm.start("num"), bm.end("num"), bm.group("num"), unit))
        last_pred = None
        for m in sorted(ms, key=lambda x: x.start()):
            v = parse_number(m.group("num"))
            if v is None:
                continue
            mw = to_mw(v, m.group("unit"))
            prev_num = max([x.end() for x in ms if x.end() <= m.start()] + [0])
            near_before = t[max(prev_num, m.start() - 45): m.start()]
            nxt = re.search(r"\d", t[m.end():])
            after = t[m.end(): m.end() + min(70, nxt.start() if nxt else 70)]
            if not (TOPIC_RX["offshore"].search(near_before) or TOPIC_RX["pv"].search(near_before)
                    or TOPIC_RX["load"].search(near_before) or TOPIC_RX["imports"].search(near_before)):
                after = re.split(r"[,(]", after)[0]
            else:
                after = after[:25]
            window = near_before + " " + after
            topic = None
            for name in ("offshore", "pv"):
                if TOPIC_RX[name].search(window):
                    topic = name
                    break
            if re.search(r"\b(installed|geïnstalleerd|installée?s?)\b", after + " " + near_before[-20:], _I):
                predicate = "installed_capacity"
            elif TOPIC_RX["imports"].search(near_before[-30:]) or re.match(r"\s*(of )?(imports?|invoer|importations?)\b", after, _I):
                if NOT_IMPORT_RX.search(near_before[-40:]) or NOT_IMPORT_RX.search(after):
                    continue
                predicate = "imports"
            elif TOPIC_RX["shortfall"].search(window):
                predicate = "shortfall"
            elif topic == "offshore" and (TOPIC_RX["loss"].search(window) or MOD_WORST.search(t)):
                predicate = "offshore_loss"
            elif topic == "pv" and (TOPIC_RX["loss"].search(window) or MOD_WORST.search(t)):
                predicate = "pv_loss"
            elif TOPIC_RX["load"].search(window) and TOPIC_RX["loss"].search(window):
                predicate = "load_loss"
            elif last_pred and NEG_BEFORE_RX.search(near_before):
                predicate, topic = last_pred
            elif self._msg_pred and MOD_WORST.search(t):
                predicate, topic = self._msg_pred
            else:
                continue
            last_pred = (predicate, topic)
            if predicate in ("offshore_loss", "pv_loss", "load_loss"):
                self._msg_pred = last_pred
            if predicate in ("imports",) and re.search(r"\d\s*(->|→)\s*$", near_before):
                continue
            subj = {"offshore_loss": ("topic:offshore-wind", "Offshore wind"),
                    "pv_loss": ("topic:residential-pv", "Residential PV"),
                    "load_loss": ("topic:system-load", "System load"),
                    "imports": ("topic:imports", "Imports"),
                    "shortfall": ("topic:adequacy", "Adequacy (evening peak)"),
                    "installed_capacity": ({"offshore": "topic:offshore-wind", "pv": "topic:residential-pv"}
                                           .get(topic or "", "topic:capacity"),
                                           {"offshore": "Offshore wind", "pv": "Residential PV"}.get(topic or "",
                                                                                                    "Capacity"))}[predicate]
            modality = self._modality(window)
            if predicate in ("offshore_loss", "pv_loss", "load_loss") and modality == "forecast" and \
                    not re.search(r"\b(forecast|expected|verwacht|prévu|could|might|possible|risk)\b", window, _I):
                modality = "observed"
            if MOD_WORST.search(t) and predicate in ("pv_loss", "offshore_loss", "load_loss"):
                modality = "worst-case"
            if re.search(r"\b(up to|jusqu'à|tot)\b", near_before[-15:], _I) and modality == "observed" and \
                    MOD_WORST.search(t):
                modality = "worst-case"
            neg = bool(NEG_BEFORE_RX.search(t[:m.start()][-20:]))
            if re.search(r"\bnot what (we|happened)", t[m.end():m.end() + 40], _I) and predicate != "installed_capacity":
                neg = True
            out.append(self._mk(ev, cl, len(out), subject=subj[0], subject_label=subj[1], subject_type="topic",
                                predicate=predicate, value=str(int(round(mw))), value_num=mw, value_low=mw,
                                value_high=mw, unit="MW", modality=modality,
                                polarity="negated" if neg else "affirmed", qualifiers=self._quals(ev, cl.raw),
                                extraction_confidence=0.8))

    def _load_shedding(self, ev, cl, out):
        t = cl.norm
        if not LS_RX.search(t):
            return
        if LS_NOT_RX.search(t):
            value = "not_activated"
        elif LS_YES_RX.search(t) and not re.search(r"\b(if|whether|of|si|als)\b", t[:LS_YES_RX.search(t).start()][-25:], _I):
            value = "activated"
        else:
            return
        quals = self._quals(ev, cl.raw)
        if value == "not_activated":
            quals = [q for q in quals if q != "reported-speech"]
        modality = "observed"
        if value == "activated" and re.search(r"\b(will|zal|could|possible|risk|if)\b", t, _I):
            modality = "forecast"
        out.append(self._mk(ev, cl, len(out), subject="topic:load-shedding", subject_label="Load-shedding plan",
                            subject_type="topic", predicate="load_shedding", value=value, modality=modality,
                            qualifiers=quals, extraction_confidence=0.85))

    def _cyber(self, ev, cl, out):
        t = cl.norm
        if not CYBER_RX.search(t):
            return
        if CYBER_NOT_RX.search(t):
            value = "unconfirmed"
        elif CYBER_YES_RX.search(t):
            value = "confirmed"
        else:
            return
        quals = self._quals(ev, cl.raw)
        if value == "unconfirmed":
            quals = [q for q in quals if q != "reported-speech"]
        out.append(self._mk(ev, cl, len(out), subject="topic:cyber", subject_label="Cyber attribution (PV event)",
                            subject_type="topic", predicate="cyber_attribution", value=value, modality="observed",
                            qualifiers=quals, extraction_confidence=0.75))

    def _eta(self, ev, cl, out):
        t = cl.norm
        m = ETA_RX.search(t)
        if m and not is_eta(t, m.start("h"), m.end()):
            return
        if not m or not re.search(r"\b(expected|verwacht|prévu|attendu|ETA|einde|end|fin|completion|terminé|ready|"
                                  r"klaar)\b", t, _I):
            return
        scope = None
        for sm in _SCOPE_RX.finditer(t[:m.end()]):
            scope = DSOS.get(sm.group(1).lower()) or REGIONS.get(sm.group(1).lower())
        if scope is None:
            sm = _SCOPE_RX.search(t)
            scope = (DSOS.get(sm.group(1).lower()) or REGIONS.get(sm.group(1).lower())) if sm else None
        targets = [x for x in self._targets(cl) if x[4] != "unresolved" and not x[6]] or \
            ([x for x in self._prev_targets if x[4] != "unresolved" and not x[6]] if not scope else [])
        if targets:
            subj, label, typ = targets[0][2], targets[0][3], targets[0][4]
        elif scope:
            subj, label, typ = f"topic:restoration-{fold(scope)}", f"Restoration {scope}", "topic"
        else:
            return
        h, mi = m.group("h"), m.group("m")
        value = f"{int(h):02d}:{int(mi or 0):02d}"
        out.append(self._mk(ev, cl, len(out), subject=subj, subject_label=label, subject_type=typ,
                            predicate="restoration_eta", value=value, modality="forecast",
                            qualifiers=self._quals(ev, cl.raw), extraction_confidence=0.7))

    # ---- main entry
    def extract(self, ev: dict) -> list[Claim]:
        if ev.get("kind") == "system":
            return []
        text = ev.get("text") or ""
        if not text.strip():
            return []
        norm = normalise_spoken(text) if ev.get("source") == "transcript" else text
        self._msg_pred = None
        self._prev_norm, self._prev_targets, self._cur_targets = None, [], []
        self._off = (ev.get("sent_at") or "")[19:] or "+01:00"
        mentions = self.grid.find_mentions(norm)
        out: list[Claim] = []
        for s, e in split_clauses(text):
            cl = _Clause(s, e, text[s:e], norm[s:e], [m for m in mentions if s <= m.start < e])
            n0 = len(out)
            self._cur_targets = self._targets(cl) if cl.mentions else []
            for fn in (self._asset_status, self._security, self._fire, self._customers, self._all_back, self._power,
                       self._load_shedding, self._cyber, self._eta):
                try:
                    fn(ev, cl, out)
                except Exception:  # a rule must never break ingestion of a message
                    continue
            self._prev_norm, self._prev_targets = cl.norm, self._cur_targets or self._prev_targets
            # a duplicated EECOMM section is a copy, not new evidence
            if (ev.get("fields") or {}).get("duplicate_of"):
                for c in out[n0:]:
                    c.qualifiers.append("copy-of-earlier-version")
        # corrections: the message says so, and negated values in it are what it corrects
        is_corr = bool(CORRECTION_RX.search(text)) or bool(re.search(r"(->|→)", text))
        by_key: dict[str, list[Claim]] = {}
        for c in out:
            by_key.setdefault(f"{c.subject}|{c.predicate}|{c.scope}", []).append(c)
        for c in out:
            if c.polarity == "negated":
                continue
            negs = [o.value for o in by_key[f"{c.subject}|{c.predicate}|{c.scope}"] if o.polarity == "negated"
                    and o.value != c.value]
            if is_corr or negs:
                c.is_correction = True
                c.corrects_values = sorted(set(negs))
        # arrow corrections '83.000 -> 38.000': first number corrected by second
        for m in re.finditer(r"(?P<a>\d{1,3}(?:[.,]\d{3})+)\s*(->|→)\s*(?P<b>\d{1,3}(?:[.,]\d{3})+)", text):
            a, b = parse_number(m.group("a")), parse_number(m.group("b"))
            for c in out:
                if c.value_num == a and c.unit == "customers":
                    c.polarity = "negated"
                if c.value_num == b and c.unit == "customers":
                    c.is_correction = True
                    c.corrects_values = sorted(set(c.corrects_values + [str(int(a))]))
        return out

    def acks(self, ev: dict) -> list[Ack]:
        text = (ev.get("text") or "").strip()
        a = ev.get("author") or {}
        party = a.get("cell") or a.get("org")
        if not text or not party or ev.get("kind") not in ("message",):
            return []
        out = []
        m = ACK_RX.search(text)
        if m and len(text) < 400 and "?" not in text:
            out.append(Ack(ev["id"], party, a.get("org") or party, "ack", ev.get("reply_to"),
                           text[max(0, m.start() - 40): m.end() + 80].strip(), ev["sent_at"]))
        elif RECEIPT_RX.search(text) and len(text) < 300:
            m = RECEIPT_RX.search(text)
            out.append(Ack(ev["id"], party, a.get("org") or party, "receipt", ev.get("reply_to"),
                           text[max(0, m.start() - 60): m.end() + 60].strip(), ev["sent_at"]))
        return out


class _Fake:
    """Minimal stand-in for a regex match: a bare number that inherits a unit."""

    def __init__(self, start: int, end: int, num: str, unit: str):
        self._s, self._e, self._g = start, end, {"num": num, "unit": unit}

    def start(self, *_):
        return self._s

    def end(self, *_):
        return self._e

    def group(self, name):
        return self._g[name]


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None
