"""Public grid & market context: refresh (background worker) and read (API). Separate clock.

Modes (CRISISGRAPH_PUBLIC): off -> "Not configured"; fixture -> synthetic, offline, labelled
"Synthetic example"; elia -> real Elia Open Data. The read path never calls the network: it reads
the :CGPublic namespace in Neo4j and labels freshness honestly. Nothing here reads or writes
exercise data.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from .elia import (BORDERS, CREDIT, DATASETS, LICENCE_URL, EliaClient, SourceError, between, bids_summary,
                   flows_snapshot, latest_minute, normalise_area)
from .fixtures import LABEL as SYNTH, FixtureTransport
from .news import check, claim_of, fetch_feeds, synthetic_items
from .pstore import PublicStore
from .qh import QH, age_text, interval_label, iso, local, parse, quarter_hour

EXPLAIN = [
    {"term": "FCR", "text": "Frequency Containment Reserve: reacts automatically within seconds to stop a frequency deviation."},
    {"term": "aFRR", "text": "automatic Frequency Restoration Reserve: brings frequency and the area balance back within minutes. "
                             "Exchanged across Europe on PICASSO."},
    {"term": "mFRR", "text": "manual Frequency Restoration Reserve: activated by the operator for larger or longer imbalances. "
                             "Exchanged across Europe on MARI."},
    {"term": "BSP", "text": "Balancing Service Provider: a company that offers balancing energy. Bids here are anonymous: "
                            "no provider, activation or behaviour can be inferred from them."},
    {"term": "Offered ≠ activated", "text": "Offered bid volume is not proof of activation, and a bid price is not the "
                                            "imbalance settlement price."},
]


class PublicContext:
    def __init__(self, cfg, store, transport=None, now_fn=None, news_urls: list[str] | None = None):
        self.mode = cfg.public_mode
        self.now = now_fn or (lambda: datetime.now(timezone.utc))
        if transport is None and self.mode == "fixture":
            transport = FixtureTransport()
        self.client = EliaClient(transport=transport)
        self.pstore = PublicStore(store)
        self.news_urls = news_urls if news_urls is not None else cfg.news_feeds
        self.status: dict[str, dict[str, Any]] = {ds: {} for ds in DATASETS}
        self.schema_ok: dict[str, float] = {}
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        if self.mode != "off":
            self.pstore.ensure_schema()

    # ------------------------------------------------------------------ worker
    def start(self) -> None:
        if self.mode == "off" or self._thread:
            return
        self._thread = threading.Thread(target=self._loop, name="crisisgraph-public", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.refresh()
            except Exception as exc:                      # never let the worker die
                self.status.setdefault("_worker", {})["error"] = f"{type(exc).__name__}: {exc}"
            self._stop.wait(30)

    def due(self, ds: str, now: datetime) -> bool:
        last = self.status[ds].get("attempt_ts")
        return last is None or (now.timestamp() - last) >= DATASETS[ds]["refresh_s"]

    def refresh(self, force: bool = False) -> dict[str, str]:
        out = {}
        if self.mode == "off":
            return out
        with self.lock:
            now = self.now()
            for ds in DATASETS:
                if force or self.due(ds, now):
                    out[ds] = self._refresh(ds, now)
            if force or self.due_news(now):
                self._refresh_news(now)
        return out

    def _refresh(self, ds: str, now: datetime) -> str:
        st = self.status[ds]
        st["attempt_ts"] = now.timestamp()
        ra = iso(now)
        try:
            if now.timestamp() - self.schema_ok.get(ds, 0) > 6 * 3600:
                errs = self.client.validate(ds)
                if errs:
                    raise SourceError("schema changed: " + "; ".join(errs))
                self.schema_ok[ds] = now.timestamp()
            cur, _ = quarter_hour(now)
            if ds == "ods164":
                for start in (cur - QH, cur):
                    page = self.client.page_all(ds, between("datetime", start, start + QH), "balancingproduct, rank")
                    rows = [r for r in page.rows if parse(r.get("datetime")) == start]   # never tomorrow's bids
                    self.pstore.write_bid_snapshot(iso(start), rows, page.complete and len(rows) == page.total,
                                                   ra, self.mode, page.url)
                url = page.url
            elif ds == "ods160":
                page = self.client.latest(ds, f"datetime >= date'{iso(now - timedelta(hours=3))}'")
                rows = []
                for r in page.rows:
                    code = normalise_area(r.get("controlarea"))
                    t = parse(r.get("datetime"))
                    if code is None or t is None:
                        continue
                    rows.append({"key": f"BE-{code}|{iso(t)}", "start": iso(t), "metric": "physical_flow", "unit": "MW",
                                 "value": r.get("physicalflowatborder"), "quality": r.get("resolutioncode"),
                                 "border": f"BE-{code}", "publisher_label": r.get("controlarea")})
                self.pstore.write_observations(ds, rows, ra, self.mode, page.url)
                url = page.url
            elif ds in ("ods161", "ods169"):
                page = self.client.latest(ds, f"datetime >= date'{iso(now - timedelta(minutes=30))}'", limit=30)
                metrics = (("imbalanceprice", "imbalance_price", "€/MWh"),) if ds == "ods161" else \
                    (("systemimbalance", "system_imbalance", "MW"), ("ace", "ace", "MW"))
                rows = []
                for r in page.rows:
                    t = parse(r.get("datetime"))
                    if t is None or t > now:
                        continue
                    for f, metric, unit in metrics:
                        rows.append({"key": f"BE|{metric}|{iso(t)}", "start": iso(t), "metric": metric, "unit": unit,
                                     "value": r.get(f), "quality": r.get("qualitystatus"), "border": None,
                                     "publisher_label": r.get("quarterhour")})
                self.pstore.write_observations(ds, rows, ra, self.mode, page.url)
                url = page.url
            else:  # ods057
                page = self.client.latest(ds, limit=6)
                rows = [{"key": f"BE|frequency|{r['datetime']}", "start": iso(parse(r["datetime"])), "metric": "frequency",
                         "unit": "Hz", "value": r.get("actualfrequency"), "quality": r.get("resolutioncode"),
                         "border": None, "publisher_label": None} for r in page.rows if parse(r.get("datetime"))]
                self.pstore.write_observations(ds, rows, ra, self.mode, page.url)
                url = page.url
            st.update({"ok": True, "error": None, "last_success_ts": now.timestamp()})
            self.pstore.dataset_status(ds, self.mode, True, ra, source_url=url)
            return "ok"
        except (SourceError, KeyError, TypeError, ValueError) as exc:
            st.update({"ok": False, "error": str(exc)})
            self.pstore.dataset_status(ds, self.mode, False, ra, error=str(exc))
            return f"error: {exc}"

    def due_news(self, now: datetime) -> bool:
        last = self.status.setdefault("news", {}).get("attempt_ts")
        return last is None or now.timestamp() - last >= 900

    def _refresh_news(self, now: datetime) -> None:
        st = self.status.setdefault("news", {})
        st["attempt_ts"] = now.timestamp()
        if self.mode == "fixture":
            items, errors = synthetic_items(now), []
        elif self.news_urls:
            items, errors = fetch_feeds(self.news_urls, now)
        else:
            st.update({"configured": False})
            return
        for it in items:
            c = claim_of(it["title"])
            it["claim_json"] = json.dumps(c) if c else None
        if items:
            self.pstore.write_news(items)
        st.update({"configured": True, "errors": errors, "last_success_ts": now.timestamp() if not errors else
                   st.get("last_success_ts")})

    # ------------------------------------------------------------------ read (no network)
    def state(self, ds: str, meta: dict | None, now: datetime) -> dict:
        if self.mode == "off":
            return {"state": "Not configured", "detail": "Public market context is switched off (CRISISGRAPH_PUBLIC=off)."}
        spec = DATASETS[ds]
        ls = parse((meta or {}).get("last_success"))
        err = (meta or {}).get("last_error") or self.status[ds].get("error")
        if ls is None:
            return {"state": "Unavailable", "detail": err or "Not retrieved yet."}
        age = (now - ls).total_seconds()
        label = "Fresh" if age <= 2 * spec["refresh_s"] else "Cached" if age <= spec["stale_s"] else "Stale"
        if err and label == "Fresh":
            label = "Cached"
        return {"state": label, "retrieved": local(ls), "retrieved_age": age_text(age),
                "detail": (f"Last refresh failed ({err}); showing the last successful retrieval." if err else None)}

    def read(self) -> dict[str, Any]:
        now = self.now()
        metas = self.pstore.datasets() if self.mode != "off" else {}
        sources = {}
        for ds, spec in DATASETS.items():
            m = metas.get(ds, {})
            sources[ds] = {"id": ds, "title": spec["title"], "credit": CREDIT, "licence_url": LICENCE_URL,
                           "page_url": f"https://opendata.elia.be/explore/dataset/{ds}/information/",
                           "source_url": m.get("source_url"), **self.state(ds, m, now)}
        synthetic = self.mode == "fixture"
        cur, _ = quarter_hour(now)
        out: dict[str, Any] = {"mode": self.mode, "synthetic": synthetic, "label": SYNTH if synthetic else None,
                               "clock": local(now), "clock_iso": iso(now), "sources": sources, "explain": EXPLAIN,
                               "neighbour_prices": {c: "Unknown — no public price source configured for this country"
                                                    for c, _ in BORDERS}}
        if self.mode == "off":
            return out
        usable = lambda ds: sources[ds]["state"] in ("Fresh", "Cached", "Stale")

        # balancing bids: current quarter-hour vs previous
        if usable("ods164"):
            def summ(start):
                snap = self.pstore.bid_snapshot(iso(start))
                if not snap:
                    return None
                s = bids_summary(snap["bids"], start, bool(snap["snapshot"].get("complete")))
                s.update({"retrieved": local(parse(snap["snapshot"]["retrieved_at"])),
                          "source_url": snap["snapshot"].get("source_url"),
                          "revisions": len(self.pstore.snapshot_history(iso(start)))})
                return s
            b, p = summ(cur), summ(cur - QH)
            if b:
                b["label"] = interval_label(cur)
                for g in b["groups"]:
                    pg = next((x for x in (p or {}).get("groups", []) if x["product"] == g["product"]
                               and x["availability"] == g["availability"]), None)
                    g["change_mw"] = (round(g["offered_mw"] - pg["offered_mw"], 1)
                                      if pg and g["offered_mw"] is not None and pg["offered_mw"] is not None else None)
            out["bids"] = b or {"label": interval_label(cur), "groups": [], "coverage": "No snapshot for this interval yet"}
        # border flows
        if usable("ods160"):
            obs = self.pstore.observations("ods160", iso(now - timedelta(hours=3)))
            rows = [{"datetime": o["start"], "controlarea": o.get("publisher_label") or o["border"].split("-")[1],
                     "physicalflowatborder": o.get("value"), "resolutioncode": o.get("quality")} for o in obs]
            f = flows_snapshot(rows, now)
            if f.get("interval_start"):
                f["label"] = interval_label(parse(f["interval_start"]))
                f["data_age"] = age_text((now - parse(f["interval_start"])).total_seconds())
                for r in f["rows"]:
                    r["source_url"] = sources["ods160"]["source_url"]
            out["flows"] = f
            out["flow_obs"] = [{"border": o["border"], "start": o["start"], "value": o.get("value")} for o in obs]
        # imbalance price, system imbalance & ACE, frequency
        def latest(ds, metric):
            obs = [o for o in self.pstore.observations(ds, iso(now - timedelta(days=3))) if o["metric"] == metric
                   and parse(o["start"]) <= now and o.get("value") is not None]
            return max(obs, key=lambda o: o["start"]) if obs else None
        if usable("ods161"):
            o = latest("ods161", "imbalance_price")
            out["imbalance_price"] = o and {"value": o["value"], "unit": "€/MWh", "minute": local(parse(o["start"])),
                                            "quarterhour": o.get("publisher_label"), "quality": o.get("quality"),
                                            "age": age_text((now - parse(o["start"])).total_seconds()),
                                            "note": "Indicative, non-validated minute value; not the final settlement price."}
        if usable("ods169"):
            si, ace = latest("ods169", "system_imbalance"), latest("ods169", "ace")
            out["system"] = si and {"system_imbalance_mw": si["value"], "ace_mw": ace["value"] if ace else None,
                                    "time": local(parse(si["start"])), "quality": si.get("quality"),
                                    "age": age_text((now - parse(si["start"])).total_seconds())}
        if usable("ods057"):
            o = latest("ods057", "frequency")
            out["frequency"] = o and {"value_hz": o["value"], "measured": local(parse(o["start"])),
                                      "age": age_text((now - parse(o["start"])).total_seconds()), "nominal_hz": 50.0,
                                      "note": "Measured value with its age; 50 Hz is the nominal value, not a measurement."}
        out["watch"] = self.watch(out, sources)
        out["news"] = self.news(out)
        return out

    def watch(self, out: dict, sources: dict) -> list[dict]:
        """Informational watch items. No invented thresholds; suppressed when the baseline is missing or stale."""
        items = []
        f = out.get("flows") or {}
        if sources.get("ods160", {}).get("state") in ("Fresh", "Cached"):
            for r in f.get("rows", []):
                if r["reversed"]:
                    prev_dir = "export" if r["previous_mw"] > 0 else "import"
                    items.append({"kind": "flow_reversal", "title": f"Flow direction changed on Belgium–{r['country']}",
                                  "text": f"{prev_dir} {abs(r['previous_mw']):.0f} MW → {r['direction']} {r['mw_abs']:.0f} MW "
                                          f"between {f['previous_start'][11:16]} and {f['interval_start'][11:16]} UTC.",
                                  "evidence": "ODS160", "uncertainty": "Physical flow alone does not show congestion, "
                                  "schedules, outages or whether the interconnector is in service."})
        return items

    def news(self, out: dict) -> dict:
        st = self.status.get("news", {})
        if self.mode != "fixture" and not self.news_urls:
            return {"state": "Not configured", "items": []}
        items = []
        for n in self.pstore.news():
            n = dict(n)
            n["claim"] = json.loads(n["claim_json"]) if n.get("claim_json") else None
            n["status"], n["why"] = check(n, out.get("flow_obs", []))
            n["sources"] = n.get("copies", 1)
            items.append(n)
        return {"state": "Fresh" if st.get("last_success_ts") else "Unavailable", "items": items,
                "errors": st.get("errors", [])}
