"""HTTP API (FastAPI) + the built web app. Read-only: there is no endpoint that sends,
approves, assigns or controls anything.

    python -m crisisgraph.api            # http://127.0.0.1:8000
"""
from __future__ import annotations

import json
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import datetime
from functools import lru_cache
from typing import Any, Literal
from urllib.parse import quote
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .ask import ask as ask_q
from .config import ROOT, settings
from .grid import Grid
from .handover import handover as handover_md
from .llm import provider
from .service import Service

cfg = settings()
_live = None
_public = None
_energy = None


@asynccontextmanager
async def lifespan(_app):
    """Start the live-incident watcher with the server (it only reads local folders)."""
    global _live, _public, _energy
    from .live import LiveManager
    from .store import Store
    cfg.live_dir.mkdir(parents=True, exist_ok=True)
    _live = LiveManager(cfg, Store(cfg), grid(), llm())
    _live.start()
    try:                                     # public grid & market context (opt-in, separate clock)
        from .public.context import PublicContext
        _public = PublicContext(cfg, Store(cfg))
        _public.start()
    except Exception as exc:                 # the exercise must keep working whatever happens here
        _public = None
        print("public context disabled:", exc)
    try:                                     # energy outlook: weather, neighbours, "what if" (public data only)
        from .public.energy import EnergyOutlook
        _energy = EnergyOutlook(cfg.public_mode, cfg.processed_dir / "energy_cache.json", Store(cfg) if _public else None)
        _energy.start()
    except Exception as exc:
        _energy = None
        print("energy outlook disabled:", exc)
    yield
    if _energy:
        _energy.stop()
    _live.stop()
    if _public:
        _public.stop()


app = FastAPI(title="Crisis Graph (EXERCISE)", version="0.3", lifespan=lifespan,
              description="Crisis intelligence demonstrator on synthetic exercise data. Informational: it never "
                          "sends messages or takes decisions; experts can add notes, verifications and corrections.")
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
    except ValueError as err:
        raise HTTPException(400, "as_of must be epoch ms or ISO 8601") from err
    if dt.tzinfo is None:
        from zoneinfo import ZoneInfo
        dt = dt.replace(tzinfo=ZoneInfo("Europe/Brussels"))
    return int(dt.timestamp() * 1000)


def scen(sid: str) -> str:
    try:
        svc().scenario(sid)
    except KeyError as err:
        raise HTTPException(404, f"unknown scenario {sid}") from err
    return sid


# ----------------------------------------------------------------------------- endpoints

