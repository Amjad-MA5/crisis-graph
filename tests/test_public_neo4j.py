"""Grid & market context on a DISPOSABLE Neo4j database (created for this module, dropped after).

Covers idempotent and concurrent refreshes, revision history, FR/NL/DE/LU/GB coverage, sign reversal,
zero vs null, a failing refresh, stale labels, no public-to-exercise leakage and zero external requests
in offline (fixture) mode. Skipped if the Neo4j edition cannot create databases.
"""
import dataclasses
import socket
import threading
from datetime import datetime, timedelta, timezone

import pytest
from neo4j import GraphDatabase

from crisisgraph.config import settings
from crisisgraph.public.context import PublicContext
from crisisgraph.public.fixtures import FixtureTransport
from crisisgraph.public.pstore import PublicStore
from crisisgraph.store import Store

DB = "cgtestpublic"
NOW = datetime(2026, 12, 10, 12, 7, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def env():
    cfg = settings()
    try:
        admin = GraphDatabase.driver(cfg.neo4j_uri, auth=(cfg.neo4j_user, cfg.neo4j_password),
                                     notifications_min_severity="OFF")
        admin.execute_query(f"CREATE DATABASE {DB} IF NOT EXISTS WAIT", database_="system")
    except Exception as exc:
        pytest.skip(f"disposable Neo4j database not available: {exc}")
    tcfg = dataclasses.replace(cfg, neo4j_database=DB, public_mode="fixture", news_feeds=[])
    st = Store(tcfg)
    PublicStore(st).ensure_schema()
    yield tcfg, st
    st.close()
    admin.execute_query(f"DROP DATABASE {DB} IF EXISTS WAIT", database_="system")
    admin.close()


def fixture_ctx(tcfg, st, **kw):
    return PublicContext(tcfg, st, transport=FixtureTransport(now=NOW, **kw), now_fn=lambda: NOW)


def bids_rows(start):
    t = FixtureTransport(now=NOW)
    return [r for r in t._rows("ods164") if r["datetime"] == start]


def test_bid_snapshot_idempotent_and_concurrent(env):
    _cfg, st = env
    ps = PublicStore(st)
    start = "2026-12-10T12:00:00Z"
    rows = bids_rows("2026-12-10T12:00:00Z")
    assert rows
    ps.write_bid_snapshot(start, rows, True, "2026-12-10T12:01:00Z", "fixture", "u")
    ps.write_bid_snapshot(start, rows, True, "2026-12-10T12:02:00Z", "fixture", "u")
    ts = [threading.Thread(target=ps.write_bid_snapshot, args=(start, rows, True, f"2026-12-10T12:0{3 + i}:00Z", "fixture", "u"))
          for i in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    n_snap = st.run("MATCH (s:PubBidSnapshot {start:$s}) RETURN count(s) AS n", s=start)[0]["n"]
    n_bids = st.run("MATCH (:PubInterval {uid:$i})-[:CURRENT]->(s)<-[:IN_SNAPSHOT]-(b) RETURN count(b) AS n",
                    i=f"ods164|{start}")[0]["n"]
    assert n_snap == 1 and n_bids == len(rows)          # distinct bids kept, never double-counted


def test_older_retrieval_never_overwrites_newer(env):
    _cfg, st = env
    ps = PublicStore(st)
    start = "2026-12-10T09:00:00Z"
    x = [{"datetime": start, "balancingproduct": "aFRR", "energybidvolume": 10.0, "energybidmarginalprice": 1.0,
          "availability": "Available", "rank": 1}]
    y = [dict(x[0], energybidvolume=20.0)]
    ps.write_bid_snapshot(start, x, True, "2026-12-10T10:00:00Z", "fixture", "u")
    ps.write_bid_snapshot(start, y, True, "2026-12-10T09:59:00Z", "fixture", "u")       # older retrieval
    assert ps.bid_snapshot(start)["bids"][0]["energybidvolume"] == 10.0
    ps.write_bid_snapshot(start, y, True, "2026-12-10T10:05:00Z", "fixture", "u")       # newer retrieval of y
    assert ps.bid_snapshot(start)["bids"][0]["energybidvolume"] == 20.0
    assert len(ps.snapshot_history(start)) == 2                                         # revision history kept


def test_observation_revisions(env):
    _cfg, st = env
    ps = PublicStore(st)
    row = lambda v: [{"key": "BE-FR|2026-12-10T08:00:00Z", "start": "2026-12-10T08:00:00Z", "metric": "physical_flow",
                      "unit": "MW", "value": v, "quality": "PT15M", "border": "BE-FR", "publisher_label": "France"}]
    ps.write_observations("ods160", row(100.0), "2026-12-10T08:20:00Z", "fixture", "u1")
    ps.write_observations("ods160", row(120.0), "2026-12-10T08:40:00Z", "fixture", "u2")   # revised later
    ps.write_observations("ods160", row(90.0), "2026-12-10T08:10:00Z", "fixture", "u0")    # stale retrieval
    o = st.run("MATCH (o:PubObservation {uid:'ods160|BE-FR|2026-12-10T08:00:00Z'}) RETURN o {.*} AS o")[0]["o"]
    assert o["value"] == 120.0 and o["source_url"] == "u2"
    revs = ps.revisions(o["uid"])
    assert [r["value"] for r in revs] == [100.0] and revs[0]["source_url"] == "u1"


def test_fixture_end_to_end_read(env):
    tcfg, st = env
    pc = fixture_ctx(tcfg, st)
    assert all(v == "ok" for v in pc.refresh(force=True).values())
    r = pc.read()
    assert r["synthetic"] and r["label"] == "Synthetic example"
    assert {s["state"] for s in r["sources"].values()} == {"Fresh"}
    assert r["bids"]["coverage"] == "Complete" and {g["product"] for g in r["bids"]["groups"]} == {"aFRR", "mFRR"}
    codes = {x["code"]: x for x in r["flows"]["rows"]}
    assert set(codes) == {"FR", "NL", "DE", "LU", "GB"}
    assert codes["GB"]["status"] == "No observation for this interval" and codes["GB"]["last_known"]
    assert codes["NL"]["reversed"] and any(w["kind"] == "flow_reversal" for w in r["watch"])
    assert codes["LU"]["previous_mw"] == 0.0 and codes["LU"]["change_mw"] is not None   # zero is a value
    assert r["frequency"]["value_hz"] and "days" not in r["frequency"]["age"] and r["frequency"]["nominal_hz"] == 50.0
    assert r["imbalance_price"]["note"].startswith("Indicative")
    assert all(v.startswith("Unknown") for v in r["neighbour_prices"].values())       # Belgian data yes, abroad unknown
    verdicts = {n["title"][:22]: n["status"] for n in r["news"]["items"]}
    assert verdicts["Belgium imports electr"] == "Corroborated"
    assert next(n for n in r["news"]["items"] if n["title"].startswith("Belgium imports"))["sources"] == 2


def test_failed_refresh_is_unavailable_not_zero_and_exercise_still_works(env, monkeypatch):
    tcfg, st = env
    PublicStore(st).purge()
    PublicStore(st).ensure_schema()
    pc = fixture_ctx(tcfg, st, fail={"ods160"})
    res = pc.refresh(force=True)
    assert res["ods160"].startswith("error") and res["ods164"] == "ok"
    r = pc.read()
    assert r["sources"]["ods160"]["state"] == "Unavailable" and "flows" not in r
    from fastapi.testclient import TestClient

    import crisisgraph.api as api
    monkeypatch.setattr(api, "_public", pc)
    c = TestClient(api.app)
    pub = c.get("/api/public/context").json()
    assert pub["sources"]["ods160"]["state"] == "Unavailable"
    assert c.get("/api/scenarios/SYN-2027-S2/situation", params={"as_of": "2027-02-11T10:31"}).status_code == 200


def test_stale_and_cached_labels(env):
    tcfg, st = env
    pc = fixture_ctx(tcfg, st)
    old = (NOW - timedelta(hours=4)).isoformat()
    assert pc.state("ods164", {"last_success": old}, NOW)["state"] == "Stale"
    recent = (NOW - timedelta(minutes=30)).isoformat()
    assert pc.state("ods164", {"last_success": recent}, NOW)["state"] == "Cached"
    assert pc.state("ods164", {}, NOW)["state"] == "Unavailable"


def test_no_public_to_exercise_leakage(env):
    _cfg, st = env
    assert st.run("MATCH (n:CG) RETURN count(n) AS n")[0]["n"] == 0          # public never writes exercise nodes
    main = Store(settings())
    try:
        assert main.run("MATCH (n:CG:CGPublic) RETURN count(n) AS n")[0]["n"] == 0
        assert main.run("MATCH (n:CGPublic) WHERE n.scenario IS NOT NULL RETURN count(n) AS n")[0]["n"] == 0
    finally:
        main.close()


def test_offline_mode_makes_zero_external_requests(env):
    tcfg, st = env
    attempts = []
    real = socket.socket.connect

    def guard(self, addr):
        host = addr[0] if isinstance(addr, tuple) else str(addr)
        if host not in ("127.0.0.1", "localhost", "::1"):
            attempts.append(host)
            raise OSError("blocked")
        return real(self, addr)
    socket.socket.connect = guard
    try:
        pc = fixture_ctx(tcfg, st)
        pc.refresh(force=True)
        pc.read()
        from crisisgraph.exercise_context import exercise_context
        from crisisgraph.service import Service
        svc = Service()
        exercise_context(svc, "SYN-2027-S3", svc.scenario("SYN-2027-S3")["end_t"])
        svc.store.close()
    finally:
        socket.socket.connect = real
    assert attempts == []


def test_reports_exclude_public_unless_selected(env, monkeypatch):
    tcfg, st = env
    pc = fixture_ctx(tcfg, st)
    pc.refresh(force=True)
    from fastapi.testclient import TestClient

    import crisisgraph.api as api
    monkeypatch.setattr(api, "_public", pc)
    c = TestClient(api.app)
    for page in ("handover", "report"):
        plain = c.get(f"/api/scenarios/SYN-2027-S2/{page}", params={"as_of": "2027-02-11T10:53"}).json()["markdown"]
        assert "Grid and market context" in plain and "Appendix — public market context" not in plain
        assert "ODS16" not in plain and "€/MWh" not in plain
        withpub = c.get(f"/api/scenarios/SYN-2027-S2/{page}", params={"as_of": "2027-02-11T10:53",
                                                                       "public": "true"}).json()["markdown"]
        assert "Appendix — public market context (Synthetic example)" in withpub and "Public clock" in withpub


def test_exercise_context_rewind_restores_earlier_state():
    from crisisgraph.analysis import t_ms
    from crisisgraph.exercise_context import exercise_context
    from crisisgraph.service import Service
    svc = Service()
    try:
        early = exercise_context(svc, "SYN-2027-S3", t_ms("2027-02-25T12:37:00+01:00"))
        late = exercise_context(svc, "SYN-2027-S3", t_ms("2027-02-25T12:41:00+01:00"))
        again = exercise_context(svc, "SYN-2027-S3", t_ms("2027-02-25T12:37:00+01:00"))
        hz = lambda c: [i for i in c["items"] if i["kind"] == "frequency" and "49.86" in i["value"]]
        assert not hz(early) and hz(late) and again == early
        assert all(i["t"] <= t_ms("2027-02-25T12:37:00+01:00") for i in early["items"])
        assert not any(p["party"].startswith("TenneT") for p in early["partners"])     # TenneT only appears at 12:40
        assert any(p["party"].startswith("TenneT") for p in late["partners"])
    finally:
        svc.store.close()
