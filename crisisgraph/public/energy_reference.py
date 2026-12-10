"""One year of Elia Open Data boiled down to a few dated facts (data/reference/energy_reference.json).

    python -m crisisgraph.public.energy_reference            # last 12 months, about 2 minutes

Used by the energy outlook, so its "what if" answers rest on what really happened (highest demand, most
power ever imported, lowest wind and sun...) and keep working offline. Public data only.
"""
from __future__ import annotations

import csv
import io
import json
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .elia import BASE, CREDIT, LICENCE_URL

OUT = Path(__file__).resolve().parents[2] / "data" / "reference" / "energy_reference.json"
AREAS = {"France": "FR", "Netherlands": "NL", "Germany": "DE", "Luxembourg": "LU", "UnitedKingdom": "GB"}
# groups shown on screen -> Elia's fuel types
GROUPS = {"wind": ("Wind Offshore", "Wind Onshore"), "solar": ("Solar",), "nuclear": ("Nuclear",), "gas": ("Fossil Gas",),
          "storage": ("Hydro Pumped Storage", "Energy Storage"),
          "other": ("Biomass", "Waste", "Fossil Oil", "Other", "Hydro Run-of-river and poundage")}


def _export(ds: str, select: str, where: str) -> list[dict]:
    url = f"{BASE}/{ds}/exports/csv?" + urllib.parse.urlencode({"select": select, "where": where, "delimiter": ";"})
    req = urllib.request.Request(url, headers={"User-Agent": "crisis-graph-demo/0.3"})
    with urllib.request.urlopen(req, timeout=600) as r:                           # noqa: S310 (fixed https host)
        return list(csv.DictReader(io.StringIO(r.read().decode("utf-8-sig")), delimiter=";"))


def build(since: datetime) -> dict:
    w = f"datetime >= date'{since:%Y-%m-%d}'"
    gen: dict[str, dict[str, float]] = defaultdict(dict)
    for r in _export("ods201", "datetime,fueltypeentsoe,generatedpower", w):
        if r["generatedpower"]:
            gen[r["datetime"]][r["fueltypeentsoe"]] = float(r["generatedpower"])
    flow: dict[str, dict[str, float]] = defaultdict(dict)
    for r in _export("ods026", "datetime,controlarea,physicalflowatborder", w):
        if r["physicalflowatborder"] and r["controlarea"] in AREAS:
            flow[r["datetime"]][AREAS[r["controlarea"]]] = float(r["physicalflowatborder"])   # + = Belgium exports
    load = {r["datetime"]: float(r["totalload"]) for r in _export("ods001", "datetime,totalload", w) if r["totalload"]}
    grp = {t: {g: sum(v.get(f, 0.0) for f in fs) for g, fs in GROUPS.items()} for t, v in gen.items()
           if all(k in v for k in ("Wind Offshore", "Wind Onshore", "Solar", "Nuclear", "Fossil Gas"))}
    net = {t: -sum(v.values()) for t, v in flow.items() if len(v) == len(AREAS)}
    vals = sorted(net.values())
    ren = {t: v["wind"] + v["solar"] for t, v in grp.items()}
    both = [t for t in grp if t in load]
    hard = max(both, key=lambda t: load[t] - ren[t])
    calm = min(both, key=lambda t: ren[t] + grp[t]["nuclear"])
    top = max(net, key=net.get)
    peak = max(load, key=load.get)
    run = best = 0
    best_end = None
    for t in sorted(grp):
        run = run + 1 if ren[t] < 700 else 0
        if run > best:
            best, best_end = run, t
    r0 = lambda x: int(round(x))
    return {
        "from": f"{since:%Y-%m-%d}", "to": max(load)[:10], "credit": CREDIT, "licence_url": LICENCE_URL,
        "datasets": {"generation": "ods201", "flows": "ods026", "demand": "ods001"},
        "peak_demand": {"mw": r0(load[peak]), "at": peak},
        "sources": {g: {"best": r0(max(v[g] for v in grp.values())), "average": r0(sum(v[g] for v in grp.values()) / len(grp)),
                        "lowest": r0(max(0.0, min(v[g] for v in grp.values())))} for g in GROUPS},
        "imports": {"record": r0(net[top]), "record_at": top, "usual": r0(vals[len(vals) // 2]), "often": r0(vals[int(len(vals) * .95)]),
                    "at_record": {c: r0(-x) for c, x in flow[top].items()},
                    "best_by_border": {c: r0(max(-v.get(c, 0.0) for v in flow.values())) for c in AREAS.values()}},
        "hardest": {"at": hard, "demand": r0(load[hard]), "wind_sun": r0(ren[hard]), "imports": r0(net.get(hard, 0)),
                    **{g: r0(grp[hard][g]) for g in ("nuclear", "gas")}},
        "calmest": {"at": calm, "wind_sun": r0(ren[calm]), "nuclear": r0(grp[calm]["nuclear"]), "demand": r0(load[calm]),
                    "imports": r0(net.get(calm, 0))},
        "longest_calm": {"hours": best / 4, "ended": best_end, "below_mw": 700},
        "nuclear_zero_hours": r0(sum(1 for v in grp.values() if v["nuclear"] < 5) / 4),
    }


if __name__ == "__main__":
    ref = build(datetime.now(timezone.utc) - timedelta(days=365))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(ref, indent=1), encoding="utf-8")
    json.dump(ref, sys.stdout, indent=1)
