"""Read-only client for Elia Open Data (Explore API v2.1) and the five dataset adapters.

Only https://opendata.elia.be is contacted. Requests carry dataset ids and time filters only:
never exercise messages, asset ids, rosters, coordinates or personal data.

The adapters are pure functions over API records, so the live API and the synthetic offline
fixtures go through exactly the same code.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

from .qh import QH, iso, parse, quarter_hour, utc

HOST = "opendata.elia.be"
BASE = f"https://{HOST}/api/explore/v2.1/catalog/datasets"
CREDIT = "Elia Transmission Belgium SA — Elia Open Data"
LICENCE_URL = "https://opendata.elia.be/pages/licence"

DATASETS: dict[str, dict[str, Any]] = {
    "ods164": {"title": "Individual decremental (downward) balancing energy bids — aFRR and mFRR",
               "fields": {"datetime": "datetime", "resolutioncode": "text", "rank": "int",
                          "energybidactivationorder": "int", "balancingproduct": "text", "energybidvolume": "double",
                          "cumulativevolume": "double", "energybidmarginalprice": "double", "availability": "text"},
               "refresh_s": 600, "stale_s": 3 * 3600},
    "ods160": {"title": "Physical flow by border (near real-time)",
               "fields": {"datetime": "datetime", "resolutioncode": "text", "controlarea": "text",
                          "physicalflowatborder": "double"},
               "refresh_s": 300, "stale_s": 2 * 3600},
    "ods161": {"title": "Imbalance prices per minute (indicative, non-validated)",
               "fields": {"datetime": "datetime", "resolutioncode": "text", "quarterhour": "datetime",
                          "qualitystatus": "text", "imbalanceprice": "double"},
               "refresh_s": 120, "stale_s": 1800},
    "ods169": {"title": "Current system imbalance and area control error (ACE)",
               "fields": {"datetime": "datetime", "resolutioncode": "text", "qualitystatus": "text",
                          "systemimbalance": "double", "ace": "double"},
               "refresh_s": 120, "stale_s": 1800},
    "ods057": {"title": "Frequency and FCR demand per 10 seconds",
               "fields": {"datetime": "datetime", "resolutioncode": "text", "actualfrequency": "double"},
               "refresh_s": 3600, "stale_s": 3 * 86400},
}

# Belgium's neighbours as published in ODS160 ('controlarea'), with documented aliases.
BORDERS = [("FR", "France"), ("NL", "Netherlands"), ("DE", "Germany"), ("LU", "Luxembourg"),
           ("GB", "Great Britain (Nemo Link)")]
AREA_ALIASES = {"france": "FR", "netherlands": "NL", "the netherlands": "NL", "germany": "DE", "luxembourg": "LU",
                "united kingdom": "GB", "great britain": "GB", "uk": "GB", "gb": "GB", "fr": "FR", "nl": "NL",
                "de": "DE", "lu": "LU"}


class SourceError(Exception):
    """The source could not be read (network, HTTP, schema). Never shown as a zero."""


@dataclass
class Page:
    rows: list[dict]
    total: int
    complete: bool
    url: str


@dataclass
class EliaClient:
    transport: Callable[[str], dict] | None = None
    timeout: float = 15.0
    retries: int = 2
    calls: list[str] = field(default_factory=list)

    def _get(self, path: str, params: dict | None = None) -> dict:
        url = f"{BASE}/{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
        if urllib.parse.urlparse(url).hostname != HOST:
            raise SourceError("host not allowed")
        delay = 2.0
        for attempt in range(self.retries + 1):
            self.calls.append(url)
            try:
                if self.transport is not None:
                    return self.transport(url)
                req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                           "User-Agent": "crisis-graph-demo/0.3"})
                with urllib.request.urlopen(req, timeout=self.timeout) as r:  # noqa: S310 (allowlisted host)
                    return json.loads(r.read().decode())
            except urllib.error.HTTPError as exc:
                if exc.code in (429, 500, 502, 503, 504) and attempt < self.retries:
                    ra = exc.headers.get("Retry-After") if exc.headers else None
                    time.sleep(min(float(ra), 20) if ra and ra.isdigit() else delay)
                    delay *= 2
                    continue
                raise SourceError(f"HTTP {exc.code}") from None
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if attempt < self.retries:
                    time.sleep(delay)
                    delay *= 2
                    continue
                raise SourceError(f"network: {type(exc).__name__}") from None
            except ValueError:
                raise SourceError("response is not JSON") from None
        raise SourceError("retries exhausted")

    def metadata(self, ds: str) -> dict:
        return self._get(ds)

    def validate(self, ds: str) -> list[str]:
        """Compare the live metadata with the fields and types this adapter relies on."""
        meta = self.metadata(ds)
        have = {f["name"]: f.get("type") for f in meta.get("fields", [])}
        errs = []
        for name, typ in DATASETS[ds]["fields"].items():
            if name not in have:
                errs.append(f"missing field {name}")
            elif have[name] != typ:
                errs.append(f"field {name} is {have[name]}, expected {typ}")
        return errs

    def page_all(self, ds: str, where: str, order_by: str = "datetime", max_rows: int = 5000) -> Page:
        """Every record matching `where`, page by page; complete=False if anything is missing."""
        rows: list[dict] = []
        offset, total = 0, None
        url = ""
        while True:
            r = self._get(f"{ds}/records", {"where": where, "order_by": order_by, "limit": 100, "offset": offset})
            url = url or self.calls[-1]
            if "results" not in r:
                raise SourceError("unexpected response shape")
            total = r.get("total_count", total)
            batch = r["results"]
            rows += batch
            offset += len(batch)
            if not batch or total is None or offset >= total or offset >= max_rows:
                break
        complete = total is not None and len(rows) == total
        return Page(rows, total or len(rows), complete, url)

    def latest(self, ds: str, where: str | None = None, limit: int = 100) -> Page:
        p = {"order_by": "datetime desc", "limit": limit}
        if where:
            p["where"] = where
        r = self._get(f"{ds}/records", p)
        if "results" not in r:
            raise SourceError("unexpected response shape")
        return Page(r["results"], r.get("total_count", len(r["results"])), True, self.calls[-1])


def between(field_: str, start: datetime, end: datetime) -> str:
    return f"{field_} >= date'{iso(start)}' and {field_} < date'{iso(end)}'"


# --------------------------------------------------------------------------- adapters (pure)

def require(row: dict, *names: str) -> None:
    for n in names:
        if n not in row:
            raise SourceError(f"record without {n}")


def bids_summary(rows: list[dict], start: datetime, complete: bool) -> dict:
    """Downward bids for one quarter-hour, grouped by product and availability.

    Offered volume = sum of individual bid volumes (cumulative merit-order volumes are never summed).
    Distinct bids with the same time and product are all kept. Totals are withheld unless the whole
    interval was read."""
    end = start + QH
    groups: dict[tuple[str, str], dict] = {}
    skipped = 0
    for r in rows:
        require(r, "datetime", "balancingproduct", "energybidvolume", "energybidmarginalprice", "availability")
        t = parse(r["datetime"])
        if t is None or not (start <= t < end):
            skipped += 1                       # day-ahead or neighbouring rows never leak into this interval
            continue
        k = (r["balancingproduct"], r["availability"])
        g = groups.setdefault(k, {"product": k[0], "availability": k[1], "bids": 0, "offered_mw": 0.0,
                                  "price_min": None, "price_max": None})
        g["bids"] += 1
        if r["energybidvolume"] is not None:
            g["offered_mw"] += float(r["energybidvolume"])
        p = r["energybidmarginalprice"]
        if p is not None:
            g["price_min"] = p if g["price_min"] is None else min(g["price_min"], p)
            g["price_max"] = p if g["price_max"] is None else max(g["price_max"], p)
    out = sorted(groups.values(), key=lambda g: (g["product"], g["availability"] != "Available"))
    for g in out:
        g["offered_mw"] = round(g["offered_mw"], 1) if complete else None   # 'Partial coverage': no total
    return {"interval_start": iso(start), "interval_end": iso(end), "complete": complete,
            "coverage": "Complete" if complete else "Partial coverage", "groups": out,
            "bids": sum(g["bids"] for g in out), "outside_interval": skipped}


def normalise_area(label: str | None) -> str | None:
    if label is None:
        return None
    return AREA_ALIASES.get(label.strip().lower())


def flows_snapshot(rows: list[dict], now: datetime) -> dict:
    """One common quarter-hour for all five borders (the latest one with any published row),
    plus the previous quarter-hour for comparison. Missing rows stay missing."""
    by: dict[tuple[str, datetime], dict] = {}
    for r in rows:
        require(r, "datetime", "controlarea", "physicalflowatborder")
        t = parse(r["datetime"])
        code = normalise_area(r["controlarea"])
        if t is None or code is None or t > utc(now):
            continue
        by[(code, t)] = {"value": r["physicalflowatborder"], "label": r["controlarea"],
                         "resolution": r.get("resolutioncode")}
    times = sorted({t for (_c, t) in by}, reverse=True)
    if not times:
        return {"interval_start": None, "rows": [], "complete": False}
    snap, prev = times[0], times[0] - QH
    out, complete, prev_complete = [], True, True
    for code, name in BORDERS:
        cur = by.get((code, snap))
        pr = by.get((code, prev))
        last = None
        if cur is None:
            complete = False
            older = sorted((t for (c, t) in by if c == code and t < snap), reverse=True)
            if older:
                last = {"value": by[(code, older[0])]["value"], "interval_start": iso(older[0])}
        if pr is None or pr["value"] is None:
            prev_complete = False
        v = None if cur is None else cur["value"]
        direction = ("unknown" if v is None else "export" if v > 0 else "import" if v < 0 else "zero")
        change = None
        if v is not None and pr is not None and pr["value"] is not None:
            change = round(v - pr["value"], 1)
        reversed_ = (v is not None and pr is not None and pr["value"] is not None and v * pr["value"] < 0)
        out.append({"code": code, "country": name, "publisher_label": (cur or pr or {}).get("label"),
                    "value_mw": v, "direction": direction, "mw_abs": None if v is None else abs(v),
                    "change_mw": change, "previous_mw": None if pr is None else pr["value"],
                    "reversed": reversed_, "last_known": last,
                    "status": "Observed" if v is not None else "No observation for this interval"})
    net = round(sum(r["value_mw"] for r in out), 1) if complete else None
    prev_net = (round(sum(r["previous_mw"] for r in out), 1) if prev_complete else None)
    return {"interval_start": iso(snap), "previous_start": iso(prev), "rows": out, "complete": complete,
            "net_export_mw": net, "net_change_mw": (round(net - prev_net, 1) if net is not None and prev_net is not None
                                                     else None),
            "sign_convention": "positive = Belgium exports to the neighbour; negative = Belgium imports"}


def latest_minute(rows: list[dict], value_fields: list[str], now: datetime) -> dict | None:
    """Newest published minute (never one in the future), with quality and quarter-hour."""
    best = None
    for r in rows:
        require(r, "datetime", *value_fields)
        t = parse(r["datetime"])
        if t is None or t > utc(now):
            continue
        if best is None or t > parse(best["datetime"]):
            best = r
    if best is None:
        return None
    out = {"time": iso(parse(best["datetime"])), "quality": best.get("qualitystatus"),
           "quarterhour": best.get("quarterhour")}
    for f in value_fields:
        out[f] = best[f]
    return out
