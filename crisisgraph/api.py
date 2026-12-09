"""HTTP API (FastAPI) + the built web app. Read-only: there is no endpoint that sends,
approves, assigns or controls anything.

    python -m crisisgraph.api            # http://127.0.0.1:8000
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .brief import ask as ask_q
from .brief import handover as handover_md
from .config import ROOT, settings
from .grid import Grid
from .llm import provider
from .service import Service, local

cfg = settings()
app = FastAPI(title="Crisis Graph (EXERCISE)", version="0.2",
              description="Read-only crisis intelligence demonstrator on synthetic exercise data.")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["GET", "POST"], allow_headers=["*"])
_svc: Service | None = None
_grid: Grid | None = None
_llm = None


_svc_stamp: float | None = None


def svc() -> Service:
    """One Service per import: a new import (manifest.json changes) drops all cached snapshots."""
    global _svc, _svc_stamp
    p = cfg.processed_dir / "manifest.json"
    stamp = p.stat().st_mtime if p.exists() else None
    if _svc is None or stamp != _svc_stamp:
        if _svc is not None:
            _svc.store.close()
        _svc, _svc_stamp = Service(), stamp
    return _svc


def grid() -> Grid:
    global _grid
    if _grid is None:
        _grid = Grid.load(cfg.data_dir / "grid")
    return _grid


def llm():
    global _llm
    if _llm is None:
        _llm = provider(cfg)
    return _llm


@lru_cache(maxsize=1)
def geojson() -> dict:
    return json.loads((cfg.data_dir / "grid" / "Belgium_synthetic_named.geo.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def line_geoms() -> dict[str, Any]:
    out = {}
    for f in geojson()["features"]:
        cid = f["properties"].get("circuit_id")
        if cid and f["geometry"]["type"] != "Point":
            out.setdefault(cid, f["geometry"])
    return out


def asof_ms(sid: str, as_of: str | None) -> int:
    s = svc().scenario(sid)
    if as_of is None or as_of == "":
        return s["end_t"]
    if as_of.isdigit():
        return int(as_of)
    try:
        dt = datetime.fromisoformat(as_of)
    except ValueError:
        raise HTTPException(400, "as_of must be epoch ms or ISO 8601")
    if dt.tzinfo is None:
        from zoneinfo import ZoneInfo
        dt = dt.replace(tzinfo=ZoneInfo("Europe/Brussels"))
    return int(dt.timestamp() * 1000)


def scen(sid: str) -> str:
    try:
        svc().scenario(sid)
    except KeyError:
        raise HTTPException(404, f"unknown scenario {sid}")
    return sid


# ----------------------------------------------------------------------------- endpoints

@app.get("/api/health")
def health():
    t0 = time.time()
    try:
        info = svc().store.ping()
        n = len(svc().scenarios())
        return {"ok": True, "neo4j": info, "scenarios": n, "llm": llm().name, "exercise": True,
                "ms": round((time.time() - t0) * 1000)}
    except Exception as exc:
        return JSONResponse({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, status_code=503)


@app.get("/api/scenarios")
def scenarios():
    return [{k: s[k] for k in ("id", "name", "folder", "date", "start", "end", "start_t", "end_t", "counts")}
            for s in svc().scenarios()]


@app.get("/api/scenarios/{sid}/replay")
def replay(sid: str):
    s = svc().scenario(scen(sid))
    rows = svc().store.timeline(sid)
    bins: dict[int, int] = {}
    for r in rows:
        if r["t"] is None:
            continue
        b = (r["t"] - s["start_t"]) // (5 * 60000)
        bins[b] = bins.get(b, 0) + 1
    marks = []
    for r in svc().store.relations(sid, s["end_t"]):
        if r["type"] in ("CONFLICTS_WITH",) or (r["type"] == "SUPERSEDES" and "correction" in (r["reason"] or "")):
            marks.append({"t": r["t"], "type": r["type"]})
    return {"start_t": s["start_t"], "end_t": s["end_t"], "start": s["start"], "end": s["end"],
            "histogram": [{"t": s["start_t"] + b * 5 * 60000, "n": n} for b, n in sorted(bins.items())],
            "marks": marks}


@app.get("/api/scenarios/{sid}/overview")
def overview(sid: str, as_of: str | None = None):
    return svc().overview(scen(sid), asof_ms(sid, as_of))


@app.get("/api/scenarios/{sid}/incidents")
def incidents(sid: str, as_of: str | None = None, level: str | None = None):
    out = svc().incidents(scen(sid), asof_ms(sid, as_of))
    return [i for i in out if not level or i["level"] == level]


@app.get("/api/scenarios/{sid}/incidents/{iid:path}")
def incident(sid: str, iid: str, as_of: str | None = None):
    r = svc().incident(scen(sid), iid, asof_ms(sid, as_of))
    if not r:
        raise HTTPException(404, "incident not known at this time")
    return r


@app.get("/api/scenarios/{sid}/facts")
def facts(sid: str, as_of: str | None = None):
    return svc().facts(scen(sid), asof_ms(sid, as_of))


@app.get("/api/scenarios/{sid}/conflicts")
def conflicts(sid: str, as_of: str | None = None):
    return svc().conflicts(scen(sid), asof_ms(sid, as_of))


@app.get("/api/scenarios/{sid}/teams")
def teams(sid: str, as_of: str | None = None):
    return svc().teams(scen(sid), asof_ms(sid, as_of))


@app.get("/api/scenarios/{sid}/actions")
def actions(sid: str, as_of: str | None = None):
    return svc().actions(scen(sid), asof_ms(sid, as_of))


@app.get("/api/scenarios/{sid}/reporting")
def reporting(sid: str, as_of: str | None = None):
    return svc().reporting(scen(sid), asof_ms(sid, as_of))


@app.get("/api/scenarios/{sid}/handover")
def handover(sid: str, as_of: str | None = None, since: str | None = None, lang: str = "en",
             fmt: str = Query("json", pattern="^(json|md)$")):
    a = asof_ms(scen(sid), as_of)
    r = handover_md(svc(), sid, a, asof_ms(sid, since) if since else None, lang)
    if fmt == "md":
        return PlainTextResponse(r["markdown"], media_type="text/markdown; charset=utf-8")
    return r


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    as_of: str | None = None
    lang: str | None = None


@app.post("/api/scenarios/{sid}/ask")
def ask(sid: str, body: AskIn):
    a = asof_ms(scen(sid), body.as_of)
    l = llm()
    return ask_q(svc(), grid(), sid, a, body.question, body.lang, l if l.name != "rules" else None)


@app.get("/api/scenarios/{sid}/evidence/{eid:path}")
def evidence(sid: str, eid: str, as_of: str | None = None):
    r = svc().evidence(scen(sid), eid, asof_ms(sid, as_of))
    if not r:
        raise HTTPException(404, "no such evidence at this time (it may be in the future of the replay clock)")
    return r


@app.get("/api/scenarios/{sid}/search")
def search(sid: str, q: str, as_of: str | None = None):
    return svc().search(scen(sid), asof_ms(sid, as_of), q)


@app.get("/api/scenarios/{sid}/map")
def map_overlay(sid: str, as_of: str | None = None):
    return svc().map_overlay(scen(sid), asof_ms(sid, as_of), line_geoms())


@app.get("/api/scenarios/{sid}/assets/{subject:path}")
def asset(sid: str, subject: str, as_of: str | None = None):
    return svc().asset(scen(sid), subject, asof_ms(sid, as_of))


@app.get("/api/scenarios/{sid}/situation")
def situation(sid: str, as_of: str | None = None):
    """One-screen, plain-language view (key facts, what needs attention, what changed)."""
    from .simple import situation as sit
    return sit(svc(), scen(sid), asof_ms(sid, as_of))


@app.get("/api/scenarios/{sid}/why")
def why(sid: str, key: str, as_of: str | None = None):
    from .simple import why as w
    r = w(svc(), scen(sid), asof_ms(sid, as_of), key)
    if not r:
        raise HTTPException(404, "no such fact at this time")
    return r


@app.get("/api/scenarios/{sid}/quality")
def quality(sid: str, as_of: str | None = None):
    return svc().quality(scen(sid), asof_ms(sid, as_of))


@app.get("/api/coverage")
def coverage():
    p = cfg.processed_dir / "manifest.json"
    if not p.exists():
        raise HTTPException(404, "run the import first: python -m crisisgraph.build")
    return json.loads(p.read_text(encoding="utf-8"))


@app.get("/api/verification")
def verification():
    p = cfg.processed_dir / "verification.json"
    if not p.exists():
        raise HTTPException(404, "run: python -m crisisgraph.verify")
    return json.loads(p.read_text(encoding="utf-8"))


@app.get("/api/grid/network.geojson")
def network():
    """The synthetic grid, slimmed to what the map draws (no real infrastructure)."""
    feats = []
    for f in geojson()["features"]:
        p = f["properties"]
        if f["geometry"]["type"] == "Point":
            props = {"site_id": p.get("site_id"), "name": p.get("station"), "kv": p.get("kv")}
        else:
            props = {"circuit_id": p.get("circuit_id"), "kv": p.get("kv"), "kind": p.get("kind")}
        feats.append({"type": "Feature", "geometry": f["geometry"], "properties": props})
    return {"type": "FeatureCollection", "features": feats}


# ----------------------------------------------------------------------------- web app
DIST = ROOT / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = DIST / path
        if path and f.is_file():
            return FileResponse(f)
        return FileResponse(DIST / "index.html")


def main() -> None:
    import uvicorn
    uvicorn.run("crisisgraph.api:app", host="127.0.0.1", port=8000, log_level="info")


if __name__ == "__main__":
    main()
