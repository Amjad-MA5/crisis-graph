"""Grid & market context — pure logic (no database, no network)."""
from datetime import datetime, timedelta, timezone

import pytest

from crisisgraph.public import news
from crisisgraph.public.elia import EliaClient, SourceError, bids_summary, flows_snapshot, latest_minute
from crisisgraph.public.fixtures import FixtureTransport
from crisisgraph.public.qh import BRU, interval_label, quarter_hour


def u(s):
    return datetime.fromisoformat(s).astimezone(timezone.utc)


# ---------------------------------------------------------------- quarter-hours, incl. daylight saving
def test_quarter_hour_contains_now_inclusive_exclusive():
    s, e = quarter_hour(u("2026-12-10T10:07:00+01:00"))
    assert s == u("2026-12-10T10:00:00+01:00") and e == u("2026-12-10T10:15:00+01:00")
    s, _ = quarter_hour(u("2026-12-10T10:15:00+01:00"))
    assert s == u("2026-12-10T10:15:00+01:00")              # the end is exclusive


def test_dst_spring_forward():
    # 28 Mar 2027: 02:00 CET jumps to 03:00 CEST
    s, e = quarter_hour(u("2027-03-28T03:07:00+02:00"))
    assert s.astimezone(BRU).strftime("%H:%M %z") == "03:00 +0200" and (e - s) == timedelta(minutes=15)
    s2, _ = quarter_hour(u("2027-03-28T01:59:00+01:00"))
    assert s2.astimezone(BRU).strftime("%H:%M %z") == "01:45 +0100"


def test_dst_fall_back_repeated_hour_is_distinguishable():
    # 25 Oct 2026: 02:00-03:00 happens twice (CEST, then CET)
    a, _ = quarter_hour(u("2026-10-25T02:07:00+02:00"))
    b, _ = quarter_hour(u("2026-10-25T02:07:00+01:00"))
    assert a != b and (b - a) == timedelta(hours=1)
    assert interval_label(a) != interval_label(b) and "UTC+02:00" in interval_label(a) and "UTC+01:00" in interval_label(b)


# ---------------------------------------------------------------- bids
def bid(t, prod="aFRR", vol=10.0, cum=10.0, price=50.0, avail="Available", rank=1):
    return {"datetime": t, "resolutioncode": "PT15M", "rank": rank, "energybidactivationorder": 1,
            "balancingproduct": prod, "energybidvolume": vol, "cumulativevolume": cum,
            "energybidmarginalprice": price, "availability": avail}


def test_bids_day_ahead_excluded_cumulative_not_summed_duplicates_kept():
    start = u("2026-12-10T10:00:00+00:00")
    rows = [bid("2026-12-10T10:00:00+00:00", vol=10, cum=10, price=80),
            bid("2026-12-10T10:00:00+00:00", vol=5, cum=15, price=60, rank=2),
            bid("2026-12-10T10:00:00+00:00", vol=5, cum=15, price=60, rank=2),        # identical-looking, distinct bid
            bid("2026-12-11T10:00:00+00:00", vol=999, cum=999),                        # tomorrow (day-ahead)
            bid("2026-12-10T10:00:00+00:00", prod="mFRR", vol=25, cum=None, price=-200, avail="Unavailable")]
    s = bids_summary(rows, start, complete=True)
    a = next(g for g in s["groups"] if g["product"] == "aFRR")
    assert a["bids"] == 3 and a["offered_mw"] == 20.0                 # 10 + 5 + 5, not cumulative 10+15+15
    assert (a["price_min"], a["price_max"]) == (60, 80)
    assert s["outside_interval"] == 1
    assert any(g["availability"] == "Unavailable" for g in s["groups"])


def test_partial_coverage_withholds_totals():
    start = u("2026-12-10T10:00:00+00:00")
    s = bids_summary([bid("2026-12-10T10:00:00+00:00")], start, complete=False)
    assert s["coverage"] == "Partial coverage" and s["groups"][0]["offered_mw"] is None


def test_missing_field_is_an_error_not_a_zero():
    with pytest.raises(SourceError):
        bids_summary([{"datetime": "2026-12-10T10:00:00+00:00", "balancingproduct": "aFRR"}],
                     u("2026-12-10T10:00:00+00:00"), True)


def test_pagination_complete_and_incomplete():
    pages = {0: 100, 100: 100, 200: 50}

    def full(url):
        off = int(url.split("offset=")[1].split("&")[0]) if "offset=" in url else 0
        return {"total_count": 250, "results": [bid("2026-12-10T10:00:00+00:00")] * pages.get(off, 0)}
    p = EliaClient(transport=full).page_all("ods164", "x")
    assert p.complete and len(p.rows) == 250 and len(EliaClient(transport=full).calls) == 0

    def short(url):
        off = int(url.split("offset=")[1].split("&")[0]) if "offset=" in url else 0
        return {"total_count": 250, "results": [bid("2026-12-10T10:00:00+00:00")] * (100 if off == 0 else 0)}
    p = EliaClient(transport=short).page_all("ods164", "x")
    assert not p.complete and len(p.rows) == 100


