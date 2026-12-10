"""Unit tests for rule-based extraction and the forward-only relation logic (no database needed)."""
from pathlib import Path

import pytest

from crisisgraph.analysis import assertive, deliveries, relate, source_info
from crisisgraph.claims import Extractor, normalise_spoken, parse_number, split_clauses
from crisisgraph.grid import Grid

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def grid():
    return Grid.load(ROOT / "data" / "grid")


def ev(text, eid="x/1", at="2027-02-11T10:00:00+01:00", source="teams", cell="CCP", org="Elia", person="P",
       recipients=None, kind="message", **kw):
    return {"id": eid, "scenario": "SYN-TEST", "source": source, "kind": kind, "channel": source, "sent_at": at,
            "time_quality": "exact", "text": text, "lang": None, "fields": kw.get("fields", {}),
            "author": {"raw": person, "kind": "person", "person": person, "role": None, "cell": cell, "org": org},
            "recipients": recipients or [], "reply_to": None}


def extract(grid, *events):
    ex = Extractor(grid, "SYN-TEST", "2027-02-11")
    out = []
    for e in events:
        out += ex.extract(e)
    return out


# ---------------------------------------------------------------- parsing
def test_numbers():
    assert parse_number("650,000") == 650000
    assert parse_number("650.000") == 650000
    assert parse_number("1,9") == 1.9
    assert parse_number("120k") == 120000


def test_spoken_numbers_keep_length():
    s = "Offshore loss, eh, correction, it's one point nine gigawatt not two point eight."
    n = normalise_spoken(s)
    import re
    assert len(n) == len(s) and re.search(r"1\.9\s+gigawatt", n) and "2.8" in n
    assert normalise_spoken("two twenty forty-seven tripped").startswith("220.47")


def test_clause_split_keeps_abbreviations():
    t = "Kempen nog ca. 30.000 klanten zonder stroom. E40 brand bijna geblust."
    parts = [t[a:b] for a, b in split_clauses(t)]
    assert parts[0].startswith("Kempen nog ca. 30.000")


# ---------------------------------------------------------------- the four correction fixtures (text level)
def test_s1_offshore_correction(grid):
    cs = extract(grid, ev("!CORRECTION: offshore loss is 1.9 GW, not 2.8 GW. 2.8 GW is installed capacity, not what we lost."))
    loss = [c for c in cs if c.predicate == "offshore_loss" and c.polarity == "affirmed"]
    assert [c.value for c in loss] == ["1900"] and loss[0].is_correction and loss[0].corrects_values == ["2800"]
    assert any(c.predicate == "installed_capacity" and c.value == "2800" for c in cs)


def test_s1_prepared_not_activated(grid):
    cs = extract(grid, ev("Correction: load-shedding tranches 7 and 8 are PREPARED by Elia, NOT activated.",
                          cell="NCCN", org="NCCN"))
    assert [(c.predicate, c.value) for c in cs] == [("load_shedding", "not_activated")]
    assert cs[0].is_correction


def test_s2_one_fire_and_customers(grid):
    cs = extract(grid, ev("Correction: there was ONE fire (Elia substation Pepingen, on the border with "
                          "Sint-Pieters-Leeuw). Customer figure: 525,000 (DSO figures).", cell="NCCN", org="NCCN"))
    assert any(c.predicate == "fire_count" and c.value == "1" for c in cs)
    assert any(c.predicate == "customers_affected" and c.value == "525000" and c.scope == "total" for c in cs)


def test_s3_observed_vs_worst_case_and_attribution(grid):
    cs = extract(grid, ev("The observed PV loss was approx. 1.1 GW. 2.5 GW was a worst-case scenario computed in the "
                          "morning. The qualification \"cyberattack\" is not confirmed by CCB."))
    pv = {(c.value, c.modality) for c in cs if c.predicate == "pv_loss"}
    assert ("1100", "observed") in pv and ("2500", "worst-case") in pv
    cy = [c for c in cs if c.predicate == "cyber_attribution"]
    assert cy and cy[0].value == "unconfirmed" and assertive(cy[0])[0]


