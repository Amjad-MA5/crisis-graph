"""Energy outlook: weather, the week ahead, help from neighbouring countries, and "what if sources run out".

PUBLIC data only, on its own clock, never mixed with the exercise:
  * Elia Open Data  demand, wind and sun forecast (ods002/086/210), flows by border (ods160), plants out (ods202)
  * Open-Meteo      weather in Belgium and next door (public cities only)
  * data/reference/energy_reference.json   one year of Elia data boiled down (works offline)

Requests carry dataset ids, time filters and the coordinates of public cities: nothing from the exercise.
The "what if" model is deliberately simple and says so: it adds up what Belgium can make and what its borders
have really carried, and compares that with what Belgium needs. It is not a forecast and gives no instructions.
"""
from __future__ import annotations

import json
import math
import threading
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .elia import EliaClient, SourceError, normalise_area
from .qh import BRU, iso, parse

ROOT = Path(__file__).resolve().parents[2]
REF_FILE = ROOT / "data" / "reference" / "energy_reference.json"
WEATHER_HOST = "api.open-meteo.com"
WEATHER_CREDIT = "Weather data by Open-Meteo.com (CC BY 4.0)"
COUNTRY = {"FR": "France", "NL": "Netherlands", "DE": "Germany", "GB": "Great Britain", "LU": "Luxembourg"}
# public places; (code, name, lat, lon). Wind is read where the country's wind farms are.
PLACES = [("BE", "Coast", 51.23, 2.92), ("BE", "Brussels", 50.85, 4.35), ("BE", "Liège", 50.63, 5.57), ("BE", "Ardennes", 50.00, 5.72),
          ("FR", "Northern France", 49.9, 2.5), ("NL", "Den Helder", 52.95, 4.76), ("DE", "Northern Germany", 53.55, 9.0),
          ("GB", "Humber", 53.6, -0.3), ("LU", "Luxembourg", 49.61, 6.13)]
SOURCES = [("wind", "Wind"), ("solar", "Sun"), ("nuclear", "Nuclear"), ("gas", "Gas"), ("storage", "Batteries and pumped storage"),
           ("other", "Other plants")]
WEATHER_DRIVEN = ("wind", "solar")
ICE, SNOW, STORM = {56, 57, 66, 67}, {71, 73, 75, 77, 85, 86}, {95, 96, 99}
# our own plain thresholds (not an official warning scale)
GUST_HIGH, GUST_WATCH, CALM_KMH, COLD_C, LOW_RENEWABLE_MW = 90, 75, 18, -3, 1200
CUT_BLOCK, CUT_BLOCKS = (500, 750), 8         # size and number of blocks in the national power-cut plan (dhnet.be, 9 Dec 2022)


def reference() -> dict:
    return json.loads(REF_FILE.read_text(encoding="utf-8"))


gw = lambda mw: f"{mw / 1000:.1f} GW"


def local(dt: datetime) -> str:
    """'2026-12-10T13:45:00+01:00' in Belgian time."""
    return dt.astimezone(BRU).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- what if
