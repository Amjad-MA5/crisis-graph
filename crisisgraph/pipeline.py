"""One scenario folder -> graph. Shared by the batch import (build.py) and live mode (live.py)."""
from __future__ import annotations

import hashlib
import json
import time
from collections import Counter
from pathlib import Path

from .analysis import analyse
from .grid import Grid
from .ingest import ingest
from .store import Store


def event_dicts(evs) -> list[dict]:
    out = []
    for e in evs:
        d = e.to_dict()
        d["content_hash"] = hashlib.sha256(
            f"{d['source']}|{json.dumps(d.get('locator'), sort_keys=True)}|{d['text']}".encode()).hexdigest()[:20]
        out.append(d)
    return out


def run_scenario(folder: Path, grid: Grid, store: Store, ai=None, meta_extra: dict | None = None,
                 date: str | None = None, utc_offset: str | None = None, processed_dir: Path | None = None,
                 progress=None) -> dict:
    """Ingest a folder, analyse it (rules + optional AI), load it into Neo4j. Idempotent."""
    from .build import coverage, scenario_meta
    t0 = time.time()
    evs, ctx = ingest(folder, date=date, utc_offset=utc_offset)
    events = event_dicts(evs)
    if not events:
        return {"scenario": ctx.scenario, "events": 0, "skipped": "no messages yet"}
    res = analyse(ctx.scenario, events, grid, ctx.roster, ai=ai, progress=progress)
    meta = scenario_meta(folder, ctx.scenario, events, ctx)
    meta.update(meta_extra or {})
    counts = store.load_scenario(meta, events, res)
    cov = coverage(folder, events, ctx.warnings)
    if processed_dir:
        processed_dir.mkdir(parents=True, exist_ok=True)
        with (processed_dir / f"{ctx.scenario}.events.jsonl").open("w", encoding="utf-8") as fh:
            for d in events:
                fh.write(json.dumps(d, ensure_ascii=False) + "\n")
    return {"scenario": ctx.scenario, "meta": meta, "graph": counts, "coverage": cov, "claims": len(res["claims"]),
            "relations": dict(Counter(r.type for r in res["relations"])), "incidents": len(res["incidents"]),
            "ai": res.get("ai"), "events": len(events), "seconds": round(time.time() - t0, 1)}