@app.get("/api/health")
def health():
    t0 = time.time()
    try:
        info = svc().store.ping()
        n = len(svc().scenarios())
        live = {k: {kk: v.get(kk) for kk in ("state", "events", "last_ingest", "error")}
                for k, v in (_live.status.items() if _live else []) if not k.startswith("_")}
        return {"ok": True, "neo4j": info, "scenarios": n, "llm": llm().name, "ai": llm().info(),
                "live": live, "exercise": True, "ms": round((time.time() - t0) * 1000)}
    except Exception as exc:
        return JSONResponse({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, status_code=503)


@app.get("/api/scenarios")
def scenarios():
    return [{k: s.get(k) for k in ("id", "name", "folder", "date", "start", "end", "start_t", "end_t", "counts",
                                   "mode", "last_ingest")} for s in svc().scenarios()]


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
def handover(sid: str, as_of: str | None = None, since: str | None = None, lang: str = "en", public: bool = False):
    a = asof_ms(scen(sid), as_of)
    r = handover_md(svc(), sid, a, asof_ms(sid, since) if since else None, lang,
                    public=(_public.read() if public and _public else None), ai=llm())
    return keep(sid, r)


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    as_of: str | None = None
    lang: str | None = None


@app.post("/api/scenarios/{sid}/ask")
def ask(sid: str, body: AskIn):
    a = asof_ms(scen(sid), body.as_of)
    ai = llm()
    return ask_q(svc(), grid(), sid, a, body.question, body.lang, ai if ai.name != "rules" else None)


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
    from .situation import situation as sit
    return sit(svc(), scen(sid), asof_ms(sid, as_of))


@app.get("/api/scenarios/{sid}/why")
def why(sid: str, key: str, as_of: str | None = None):
    from .situation import why as w
    r = w(svc(), scen(sid), asof_ms(sid, as_of), key)
    if not r:
        raise HTTPException(404, "no such fact at this time")
    return r


@app.get("/api/scenarios/{sid}/report")
def report(sid: str, as_of: str | None = None, since: str | None = None, lang: str = "en", public: bool = False):
    """One-page management report (AI-drafted summary when an AI provider is configured)."""
    from .report import management_report
    a = asof_ms(scen(sid), as_of)
    r = management_report(svc(), sid, a, lang, asof_ms(sid, since) if since else None, llm(),
                          public=(_public.read() if public and _public else None))
    return keep(sid, r)


_kept: OrderedDict[str, dict] = OrderedDict()      # the last reports shown, so the PDF has exactly the text on screen


def keep(sid: str, r: dict) -> dict:
    r["id"] = uuid4().hex
    r["filename"] = r["markdown"].split("\n", 1)[0][2:].partition(" — ")[0]
    try:
        from .pdf import filename
        r["filename"] = filename(r["filename"], svc().scenario(sid)["folder"] or sid, r["as_of"])
    except ImportError:                            # reportlab not installed: the report still shows, only the PDF does not work
        pass
    _kept[r["id"]] = r
    while len(_kept) > 50:
        _kept.popitem(last=False)
    return r


@app.get("/api/reports/{rid}/pdf")
def report_pdf(rid: str, view: bool = False):
    """A report that was just shown, as a PDF (view=true opens it in the browser instead of downloading)."""
    r = _kept.get(rid)
    if r is None:
        raise HTTPException(404, "this report is no longer available; open it again")
    try:
        from .pdf import render
    except ImportError as err:
        raise HTTPException(501, "PDF support is missing: pip install -r requirements.txt") from err
    name = quote(r["filename"])
    return Response(render(r), media_type="application/pdf",
                    headers={"Content-Disposition": f"{'inline' if view else 'attachment'}; filename*=UTF-8''{name}"})


class AnnIn(BaseModel):
    key: str = Field(min_length=1, max_length=300)
    kind: Literal["verify", "doubt", "correct", "handled", "withdraw"]
    author: str = Field(min_length=1, max_length=80)
    role: str | None = Field(None, max_length=80)
    note: str | None = Field(None, max_length=500)
    value: str | None = Field(None, max_length=80)
    item: str | None = Field(None, max_length=200)
    target: str | None = Field(None, max_length=40)
    as_of: str | None = None


@app.post("/api/scenarios/{sid}/annotations")
def annotate(sid: str, body: AnnIn):
    """Expert input (append-only audit trail). Changes nothing at the sources and sends nothing."""
    from .experts import new_record
    from .wording import sv
    s = svc().scenario(scen(sid))
    live = s.get("mode") == "live"
    a = asof_ms(sid, body.as_of)
    t = max(a, int(time.time() * 1000)) if live else a
    value = body.value
    if body.kind == "withdraw":
        if not any(x["id"] == body.target for x in svc().store.annotations(sid)):
            raise HTTPException(404, "nothing to withdraw")
    else:
        snap = svc().snapshot(sid, a)
        f = snap["facts"].get(body.key)
        if body.key != "assets" and (not f or not f.get("current")):
            raise HTTPException(404, "no such fact at this time")
        if body.kind == "correct" and not (value or "").strip():
            raise HTTPException(400, "a correction needs a value")
        if body.kind == "verify" and f:
            value = sv(snap["claims"][f["current"]["claim"]])
    rec = new_record(body.key, body.kind, body.author, body.role, body.note, value, t, body.item, body.target)
    svc().store.add_annotation(sid, rec)
    return rec


@app.get("/api/scenarios/{sid}/annotations")
def annotations(sid: str, as_of: str | None = None):
    from .experts import label
    rows = svc().store.annotations(scen(sid), asof_ms(sid, as_of) if as_of else None)
    return [dict(r, label=label(r)) for r in rows]


# ----------------------------------------------------------------------------- live incidents
def _token(x_ingest_token: str | None):
    if not cfg.ingest_token:
        raise HTTPException(503, "live ingest is disabled: set CRISISGRAPH_INGEST_TOKEN in .env")
    if x_ingest_token != cfg.ingest_token:
        raise HTTPException(403, "wrong or missing X-Ingest-Token")


class LiveMsg(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    sent_at: str = Field(min_length=10, max_length=40)
    source: str = Field("teams", max_length=20)
    channel: str | None = Field(None, max_length=120)
    author: str | None = Field(None, max_length=120)
    recipients: list[str] = Field(default_factory=list, max_length=200)
    reach: str | None = Field(None, max_length=20)
    title: str | None = Field(None, max_length=300)
    lang: str | None = Field(None, max_length=5)
    id: str | None = Field(None, max_length=120)
    kind: str | None = Field(None, max_length=20)
    origin: str | None = Field(None, max_length=300)
    fields: dict | None = None


class LiveIncident(BaseModel):
    id: str = Field(min_length=3, max_length=60, pattern=r"^[A-Za-z0-9-]+$")
    name: str = Field(min_length=1, max_length=120)
    date: str | None = None
    utc_offset: str = "+01:00"


@app.get("/api/live")
def live_status():
    return {"dir": str(cfg.live_dir), "ingest_enabled": bool(cfg.ingest_token), "poll_s": cfg.live_poll_s,
            "incidents": {k: v for k, v in (_live.status.items() if _live else []) if not k.startswith("_")}}


@app.post("/api/live")
def live_create(body: LiveIncident, x_ingest_token: str | None = Header(None)):
    _token(x_ingest_token)
    from .live import create_incident
    folder = create_incident(cfg.live_dir, body.id, body.name, body.date, body.utc_offset)
    _live and _live.poke()
    return {"created": body.id, "folder": str(folder)}


@app.post("/api/live/{iid}/messages")
def live_messages(iid: str, body: list[LiveMsg] | LiveMsg, x_ingest_token: str | None = Header(None)):
    """Push messages into a live incident (connectors, scripts). They appear on screen within seconds."""
    _token(x_ingest_token)
    from .live import append_messages
    folder = cfg.live_dir / iid
    if not (folder / "incident.json").exists():
        raise HTTPException(404, "unknown live incident; create it first")
    msgs = body if isinstance(body, list) else [body]
    for m in msgs:
        try:
            datetime.fromisoformat(m.sent_at)
        except ValueError as err:
            raise HTTPException(400, f"sent_at must be ISO 8601: {m.sent_at!r}") from err
    n = append_messages(folder, [m.model_dump(exclude_none=True) for m in msgs])
    _live and _live.poke()
    return {"accepted": n}


@app.get("/api/scenarios/{sid}/context")
def exercise_ctx(sid: str, as_of: str | None = None):
    """Grid & market context as the exercise sources established it by the replay cutoff."""
    from .exercise_context import exercise_context
    return exercise_context(svc(), scen(sid), asof_ms(sid, as_of))


@app.get("/api/public/context")
def public_ctx():
    """Public grid & market context (Elia Open Data or synthetic fixtures), on the real wall clock.
    Read-only: served from the :CGPublic cache; the browser never calls Elia directly."""
    if _public is None:
        return {"mode": "off", "sources": {}, "error": "public context not running"}
    return _public.read()


@app.get("/api/energy")
def energy():
    """Weather, the week ahead and help from neighbouring countries. Public data, separate from the exercise."""
    from .public.energy import EnergyOutlook
    e = _energy or EnergyOutlook("off", cfg.processed_dir / "energy_cache.json")
    return e.read()


@app.get("/api/energy/stress")
def energy_stress(off: str = "", without: str = "", need: float | None = Query(None, ge=1000, le=30000)):
    """What if: which sources are gone (wind,solar,nuclear,gas,storage,other), which neighbours cannot help (FR,NL,DE,GB,LU)."""
    from .public.energy import reference, stress
    pick = lambda x: {v.strip() for v in x.split(",") if v.strip()}
    return stress(_energy.ref if _energy else reference(), pick(off), pick(without), need)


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
    import os

    import uvicorn
    uvicorn.run("crisisgraph.api:app", host=os.environ.get("CRISISGRAPH_HOST", "127.0.0.1"),
                port=int(os.environ.get("CRISISGRAPH_PORT", "8000")), log_level="info")


if __name__ == "__main__":
    main()
