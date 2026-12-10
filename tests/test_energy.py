"""Energy outlook: the "what if" model, weather reading, neighbours, and the wall between public data and the exercise."""
import json
import urllib.parse
from datetime import datetime, timedelta, timezone

import pytest

from crisisgraph.public import energy
from crisisgraph.public.energy import PRESETS, SOURCES, EnergyOutlook, day_risks, neighbour_risk, reference, stress, weather_days, weather_url
from crisisgraph.public.elia import EliaClient

REF = reference()
ALL = {k for k, _ in SOURCES}
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------- what if
def test_each_loss_makes_it_worse_and_the_numbers_add_up():
    missing = []
    for p in PRESETS:
        s = stress(REF, set(p["off"]), set(p["without"]))
        assert s["imported"] + s["missing"] == s["gap"] == max(0, s["need"] - s["own"])
        assert s["imported"] <= s["can_import"] <= REF["imports"]["record"]          # never more than the borders really carried
        missing.append(s["gap"])
    assert missing == sorted(missing)


def test_everything_runs_out():
    s = stress(REF, ALL)
    assert s["own"] == 0 and s["level"] == "collapse" and s["missing"] == s["need"] - REF["imports"]["record"]
    assert "Not enough power" in s["headline"] and any("power cuts" in x["title"] for x in s["steps"])
    alone = stress(REF, ALL, {"FR", "NL", "DE", "GB", "LU"})
    assert alone["missing"] == alone["need"] and alone["imported"] == 0
    assert not any("neighbours early" in x["title"] for x in alone["steps"])


def test_losing_neighbours_lowers_what_can_be_imported():
    assert stress(REF, ALL, {"FR", "NL"})["can_import"] < stress(REF, ALL)["can_import"]
    assert {n["code"]: n["on"] for n in stress(REF, set(), {"FR"})["neighbours"]}["FR"] is False


def test_it_never_gives_orders_or_claims_certainty():
    text = json.dumps([stress(REF, set(p["off"]), set(p["without"])) for p in PRESETS]).lower()
    for word in ("must cut", "activate now", "switch off the", "guaranteed"):
        assert word not in text


# ---------------------------------------------------------------- weather
def raw_weather(temp=8.0, wind=40.0, gust=50.0, code=3):
    t0 = datetime(2026, 12, 10, tzinfo=timezone.utc)
    times = [(t0 + timedelta(hours=i)).strftime("%Y-%m-%dT%H:00") for i in range(72)]
    one = {"hourly": {"time": times, "temperature_2m": [temp] * 72, "wind_speed_100m": [wind] * 72, "wind_gusts_10m": [gust] * 72, "weather_code": [code] * 72}}
    return [one for _ in energy.PLACES]


def test_weather_becomes_grid_risks_in_plain_words():
    calm_day = weather_days(raw_weather())["BE"][1]
    assert day_risks(calm_day, 4000) == []                                           # quiet when nothing matters
    storm = weather_days(raw_weather(gust=110, code=66))["BE"][1]
    kinds = {r["kind"]: r["level"] for r in day_risks(storm, 4000)}
    assert kinds["storm"] == "high" and kinds["ice"] == "high"
    assert [r["kind"] for r in day_risks(calm_day, 300)] == ["calm"]


@pytest.mark.parametrize("wind,temp,risk", [(40, 8, "ok"), (10, 8, "watch"), (40, -6, "watch"), (10, -6, "high")])
def test_neighbours_share_the_weather(wind, temp, risk):
    assert neighbour_risk({"wind": wind, "min": temp, "max": temp + 5, "gust": 20})[0] == risk


def test_requests_carry_nothing_from_the_exercise():
    u = urllib.parse.urlparse(weather_url())
    assert u.hostname == "api.open-meteo.com" and set(urllib.parse.parse_qs(u.query)) == {"latitude", "longitude", "hourly", "forecast_days", "timezone"}
    assert not any(w in weather_url().lower() for w in ("pepingen", "syn-", "nccn"))


# ---------------------------------------------------------------- outlook
def fake_elia(url):
    def rows(make):
        return [dict(make, datetime=(NOW + timedelta(minutes=15 * i)).isoformat()) for i in range(200)]
    if "/ods002/" in url:
        return rows({"mostrecentforecast": 12000.0})
    if "/ods086/" in url:
        return rows({"fc": 500.0})
    if "/ods210/" in url:
        return rows({"mostrecentforecast": 0.0})
    if "/ods202/" in url:
        return [{"productionunitname": "Plant A", "technicalpmax": 900, "availablepowerduringoutage": 0, "enddatetime": "2026-12-24T00:00:00+00:00", "lastupdated": "b"},
                {"productionunitname": "Plant A", "technicalpmax": 900, "availablepowerduringoutage": 400, "enddatetime": "2026-12-20T00:00:00+00:00", "lastupdated": "a"}]
    if "/ods160/" in url:
        return {"results": [{"datetime": NOW.isoformat(), "controlarea": c, "physicalflowatborder": v} for c, v in
                            (("France", -1500.0), ("Netherlands", -300.0), ("Germany", -200.0), ("Luxembourg", 100.0), ("United Kingdom", 600.0))], "total_count": 5}
    raise AssertionError(url)


def outlook(tmp_path, weather=lambda url: raw_weather(wind=10, temp=-6)):
    e = EnergyOutlook("elia", tmp_path / "e.json", client=EliaClient(transport=fake_elia, retries=0), weather=weather, now_fn=lambda: NOW)
    e.refresh()
    return e


def test_week_ahead_finds_the_tight_moment_and_the_shared_risk(tmp_path):
    r = outlook(tmp_path).read()
    assert r["live"] and r["tight"]["rest"] == 11500 and "Tightest moment" in r["bottom_line"]["text"]
    assert {n["code"]: n["now"] for n in r["neighbours"]} == {"FR": 1500, "NL": 300, "DE": 200, "GB": -600, "LU": -100}     # + = comes to Belgium
    assert all(n["risk"] == "high" for n in r["neighbours"])
    assert r["outages"] == [{"name": "Plant A", "mw": 900, "until": "2026-12-24"}]


def test_a_failing_source_keeps_the_last_good_value(tmp_path):
    e = outlook(tmp_path)

    def broken(url):
        raise energy.SourceError("down")
    e.weather = broken
    e.refresh()
    r = e.read()
    assert "weather" in r["errors"] and r["days"] and r["live"]


def test_offline_the_what_if_still_works(tmp_path):
    r = EnergyOutlook("off", tmp_path / "none.json", now_fn=lambda: NOW).read()
    assert not r["live"] and r["series"] == [] and "past year" in r["bottom_line"]["text"]
    assert r["reference"]["imports"]["record"] > 5000 and len(r["presets"]) == 6


def test_exercise_weather_is_quoted_and_never_from_the_future():
    from crisisgraph.exercise_context import exercise_weather
    m = lambda t, text, party="KMI-IRM": {"id": str(t), "t": t, "at": "2027-01-19T14:08", "text": text, "source": "call", "party_label": party}
    msgs = [m(1, "Ask KMI for hourly wind/ice update", "CCP"), m(2, "KMI: gusts up to 110 km/h on the coast.")]
    w = exercise_weather(msgs)
    assert w["value"] == "Gusts up to 110 km/h on the coast." and w["t"] == 2
    assert exercise_weather(msgs[:1]) is None
    assert exercise_weather(msgs + [m(3, "code orange from KMI, gusts 200 km/h", "CCC")])["t"] == 2     # the service itself wins