def stress(ref: dict, off: set[str] = frozenset(), without: set[str] = frozenset(), need: float | None = None,
           neighbours: list[dict] | None = None) -> dict[str, Any]:
    """Belgium's balance when some sources are gone (`off`) and some neighbours cannot help (`without`)."""
    need = float(need or ref["peak_demand"]["mw"])
    src = []
    for key, name in SOURCES:
        r = ref["sources"][key]
        # plants: the most they reached in a year; wind and sun: their average (their best hour says nothing about tonight)
        mw = r["average"] if key in WEATHER_DRIVEN else r["best"]
        src.append({"key": key, "label": name, "mw": mw, "on": key not in off, "lowest": r["lowest"]})
    own = sum(s["mw"] for s in src if s["on"])
    imp = ref["imports"]
    helpers = {c: v for c, v in imp["best_by_border"].items() if c not in without}
    can_import = min(imp["record"], sum(helpers.values()))
    gap = max(0.0, need - own)
    used = min(gap, can_import)
    missing = gap - used
    total = sum(helpers.values()) or 1
    share = {c: round(used * v / total) for c, v in helpers.items()}
    level = ("own" if gap == 0 else "collapse" if missing > CUT_BLOCK[1] * CUT_BLOCKS else "short" if missing > 0
             else "tight" if used > imp["often"] else "normal")
    if level == "own":
        head = "Belgium can cover its own needs. It often still buys from abroad, when that is cheaper."
    elif level == "normal":
        head = f"Belgium needs {gw(used)} from its neighbours. It has done that many times this year."
    elif level == "tight":
        head = f"Belgium needs {gw(used)} from its neighbours. The most it took in a whole year was {gw(imp['record'])}."
    else:
        lead = "Even with every neighbour helping," if not without else "With the help that is left," if helpers else "Without help from abroad,"
        head = f"Not enough power. {lead} {gw(missing)} is missing. That is {missing / need * 100:.0f}% of what Belgium needs."
    order = sorted(helpers, key=lambda c: -helpers[c])
    steps = []
    if used > 0:
        steps.append({"title": "Ask the neighbours early", "text": f"{_join([COUNTRY[c].replace('Netherlands', 'the Netherlands') for c in order[:2]])} can carry the most. They may be short at the same time, because they share the same weather."})
    if level in ("tight", "short", "collapse"):
        steps.append({"title": "Ask large users to use less", "text": "Factories and the public, before anything is cut."})
    if missing > 0:
        lo, hi = math.ceil(missing / CUT_BLOCK[1]), math.ceil(missing / CUT_BLOCK[0])
        text = (f"About {lo} to {hi} of the {CUT_BLOCKS} blocks in the national plan." if hi <= CUT_BLOCKS and lo != hi else
                f"All {CUT_BLOCKS} blocks in the national plan would not be enough. The grid itself is at risk." if lo > CUT_BLOCKS else
                f"At least {lo} of the {CUT_BLOCKS} blocks in the national plan.")
        steps.append({"title": "Planned power cuts", "text": text + " The ministers decide, the day before."})
    if level != "own":
        steps.append({"title": "One number for everyone", "text": "Make sure the National Crisis Centre, the ministries and the neighbours all have the same figure."})
    return {"need": round(need), "own": round(own), "gap": round(gap), "imported": round(used), "can_import": round(can_import), "missing": round(missing),
            "level": level, "headline": head, "sources": src, "steps": steps,
            "neighbours": [{"code": c, "name": n, "on": c not in without, "best": imp["best_by_border"][c], "share": share.get(c, 0)}
                           for c, n in COUNTRY.items()],
            "record": imp["record"], "usual": imp["usual"], "dependence": round(used / imp["record"] * 100)}


PRESETS = [
    {"key": "normal", "label": "Normal winter day", "off": [], "without": [], "note": "Average wind and sun, every plant running."},
    {"key": "calm", "label": "No wind, no sun", "off": ["wind", "solar"], "without": [],
     "note": "A dark, still day. It really happens."},
    {"key": "nuclear", "label": "+ no nuclear", "off": ["wind", "solar", "nuclear"], "without": [], "note": "Nuclear was also at zero for months this year."},
    {"key": "gas", "label": "+ no gas", "off": ["wind", "solar", "nuclear", "gas"], "without": [], "note": "Gas supply fails as well."},
    {"key": "all", "label": "Everything runs out", "off": [k for k, _ in SOURCES], "without": [], "note": "Belgium makes nothing. Only the borders are left."},
    {"key": "alone", "label": "+ neighbours can't help", "off": [k for k, _ in SOURCES], "without": list(COUNTRY), "note": "The worst case: no power from abroad either."},
]


def _join(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else f"{', '.join(xs[:-1])} and {xs[-1]}" if xs else "Nobody"


# --------------------------------------------------------------------------- the week ahead
def weather_url() -> str:
    q = {"latitude": ",".join(str(p[2]) for p in PLACES), "longitude": ",".join(str(p[3]) for p in PLACES),
         "hourly": "temperature_2m,wind_speed_100m,wind_gusts_10m,weather_code", "forecast_days": 7, "timezone": "UTC"}
    return f"https://{WEATHER_HOST}/v1/forecast?" + urllib.parse.urlencode(q)


def _get_weather(url: str) -> Any:
    if urllib.parse.urlparse(url).hostname != WEATHER_HOST:
        raise SourceError("host not allowed")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "crisis-graph-demo/0.3"})
        with urllib.request.urlopen(req, timeout=20) as r:                         # noqa: S310 (allowlisted host)
            return json.loads(r.read().decode())
    except Exception as exc:
        raise SourceError(f"weather: {type(exc).__name__}") from None


