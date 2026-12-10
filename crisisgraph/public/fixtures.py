"""Synthetic, time-relative stand-in for the Elia Explore API (offline demo and tests).

Every figure produced here is a SYNTHETIC EXAMPLE: plausible shapes, invented numbers. It answers
the same URLs the real client sends (where / order_by / limit / offset), so the adapters, paging,
coverage and storage code are exercised exactly as with the live API. It also contains the awkward
cases on purpose: day-ahead bids, a border row published one quarter-hour late (GB), a flow that
reverses direction (NL), and frequency data published with a one-day delay.
"""
from __future__ import annotations

import hashlib
import re
import urllib.parse
from datetime import datetime, timedelta, timezone

from .elia import DATASETS
from .qh import QH, iso, parse, quarter_hour

LABEL = "Synthetic example"


def _r(*parts) -> float:
    """Deterministic pseudo-random number in [0, 1) from the parts."""
    h = hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()
    return int(h[:8], 16) / 0xFFFFFFFF


class FixtureTransport:
    def __init__(self, now: datetime | None = None, fail: set[str] | None = None, drop_field: dict | None = None):
        self._now = now
        self.fail = fail or set()                # dataset ids that answer with an error
        self.drop_field = drop_field or {}       # {ds: field} to simulate a schema change
        self.urls: list[str] = []

    def now(self) -> datetime:
        return self._now or datetime.now(timezone.utc)

    def __call__(self, url: str) -> dict:
        self.urls.append(url)
        u = urllib.parse.urlparse(url)
        parts = u.path.rstrip("/").split("/")
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        if parts[-1] == "records":
            ds = parts[-2]
            if ds in self.fail:
                from .elia import SourceError
                raise SourceError("HTTP 503 (synthetic failure)")
            rows = self._rows(ds)
            rows = [r for r in rows if self._match(r, q.get("where", ""))]
            if q.get("order_by", "").endswith("desc"):
                rows.sort(key=lambda r: r["datetime"], reverse=True)
            else:
                rows.sort(key=lambda r: (r["datetime"], r.get("balancingproduct", ""), r.get("rank", 0)))
            off, lim = int(q.get("offset", 0)), int(q.get("limit", 10))
            return {"total_count": len(rows), "results": rows[off:off + lim]}
        ds = parts[-1]
        fields = [{"name": n, "type": t} for n, t in DATASETS[ds]["fields"].items() if n != self.drop_field.get(ds)]
        return {"dataset_id": ds, "fields": fields, "metas": {"default": {"title": DATASETS[ds]["title"] + " — " + LABEL}}}

    @staticmethod
    def _match(row: dict, where: str) -> bool:
        for field_, op, val in re.findall(r"(\w+)\s*(>=|<|=)\s*date'([^']+)'", where):
            t, v = parse(row.get(field_)), parse(val)
            if t is None or (op == ">=" and not t >= v) or (op == "<" and not t < v) or (op == "=" and t != v):
                return False
        return True

    def _rows(self, ds: str) -> list[dict]:
        now = self.now()
        cur, _ = quarter_hour(now)
        rows: list[dict] = []
        if ds == "ods164":
            day0 = cur.replace(hour=0, minute=0)
            t = day0
            while t < day0 + timedelta(days=2):            # current day + day-ahead
                for prod, n, base in (("aFRR", 18, 90.0), ("mFRR", 9, 60.0)):
                    cum = 0.0
                    for i in range(n):
                        vol = round(2 + 30 * _r(ds, t, prod, i), 0)
                        cum += vol
                        rows.append({"datetime": iso(t), "resolutioncode": "PT15M", "rank": i + 1,
                                     "energybidactivationorder": 1 if prod == "aFRR" else 2, "balancingproduct": prod,
                                     "energybidvolume": vol, "cumulativevolume": cum,
                                     "energybidmarginalprice": round(base - 250 * _r(ds, t, prod, i, "p"), 2),
                                     "availability": "Available"})
                    if prod == "mFRR":                       # two identical-looking bids: both must be kept
                        rows.append(dict(rows[-1], rank=n + 1))
                rows.append({"datetime": iso(t), "resolutioncode": "PT15M", "rank": 99, "energybidactivationorder": 2,
                             "balancingproduct": "mFRR", "energybidvolume": 25.0, "cumulativevolume": None,
                             "energybidmarginalprice": -200.0, "availability": "Unavailable"})
                t += QH
        elif ds == "ods160":
            last = cur - 2 * QH                                 # publication lag
            t = last - 12 * QH
            base = {"France": -1300, "Netherlands": -150, "Germany": 120, "Luxembourg": 170, "United Kingdom": 70}
            while t <= last:
                k = (t - (last - 12 * QH)) // QH
                for area, b in base.items():
                    if area == "United Kingdom" and t == last:
                        continue                                # GB published one quarter-hour later
                    v = b + 120 * (_r(ds, t, area) - 0.5)
                    if area == "Netherlands":
                        v = 180.0 if k % 2 == 0 else -150.0     # direction flips every quarter-hour
                    if area == "Luxembourg" and t == last - QH:
                        v = 0.0                                 # a reported zero
                    rows.append({"datetime": iso(t), "resolutioncode": "PT15M", "controlarea": area,
                                 "physicalflowatborder": round(v, 3)})
                t += QH
        elif ds in ("ods161", "ods169"):
            m = now.replace(second=0, microsecond=0) - timedelta(minutes=1)
            for i in range(30):
                t = m - timedelta(minutes=i)
                qh_start, _ = quarter_hour(t)
                si = round(300 * (_r(ds, t) - 0.5), 3)
                row = {"datetime": iso(t), "resolutioncode": "PT1M", "systemimbalance": si,
                       "ace": round(si * 0.2 + 40 * (_r(ds, t, "a") - 0.5), 3)}
                if ds == "ods161":
                    row.update({"quarterhour": iso(qh_start), "qualitystatus": "NotValidated",
                                "imbalanceprice": round(60 + 150 * (_r(ds, t, "p") - 0.3), 2)})
                else:
                    row.update({"qualitystatus": "Non Validated"})
                rows.append(row)
        elif ds == "ods057":
            day_end = cur.replace(hour=0, minute=0) - timedelta(seconds=10)   # published once a day
            for i in range(6):
                t = day_end - timedelta(seconds=10 * i)
                rows.append({"datetime": iso(t), "resolutioncode": "PT10S",
                             "actualfrequency": round(50 + 0.06 * (_r(ds, t) - 0.5), 3)})
        if ds in self.drop_field:
            for r in rows:
                r.pop(self.drop_field[ds], None)
        return rows