# ---------------------------------------------------------------- careful reading
def test_questions_and_reported_speech_are_not_assertions(grid):
    q = extract(grid, ev("Afschakelplan geactiveerd?!!", source="social"))
    assert q and not assertive(q[0])[0]
    r = extract(grid, ev('NCCN sitrep 10:30 lists "two substation fires".'))
    assert r and all(not assertive(c)[0] for c in r)
    h = extract(grid, ev("VRT vraagt wanneer Pepingen terug in dienst is."))
    assert all(not assertive(c)[0] for c in h)


def test_negation_and_conditionals_for_fire(grid):
    cs = extract(grid, ev("Fire TR2 Pepingen 380 kV, fire brigade on site."),
                 ev("OVD: brand onder controle, NIET geblust."), ev("We communiceren zodra de brand geblust is."))
    vals = [c.value for c in cs if c.predicate == "fire_status"]
    assert vals == ["burning", "under_control"]


def test_reference_point_is_not_the_subject(grid):
    cs = extract(grid, ev("380.326 remis sous tension depuis Fleurus, Courcelles 380 sous tension"))
    subjects = {c.subject_label for c in cs if c.predicate == "asset_status"}
    assert not any("Fleurus" == s for s in subjects)
    assert any("Courcelles" in s for s in subjects)


def test_town_name_without_grid_words_is_not_bound(grid):
    cs = extract(grid, ev("tractieposten Halle terug gevoed"))
    assert not [c for c in cs if c.predicate == "asset_status"]


def test_circuit_list_header_applies_to_all(grid):
    cs = extract(grid, ev("System normal. Out of service: 150.87/88 (1 week), 220.47 (tomorrow).", source="eecomm"))
    out = {c.subject for c in cs if c.predicate == "asset_status" and c.value == "out"}
    assert {"circuit:150.87", "circuit:150.88", "circuit:220.47"} <= out


# ---------------------------------------------------------------- relations walk forward only
def _rel(grid, items):
    events = [ev(text, eid=f"e/{i}", at=f"2027-02-11T{t}:00+01:00", cell=cell, org=org, source=src)
              for i, (t, text, cell, org, src) in enumerate(items)]
    claims = extract(grid, *events)
    by_id = {e["id"]: e for e in events}
    return claims, relate(claims, {e["id"]: source_info(e) for e in events}, by_id)


def test_correction_then_outdated_repetition(grid):
    claims, (rels, states) = _rel(grid, [
        ("15:00", "Offshore loss 2.8 GW.", "CCP", "Elia", "teams"),
        ("15:05", "CORRECTION: offshore loss is 1.9 GW, not 2.8 GW.", "CCP", "Elia", "teams"),
        ("18:15", "Door storm Aurel valt ongeveer 2,8 GW windproductie op zee weg.", "FOD Economie", "FOD Economie", "email"),
    ])
    kinds = [(r.type, r.reason) for r in rels]
    assert any(t == "SUPERSEDES" and "correction" in why for t, why in kinds)
    conf = [r for r in rels if r.type == "CONFLICTS_WITH"]
    assert conf and "corrected" in conf[0].reason and conf[0].resolved_t is None
    for r in rels:   # a relation never exists before both its claims
        src = next(c for c in claims if c.id == r.src)
        dst = next(c for c in claims if c.id == r.dst)
        assert r.t >= src.reported_at and r.t >= dst.reported_at


def test_worst_case_reported_as_observed_is_flagged(grid):
    _claims, (rels, _s) = _rel(grid, [
        ("10:30", "Worst case PV: up to 2.5 GW residential PV is on cloud-controlled inverters at noon.", "CCP", "Elia", "teams"),
        ("12:38", "sudden PV loss 1.1 GW, frequency 49.86 Hz", "CCP", "Elia", "logging"),
        ("13:30", "Approx. 2.5 GW of solar production lost due to a cyberattack on a supplier.", "NCCN", "NCCN", "email"),
    ])
    conf = [r for r in rels if r.type == "CONFLICTS_WITH" and "worst-case" in r.reason]
    assert conf