def weather_days(raw: list[dict]) -> dict[str, list[dict]]:
    """Per country and Belgian calendar day: coldest, warmest, strongest gust, mean wind at turbine height, ice, snow."""
    acc: dict[str, dict[str, dict[str, list]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for (code, _n, _a, _o), loc in zip(PLACES, raw):
        h = loc["hourly"]
        for i, t in enumerate(h["time"]):
            day = local(parse(t + ":00+00:00"))[:10]
            d = acc[code][day]
            for src, dst in (("temperature_2m", "temp"), ("wind_speed_100m", "wind"), ("wind_gusts_10m", "gust"), ("weather_code", "code")):
                if h[src][i] is not None:
                    d[dst].append(h[src][i])
    out = {}
    for code, days in acc.items():
        out[code] = [{"day": day, "min": round(min(v["temp"])), "max": round(max(v["temp"])), "gust": round(max(v["gust"])),
                      "wind": round(sum(v["wind"]) / len(v["wind"])), "ice": any(c in ICE for c in v["code"]),
                      "snow": any(c in SNOW for c in v["code"])}
                     for day, v in sorted(days.items()) if len(v["temp"]) >= 12]
    return out


def day_risks(w: dict | None, wind_sun: float | None) -> list[dict]:
    """What the weather means for the grid that day, in plain words."""
    out = []
    if w:
        if w["gust"] >= GUST_WATCH:
            out.append({"kind": "storm", "level": "high" if w["gust"] >= GUST_HIGH else "watch",
                        "text": f"Gusts up to {w['gust']} km/h: lines at risk, sea wind farms may switch off"})
        if w["ice"]:
            out.append({"kind": "ice", "level": "high", "text": "Freezing rain: ice on power lines"})
        if w["snow"]:
            out.append({"kind": "snow", "level": "watch", "text": "Snow: crews travel slower"})
        if w["min"] <= COLD_C:
            out.append({"kind": "cold", "level": "watch", "text": f"Cold ({w['min']} °C): people use more power"})
    if wind_sun is not None and wind_sun < LOW_RENEWABLE_MW:
        out.append({"kind": "calm", "level": "watch", "text": f"Little wind and sun ({gw(wind_sun)} on average)"})
    return out


def neighbour_risk(w: dict | None) -> tuple[str, str]:
    """Could this neighbour be short of power on the same day? Our own reading of the weather."""
    if not w:
        return "unknown", "No weather data"
    calm, cold = w["wind"] < CALM_KMH, w["min"] <= COLD_C
    if calm and cold:
        return "high", f"Cold and still there too ({w['min']} °C, wind {w['wind']} km/h): may need its own power"
    if calm or cold:
        return "watch", (f"Little wind there too ({w['wind']} km/h)" if calm else f"Cold there too ({w['min']} °C): its demand is high")
    return "ok", f"Wind {w['wind']} km/h, {w['min']} to {w['max']} °C: should be able to help"


class EnergyOutlook:
    def __init__(self, mode: str, cache: Path, store=None, client: EliaClient | None = None,
                 weather: Callable[[str], Any] | None = None, now_fn=None):
        self.mode, self.cache, self.store = mode, cache, store
        self.client = client or EliaClient(timeout=30)
        self.weather = weather or _get_weather
        self.now = now_fn or (lambda: datetime.now(timezone.utc))
        self.ref = reference()
        self.errors: dict[str, str] = {}
        self.data: dict[str, Any] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        if mode == "elia" and cache.exists():
            try:
                self.data = json.loads(cache.read_text(encoding="utf-8"))
            except ValueError:
                self.data = {}

    # ------------------------------------------------------------------ worker (the read path never uses the network)
    def start(self) -> None:
        if self.mode == "elia" and not self._thread:
            self._thread = threading.Thread(target=self._loop, name="crisisgraph-energy", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.refresh()
            except Exception as exc:                       # never let the worker die
                self.errors["worker"] = f"{type(exc).__name__}: {exc}"
            self._stop.wait(900)

    def _export(self, ds: str, **params) -> list[dict]:
        r = self.client._get(f"{ds}/exports/json", params)
        if not isinstance(r, list):
            raise SourceError("unexpected response shape")
        return r

    def refresh(self) -> None:
        now = self.now()
        since = f"datetime >= date'{iso(now - timedelta(minutes=30))}'"
        jobs = {
            "demand": lambda: {iso(parse(r["datetime"])): r["mostrecentforecast"] for r in self._export(
                "ods002", select="datetime,mostrecentforecast", where=since, order_by="datetime") if r.get("mostrecentforecast") is not None},
            "wind": lambda: {iso(parse(r["datetime"])): r["fc"] for r in self._export(
                "ods086", select="datetime,sum(mostrecentforecast) as fc", where=since, group_by="datetime", order_by="datetime") if r.get("fc") is not None},
            "sun": lambda: {iso(parse(r["datetime"])): r["mostrecentforecast"] for r in self._export(
                "ods210", select="datetime,mostrecentforecast", where=f"region='Belgium' and gridconnectiontype='Total' and {since}",
                order_by="datetime") if r.get("mostrecentforecast") is not None},
            "flows": self._flows,
            "outages": lambda: self._outages(now),
            "weather": lambda: weather_days(self.weather(weather_url())),
        }
        for name, job in jobs.items():
            try:
                self.data[name] = {"at": iso(now), "value": job()}
                self.errors.pop(name, None)
            except (SourceError, KeyError, ValueError, TypeError) as exc:
                self.errors[name] = str(exc)[:160]         # the last good value stays, with its own time
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        self.cache.write_text(json.dumps(self.data), encoding="utf-8")
        self._to_graph()

    def _flows(self) -> dict[str, Any]:
        page = self.client.latest("ods160", limit=40)
        out: dict[str, Any] = {}
        for r in sorted(page.rows, key=lambda r: r["datetime"], reverse=True):
            code = normalise_area(r.get("controlarea"))
            if code and code not in out and r.get("physicalflowatborder") is not None:
                out[code] = {"mw": round(-r["physicalflowatborder"]), "at": r["datetime"]}        # + = Belgium imports
        return out

    def _outages(self, now: datetime) -> list[dict]:
        n = f"date'{iso(now)}'"
        rows = self._export("ods202", select="productionunitname,technicalpmax,availablepowerduringoutage,enddatetime,lastupdated",
                            where=f"type='Forced' and outagestatus='Active' and startdatetime <= {n} and enddatetime >= {n} and technicalpmax >= 300")
        best: dict[str, dict] = {}
        for r in rows:                                      # several messages per plant: keep the newest
            k = r["productionunitname"]
            if k not in best or (r.get("lastupdated") or "") > (best[k].get("lastupdated") or ""):
                best[k] = r
        return [{"name": k, "mw": (r["technicalpmax"] or 0) - (r["availablepowerduringoutage"] or 0), "until": r["enddatetime"][:10]}
                for k, r in sorted(best.items(), key=lambda x: -(x[1]["technicalpmax"] or 0))]

    def _to_graph(self) -> None:
        """Countries, borders and their weather in the public graph, next to the other public observations."""
        if self.store is None:
            return
        rows = [dict(d, code=c, uid=f"{c}|{d['day']}") for c, days in (self._value("weather") or {}).items() for d in days]
        self.store.write("""UNWIND $rows AS r MERGE (a:CGPublic:PubArea {uid:r.code})
            MERGE (w:CGPublic:PubWeather {uid:r.uid}) SET w.day = r.day, w.min = r.min, w.max = r.max, w.gust = r.gust, w.wind = r.wind,
                  w.ice = r.ice, w.snow = r.snow, w.credit = 'Open-Meteo.com (CC BY 4.0)'
            MERGE (w)-[:IN_AREA]->(a)""", rows)
        self.store.write("""UNWIND $rows AS r MATCH (b:PubBorder {uid:'BE-' + r.code}) SET b.best_import_mw = r.mw""",
                         [{"code": c, "mw": mw} for c, mw in self.ref["imports"]["best_by_border"].items()])

    # ------------------------------------------------------------------ read
    def _value(self, name: str):
        return (self.data.get(name) or {}).get("value")

    def read(self) -> dict[str, Any]:
        now, ref = self.now(), self.ref
        demand, wind, sun = (self._value(k) or {} for k in ("demand", "wind", "sun"))
        series = [{"t": t, "need": round(v), "wind": round(wind[t]), "sun": round(sun[t])}
                  for t, v in sorted(demand.items()) if t in wind and t in sun and parse(t) >= now - timedelta(minutes=30)]
        weather = self._value("weather") or {}
        by_day: dict[str, list] = defaultdict(list)
        for p in series:
            by_day[local(parse(p["t"]))[:10]].append(p)
        days = []
        for w in weather.get("BE", []):
            if w["day"] < local(now)[:10]:
                continue
            ps = by_day.get(w["day"])
            ws = sum(p["wind"] + p["sun"] for p in ps) / len(ps) if ps else None
            days.append(dict(w, wind_sun=round(ws) if ws is not None else None, risks=day_risks(w, ws)))
        tight = None
        if series:
            p = max(series, key=lambda p: p["need"] - p["wind"] - p["sun"])
            rest = p["need"] - p["wind"] - p["sun"]
            plants = sum(ref["sources"][k]["best"] for k, _ in SOURCES if k not in WEATHER_DRIVEN)
            tight = dict(p, rest=rest, local=local(parse(p["t"]))[:16], plants=plants, needs_import=max(0, rest - plants),
                         if_no_nuclear=max(0, rest - plants + ref["sources"]["nuclear"]["best"]))
        tday = tight["local"][:10] if tight else local(now)[:10]
        flows = self._value("flows") or {}
        neigh = []
        for c, n in COUNTRY.items():
            w = next((x for x in weather.get(c, []) if x["day"] == tday), None)
            risk, why = neighbour_risk(w)
            neigh.append({"code": c, "name": n, "best": ref["imports"]["best_by_border"][c], "now": flows.get(c, {}).get("mw"),
                          "flow_at": flows.get(c, {}).get("at"), "risk": risk, "why": why, "weather": w})
        return {"mode": self.mode, "clock": local(now)[:16], "live": bool(series), "reference": ref, "presets": PRESETS,
                "series": series[::4], "days": days[:7], "tight": tight, "neighbours": neigh, "net_import": sum(x["mw"] for x in flows.values()) if len(flows) >= 4 else None,
                "outages": self._value("outages") or [], "updated": {k: parse(v["at"]).astimezone(BRU).strftime("%H:%M" if local(parse(v["at"]))[:10] == local(now)[:10] else "%d %b, %H:%M") for k, v in self.data.items()},
                "errors": self.errors, "bottom_line": self._bottom_line(tight, days, neigh),
                "credit": [ref["credit"], WEATHER_CREDIT], "licence_url": ref["licence_url"]}

    def _bottom_line(self, tight: dict | None, days: list[dict], neigh: list[dict]) -> dict[str, str]:
        ref = self.ref
        if not tight:
            return {"level": "info", "text": f"No live forecast right now. The past year is known: Belgium needed at most {gw(ref['peak_demand']['mw'])} "
                                             f"and took at most {gw(ref['imports']['record'])} from its neighbours."}
        when = datetime.fromisoformat(tight["local"]).strftime("%A %H:%M")
        text = f"Tightest moment this week: {when}. Belgium needs {gw(tight['need'])}; wind and sun give {gw(tight['wind'] + tight['sun'])}."
        if tight["needs_import"] > 0:
            text += f" At least {gw(tight['needs_import'])} must come from abroad."
        elif tight["if_no_nuclear"] > 0:
            text += " Belgian plants could just cover the rest, but not without nuclear."
        else:
            text += " Belgian plants can cover the rest."
        bad = [d for d in days if any(r["level"] == "high" for r in d["risks"])]
        if bad:
            text += f" Weather to watch: {datetime.fromisoformat(bad[0]['day']).strftime('%A')}, {bad[0]['risks'][0]['text'].split(':')[0].lower()}."
        level = "act" if tight["needs_import"] > ref["imports"]["often"] else "watch" if bad or tight["needs_import"] > ref["imports"]["usual"] else "info"
        return {"level": level, "text": text}
