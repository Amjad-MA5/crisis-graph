"""Integration tests on the Neo4j graph and the HTTP API. Skipped when the local Neo4j is not reachable
or the import has not been run (python -m crisisgraph.build)."""
import pytest

from crisisgraph.analysis import t_ms
from crisisgraph.config import settings

cfg = settings()


def _store_ok():
    try:
        from crisisgraph.store import Store
        s = Store(cfg)
        s.ping()
        n = s.run("MATCH (n:Scenario) RETURN count(n) AS n")[0]["n"]
        s.close()
        return n >= 3
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _store_ok(), reason="local Neo4j not reachable or import not run")


@pytest.fixture(scope="module")
def svc():
    from crisisgraph.service import Service
    s = Service()
    yield s
    s.store.close()


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from crisisgraph.api import app
    return TestClient(app)


def at(day, hm):
    return t_ms(f"{day}T{hm}:00+01:00")


def fact(svc, sid, asof, pred, scope=None):
    return next(f for f in svc.facts(sid, asof) if f["predicate"] == pred and (scope is None or f["scope"] == scope))


def test_fixture_s1_prepared_vs_activated(svc):
    b = fact(svc, "SYN-2027-S1", at("2027-01-19", "18:31"), "load_shedding")
    a = fact(svc, "SYN-2027-S1", at("2027-01-19", "18:33"), "load_shedding")
    assert b["current"]["raw"] == a["current"]["raw"] == "not_activated"
    assert any(c["status"] == "open" and c["claim"]["party"] == "NCCN" for c in b["conflicts"])
    assert all(c["status"] == "resolved" for c in a["conflicts"] if c["claim"]["party"] == "NCCN")


def test_fixture_s1_offshore(svc):
    assert fact(svc, "SYN-2027-S1", at("2027-01-19", "15:04"), "offshore_loss")["current"]["raw"] == "2800"
    f = fact(svc, "SYN-2027-S1", at("2027-01-19", "20:15"), "offshore_loss")
    assert f["current"]["raw"] == "1900" and any(v["value"] == "2.8 GW" for v in f["versions"])


def test_fixture_s2_customers_and_fires(svc):
    assert fact(svc, "SYN-2027-S2", at("2027-02-11", "09:30"), "customers_affected", "total")["current"]["raw"] == "650000"
    f = fact(svc, "SYN-2027-S2", at("2027-02-11", "10:53"), "customers_affected", "total")
    assert f["current"]["raw"] == "525000"
    assert fact(svc, "SYN-2027-S2", at("2027-02-11", "10:53"), "fire_count")["current"]["raw"] == "1"


def test_fixture_s3_pv_and_cyber(svc):
    pv = fact(svc, "SYN-2027-S3", at("2027-02-25", "13:59"), "pv_loss")
    assert pv["current"]["raw"] == "1100" and any(s["modality"] == "worst-case" for s in pv["special"])
    assert fact(svc, "SYN-2027-S3", at("2027-02-25", "13:59"), "cyber_attribution")["current"]["raw"] == "unconfirmed"


def test_no_future_in_snapshot(svc):
    for s in svc.scenarios():
        mid = (s["start_t"] + s["end_t"]) // 2
        snap = svc.snapshot(s["id"], mid)
        assert all(c["t"] <= mid for c in snap["claims"].values())
        assert all(r["t"] <= mid for r in snap["relations"])


def test_api_endpoints(client):
    assert client.get("/api/health").json()["ok"]
    for page in ("overview", "incidents", "facts", "conflicts", "teams", "actions", "reporting", "map", "quality",
                 "handover", "replay"):
        r = client.get(f"/api/scenarios/SYN-2027-S2/{page}", params={"as_of": "2027-02-11T10:40"})
        assert r.status_code == 200, page
    a = client.post("/api/scenarios/SYN-2027-S2/ask", json={"question": "Hoeveel branden zijn er?", "as_of": "2027-02-11T10:53"}).json()
    assert a["lang"] == "nl" and a["citations"] and "Aantal branden" in a["answer"]
    for q, lang in (("How many customers are affected?", "en"), ("Is load shedding activated?", "en"), ("Who has old information?", "en"),
                    ("Combien de clients sont touchés ?", "fr"), ("Hoeveel klanten zijn getroffen?", "nl")):
        r = client.post("/api/scenarios/SYN-2027-S2/ask", json={"question": q, "as_of": "2027-02-11T10:31"}).json()
        assert r["lang"] == lang, q
    none = client.post("/api/scenarios/SYN-2027-S2/ask", json={"question": "What is the price of bread?"}).json()
    assert none["answer"].startswith("Insufficient evidence")


def test_evidence_not_before_its_time(client):
    r = client.get("/api/scenarios/SYN-2027-S2/evidence/email/1052-exercise-correction-nccn-sitrep-10-30",
                   params={"as_of": "2027-02-11T10:00"})
    assert r.status_code == 404
    r = client.get("/api/scenarios/SYN-2027-S2/evidence/email/1052-exercise-correction-nccn-sitrep-10-30",
                   params={"as_of": "2027-02-11T11:00"})
    assert r.status_code == 200 and "ONE fire" in r.json()["message"]["text"]


def test_no_send_or_control_api(client):
    """Writes are limited to questions, expert notes (own store) and the token-protected live inbox."""
    from crisisgraph.api import app
    posts = sorted(r.path for r in app.routes if "POST" in (getattr(r, "methods", None) or []))
    assert posts == ["/api/live", "/api/live/{iid}/messages", "/api/scenarios/{sid}/annotations",
                     "/api/scenarios/{sid}/ask"]
    assert client.post("/api/live/X/messages", json={"text": "x", "sent_at": "2027-01-01T00:00:00+01:00"}).status_code in (403, 503)