def test_same_party_correction_resolves_conflict(grid):
    _c, (rels, _s) = _rel(grid, [
        ("17:21", "Decision CM/CCP: PREPARE load-shedding tranches 7 and 8 — NOT activated.", "CCP", "Elia", "teams"),
        ("18:05", "Elia has activated load-shedding tranche 7 as a precaution.", "NCCN", "NCCN", "email"),
        ("18:32", "Correction: load-shedding tranches 7 and 8 are PREPARED by Elia, NOT activated.", "NCCN", "NCCN", "email"),
    ])
    conf = [r for r in rels if r.type == "CONFLICTS_WITH"]
    assert conf and conf[0].resolved_t and conf[0].resolved_t.startswith("2027-02-11T18:32")


# ---------------------------------------------------------------- delivery evidence strength
def test_delivery_evidence_strength():
    rec = lambda reach, org="NCCN", cell="NCCN": {"raw": "x", "kind": "person", "person": "x", "cell": cell, "org": org, "reach": reach}
    assert deliveries(ev("x", source="email", recipients=[rec("direct")]))[0]["evidence"] == "addressed"
    assert deliveries(ev("x", source="call", recipients=[rec("direct")]))[0]["evidence"] == "receipt"
    assert deliveries(ev("x", source="sms", recipients=[{"raw": "All", "kind": "group", "reach": "broadcast", "org": "Elia", "cell": "CCC"}]))[0]["evidence"] == "broadcast"


# ---------------------------------------------------------------- misreadings found while preparing the pitch
@pytest.mark.parametrize("text", ["Restoration of Pepingen is expected to take at least 4 hours.",
                                  "Dessel-Zuid: expected recovery time: in service 18:52",
                                  "Restoration Charleroi: ETA 11:00 vs 13:00."])
def test_durations_and_past_times_are_not_an_expected_end_time(grid, text):
    assert not [c for c in extract(grid, ev(text)) if c.predicate == "restoration_eta"]


def test_expected_end_time_still_read(grid):
    c = [c for c in extract(grid, ev("ORES: fin de reprise estimée vers 13h00.")) if c.predicate == "restoration_eta"]
    assert c and c[0].value == "13:00"


def test_import_limits_and_other_numbers_are_not_imports(grid):
    assert not [c for c in extract(grid, ev("N-1 margin limited, max import south 1,100 MW")) if c.predicate == "imports"]
    got = [c.value for c in extract(grid, ev("Situation at start: load 12.1 GW, offshore 2.3 GW, imports 1.2 GW."))
           if c.predicate == "imports"]
    assert got == ["1200"]


@pytest.mark.parametrize("q,lang", [("How many customers are affected?", "en"), ("Is load shedding activated?", "en"),
                                    ("Is de afschakeling actief?", "nl"), ("Hoeveel branden zijn er?", "nl"),
                                    ("Welke teams hebben oude informatie?", "nl"), ("Combien de clients sont touchés ?", "fr"),
                                    ("Est-ce que le délestage est activé ?", "fr"), ("Courcelles?", "en"),
                                    ("Is Courcelles 380 kV back in service?", "en"), ("NCCN de 650.000", "en")])
def test_answer_language_follows_the_question(q, lang):
    from crisisgraph.names import question_lang
    assert question_lang(q) == lang


@pytest.mark.parametrize("text,scopes", [("Sibelga: alle klanten terug sinds 09u55.", ["Sibelga"]),
                                         ("ORES: tous les clients réalimentés.", ["ORES"]),
                                         ("All Fluvius + Sibelga customers back.", ["Fluvius", "Sibelga"]),
                                         ("All customers in Brussels and in the Halle region have power again.", ["Sibelga", "Fluvius"]),
                                         ("Brussel volledig terug.", ["Sibelga"]),
                                         ("Alle klanten opnieuw gevoed na stroomonderbreking", ["total"]),
                                         ("All customers re-supplied 12:40.", ["total"]),
                                         ("Kempen almost all back, peak under control.", []),
                                         ("We verwachten alle klanten binnen het uur terug.", []),
                                         ("When will all customers be back?", [])])
def test_everybody_back_is_read_from_words(grid, text, scopes):
    got = [c.scope for c in extract(grid, ev(text)) if c.predicate == "customers_without_power" and assertive(c)[0]]
    assert got == scopes


def test_dso_resupplied_number_without_the_word_customers(grid):
    c = [c for c in extract(grid, ev("ORES: 230.000 réalimentés. Fin estimée 13h.")) if c.predicate == "customers_restored"]
    assert c and c[0].value == "230000" and c[0].scope == "ORES"