def test_schema_change_is_detected():
    c = EliaClient(transport=FixtureTransport(drop_field={"ods160": "physicalflowatborder"}))
    assert any("physicalflowatborder" in e for e in c.validate("ods160"))
    assert EliaClient(transport=FixtureTransport()).validate("ods160") == []


def test_api_failure_raises():
    c = EliaClient(transport=FixtureTransport(fail={"ods164"}), retries=0)
    with pytest.raises(SourceError):
        c.page_all("ods164", "datetime >= date'2026-12-10T10:00:00Z'")


# ---------------------------------------------------------------- border flows
def flow(t, area, v):
    return {"datetime": t, "resolutioncode": "PT15M", "controlarea": area, "physicalflowatborder": v}


NOW = u("2026-12-10T12:00:00+00:00")


def test_flow_sign_convention_zero_null_and_missing():
    t = "2026-12-10T11:30:00+00:00"
    rows = [flow(t, "France", 120.0), flow(t, "Germany", -80.0), flow(t, "Luxembourg", 0.0),
            flow(t, "Netherlands", None), flow("2026-12-10T11:15:00+00:00", "United Kingdom", 70.0)]
    f = flows_snapshot(rows, NOW)
    by = {r["code"]: r for r in f["rows"]}
    assert by["FR"]["direction"] == "export" and by["FR"]["mw_abs"] == 120           # +120: Belgium exports
    assert by["DE"]["direction"] == "import" and by["DE"]["mw_abs"] == 80            # -80: Belgium imports
    assert by["LU"]["direction"] == "zero"                                           # a reported zero
    assert by["NL"]["direction"] == "unknown"                                        # null is unknown, not zero
    assert by["GB"]["status"] == "No observation for this interval"
    assert by["GB"]["last_known"]["value"] == 70.0 and by["GB"]["publisher_label"] == "United Kingdom"
    assert f["net_export_mw"] is None                                                # no total without full coverage
    assert {r["code"] for r in f["rows"]} == {"FR", "NL", "DE", "LU", "GB"}


def test_flow_reversal_and_aligned_total():
    a, b = "2026-12-10T11:15:00+00:00", "2026-12-10T11:30:00+00:00"
    areas = ["France", "Netherlands", "Germany", "Luxembourg", "United Kingdom"]
    rows = [flow(a, x, -100.0) for x in areas] + [flow(b, x, -100.0) for x in areas]
    rows[5 + 1] = flow(b, "Netherlands", 50.0)                                       # NL turns to export
    f = flows_snapshot(rows, NOW)
    nl = next(r for r in f["rows"] if r["code"] == "NL")
    assert nl["reversed"] and nl["change_mw"] == 150.0
    assert f["complete"] and f["net_export_mw"] == -350.0 and f["net_change_mw"] == 150.0


def test_future_rows_never_selected():
    rows = [flow("2026-12-10T12:30:00+00:00", "France", 999.0), flow("2026-12-10T11:30:00+00:00", "France", 1.0)]
    assert flows_snapshot(rows, NOW)["interval_start"] == "2026-12-10T11:30:00Z"
    m = latest_minute([{"datetime": "2026-12-10T12:05:00+00:00", "x": 1}, {"datetime": "2026-12-10T11:59:00+00:00", "x": 2}],
                      ["x"], NOW)
    assert m["x"] == 2


# ---------------------------------------------------------------- news
def test_news_duplicates_and_verdicts():
    now = NOW
    items = news.synthetic_items(now)
    assert len({i["uid"] for i in items}) == 3                       # the republished copy shares an id
    flows = [{"border": "BE-FR", "start": "2026-12-10T11:15:00Z", "value": -1300.0},
             {"border": "BE-GB", "start": "2026-12-10T11:15:00Z", "value": -60.0}]
    for i in items:
        i["claim"] = news.claim_of(i["title"])
    verdict = {i["title"][:22]: news.check(i, flows)[0] for i in items}
    assert verdict["Belgium imports electr"] == "Corroborated"
    assert verdict["België exporteert stro"] == "Conflicting"
    assert verdict["Prijzen in Frankrijk s"] == "Reported"          # a price claim abroad cannot be checked here
    late = dict(items[0], published="2026-12-10T20:00:00Z")
    assert news.check(late, flows)[0] == "Insufficient evidence"