def test_expert_input_roundtrip(client, svc):
    k = "topic:customers|customers_affected|total"
    r = client.post("/api/scenarios/SYN-2027-S2/annotations", json={"key": k, "kind": "verify", "author": "pytest",
                                                                     "as_of": "2027-02-11T10:40"}).json()
    try:
        s = client.get("/api/scenarios/SYN-2027-S2/situation", params={"as_of": "2027-02-11T10:41"}).json()
        tile = next(t for t in s["tiles"] if t["key"] == k)
        assert tile["status"] == "verified" and "pytest" in tile["status_text"]
        before = client.get("/api/scenarios/SYN-2027-S2/situation", params={"as_of": "2027-02-11T10:39"}).json()
        assert next(t for t in before["tiles"] if t["key"] == k)["status"] != "verified"     # not before it was given
        client.post("/api/scenarios/SYN-2027-S2/annotations", json={"key": k, "kind": "withdraw", "target": r["id"],
                                                                    "author": "pytest", "as_of": "2027-02-11T10:42"})
        s = client.get("/api/scenarios/SYN-2027-S2/situation", params={"as_of": "2027-02-11T10:43"}).json()
        assert next(t for t in s["tiles"] if t["key"] == k)["status"] != "verified"
    finally:
        svc.store.run("MATCH (a:Annotation) WHERE a.author = 'pytest' DELETE a")


def test_management_report(client):
    r = client.get("/api/scenarios/SYN-2027-S2/report", params={"as_of": "2027-02-11T10:31", "lang": "fr"}).json()
    assert r["markdown"].startswith("# Rapport de direction") and r["citations"]
    assert "NCCN" in r["markdown"]


def test_simple_situation_and_why(client):
    s = client.get("/api/scenarios/SYN-2027-S2/situation", params={"as_of": "2027-02-11T10:31"}).json()
    assert 3 <= len(s["tiles"]) <= 4
    top = s["attention"][0]
    assert top["title"] == "National Crisis Centre is using an old number"
    assert top["urgency"] == "high" and "525,000" in top["next"] and top["meaning"]
    assert "525,000 customers" in s["bottom_line"]["text"] and s["bottom_line"]["level"] == "act"
    assert len(s["attention"]) <= 3
    # the gap is visible before the crisis centre publishes the old number at 10:30
    for hhmm in ("09:46", "10:20"):
        early = client.get("/api/scenarios/SYN-2027-S2/situation", params={"as_of": f"2027-02-11T{hhmm}"}).json()
        assert any(a["title"].startswith("National Crisis Centre") and "525,000" in a["next"] for a in early["attention"])
    fire = client.get("/api/scenarios/SYN-2027-S2/situation", params={"as_of": "2027-02-11T08:40"}).json()["attention"][0]
    assert fire["title"] == "The fire brigade may not have been told" and fire["urgency"] == "high" and fire["cite"]["event"]
    ans = client.post("/api/scenarios/SYN-2027-S2/ask", json={"question": "Does the fire brigade know?", "as_of": "2027-02-11T08:50"}).json()
    assert "may not have been told" in ans["answer"] and ans["citations"]
    after = client.get("/api/scenarios/SYN-2027-S2/situation", params={"as_of": "2027-02-11T10:53"}).json()
    assert not any("National Crisis Centre" in a["title"] for a in after["attention"])
    w = client.get("/api/scenarios/SYN-2027-S2/why", params={"as_of": "2027-02-11T10:31",
                                                             "key": "topic:customers|customers_affected|total"}).json()
    assert w["value"] == "525,000 customers" and [h["value"] for h in w["history"]][-2:] == ["650,000 customers", "525,000 customers"]
    assert any(o.startswith("National Crisis Centre") for o in w["outdated"])


def test_power_coming_back_is_shown_and_answered(client):
    """Nobody should see '525,000 affected' long after everyone has power again, and no answer may use a corrected figure."""
    sit = lambda t: client.get("/api/scenarios/SYN-2027-S2/situation", params={"as_of": f"2027-02-11T{t}"}).json()
    assert sit("10:31")["tiles"][0]["sub"] == "80,000 still without power"
    end = sit("13:00")
    assert end["tiles"][0]["sub"] == "All have power again" and end["bottom_line"]["level"] == "ok"
    assert "power again" in end["bottom_line"]["text"]
    assert sit("08:18")["bottom_line"]["level"] == "info"          # never 'all fine' while it burns
    ask = lambda q, t: client.post("/api/scenarios/SYN-2027-S2/ask", json={"question": q, "as_of": f"2027-02-11T{t}"}).json()
    a = ask("How many people have no power right now?", "10:31")
    assert "80,000" in a["answer"] and "650,000" not in a["answer"] and a["citations"]
    assert "power again" in ask("Is everything restored?", "13:00")["answer"]
    assert "8 out of service" in ask("Which substations are out?", "13:00")["answer"]
    assert "cannot tell you whether" in ask("Is it safe to go to Pepingen?", "10:31")["answer"]


def test_answers_never_repeat_a_corrected_number(client):
    from crisisgraph.api import svc
    from crisisgraph.analysis import t_ms
    from crisisgraph.brief import _outdated_numbers
    snap = svc().snapshot("SYN-2027-S2", t_ms("2027-02-11T10:31:00+01:00"))
    assert _outdated_numbers(snap, "About 650,000 customers were affected.")
    assert not _outdated_numbers(snap, "525,000 customers, not 650,000.")
    assert not _outdated_numbers(snap, "The fire is under control.")
