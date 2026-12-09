"""Import: dataset (folder or the original ZIP) -> events -> claims -> analysis -> Neo4j.

    python -m crisisgraph.build                         # data/ -> Neo4j, all scenarios
    python -m crisisgraph.build --zip "C:/.../1_dataset_for_teams(1).zip"   # verify + extract the ZIP first
    python -m crisisgraph.build --only S2               # one scenario
    python -m crisisgraph.build --reset                 # delete all CrisisGraph nodes first

Writes data/processed/manifest.json (import coverage per scenario, channel and file) and
data/processed/<scenario>.events.jsonl. Nothing here contacts any outside system: the only
network connection is to the local Neo4j (127.0.0.1).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import time
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .analysis import analyse
from .config import settings
from .grid import Grid
from .ingest import find_scenarios, ingest
from .store import Store

PARSED_FOLDERS = {"teams", "jabber", "whatsapp", "email", "calls", "transcripts", "social", "eecomm", "logging",
                  "press", "forms", "notes"}
REFERENCE_FILES = {"roster_crisis_contacts.csv": "reference registry (roster), not a crisis message",
                   "README.md": "scenario description, not a crisis message"}


def verify_zip(zpath: Path, data_dir: Path) -> dict:
    """Check the archive, extract it safely if data/ is missing, and compare file hashes."""
    report = {"zip": str(zpath), "ok": False, "entries": 0, "missing": [], "different": [], "extracted": False}
    with zipfile.ZipFile(zpath) as z:
        bad = z.testzip()
        report["crc_error"] = bad
        infos = [i for i in z.infolist() if not i.is_dir()]
        report["entries"] = len(infos)
        need_extract = not data_dir.exists() or not any(data_dir.glob("SYN-*"))
        for i in infos:
            parts = i.filename.split("/")
            if any(p.startswith(".") or p == "__MACOSX" for p in parts):
                continue
            rel = "/".join(parts[1:]) if len(parts) > 1 and not parts[0].startswith("SYN") and parts[0] != "grid" else i.filename
            target = (data_dir / rel).resolve()
            if data_dir.resolve() not in target.parents:          # zip-slip guard
                raise SystemExit(f"unsafe path in archive: {i.filename}")
            blob = z.read(i)
            if need_extract:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(blob)
                report["extracted"] = True
            elif not target.exists():
                report["missing"].append(rel)
            elif hashlib.sha256(blob).digest() != hashlib.sha256(target.read_bytes()).digest():
                report["different"].append(rel)
    report["ok"] = bad is None and not report["missing"] and not report["different"]
    return report


def coverage(folder: Path, events: list[dict], warnings: list[str]) -> dict:
    """Every file accounted for: parsed (with record count), reference, or not parsed (with reason)."""
    per_file = Counter((e.get("locator") or {}).get("file") for e in events)
    files = []
    for p in sorted(folder.rglob("*")):
        if not p.is_file() or p.name.startswith("."):
            continue
        rel = p.relative_to(folder).as_posix()
        top = rel.split("/")[0]
        errs = [w for w in warnings if p.name in w or rel in w]
        if rel in REFERENCE_FILES:
            status, reason = "reference", REFERENCE_FILES[rel]
        elif top in PARSED_FOLDERS and per_file.get(rel, 0) > 0:
            status, reason = "parsed", None
        elif top in PARSED_FOLDERS:
            status, reason = "no-records", "; ".join(errs) or "file read but produced no records"
        else:
            status, reason = "not-parsed", "unknown folder / format"
        files.append({"file": rel, "channel": top, "status": status, "records": per_file.get(rel, 0),
                      "errors": errs, "reason": reason})
    by_channel = defaultdict(lambda: {"files": 0, "records": 0})
    for f in files:
        by_channel[f["channel"]]["files"] += 1
        by_channel[f["channel"]]["records"] += f["records"]
    return {"files": files, "by_channel": dict(by_channel),
            "totals": {"files": len(files), "parsed": sum(f["status"] == "parsed" for f in files),
                       "reference": sum(f["status"] == "reference" for f in files),
                       "no_records": sum(f["status"] == "no-records" for f in files),
                       "not_parsed": sum(f["status"] == "not-parsed" for f in files),
                       "records": len(events)},
            "warnings": warnings}


def scenario_meta(folder: Path, sid: str, events: list[dict], ctx) -> dict:
    readme = (folder / "README.md").read_text(encoding="utf-8", errors="replace") if (folder / "README.md").exists() else ""
    m = re.search(r"^#\s*(.+)$", readme, re.M)
    times = sorted(e["sent_at"] for e in events if e["sent_at"] and e["time_quality"] != "export")
    return {"id": sid, "folder": folder.name, "name": (m.group(1).strip() if m else folder.name),
            "date": ctx.date.isoformat(), "tz": "Europe/Brussels", "start": times[0], "end": times[-1],
            "counts": dict(Counter(e["source"] for e in events))}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, help="dataset folder (default: CRISISGRAPH_DATA or ./data)")
    ap.add_argument("--zip", type=Path, help="original dataset ZIP: verified, and extracted if data/ is empty")
    ap.add_argument("--only", help="scenario id fragment, e.g. S2")
    ap.add_argument("--reset", action="store_true", help="delete all CrisisGraph nodes before loading")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = settings()
    data = args.data or cfg.data_dir
    manifest: dict = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      "exercise": True, "scenarios": {}}
    if args.zip:
        manifest["zip"] = verify_zip(args.zip, data)
        print("ZIP check:", "OK" if manifest["zip"]["ok"] else "PROBLEMS", json.dumps(
            {k: v for k, v in manifest["zip"].items() if k in ("entries", "crc_error", "extracted")}),
            f"missing={len(manifest['zip']['missing'])} different={len(manifest['zip']['different'])}")
    grid = Grid.load(data / "grid")
    store = Store(cfg)
    info = store.ping()
    print(f"Neo4j {info.get('version')} {info.get('edition')} at {cfg.neo4j_uri}")
    store.ensure_schema()
    if args.reset:
        print("reset:", store.reset(), "nodes deleted")
    t0 = time.time()
    store.load_grid(grid)
    print(f"grid: {len(grid.stations)} sites, {len(grid.circuits)} circuits ({time.time() - t0:.1f}s)")
    cfg.processed_dir.mkdir(parents=True, exist_ok=True)
    for folder in find_scenarios(data):
        if args.only and args.only not in folder.name:
            continue
        t0 = time.time()
        evs, ctx = ingest(folder)
        events = []
        for e in evs:
            d = e.to_dict()
            d["content_hash"] = hashlib.sha256(
                f"{d['source']}|{json.dumps(d.get('locator'), sort_keys=True)}|{d['text']}".encode()).hexdigest()[:20]
            events.append(d)
        res = analyse(ctx.scenario, events, grid, ctx.roster)
        meta = scenario_meta(folder, ctx.scenario, events, ctx)
        counts = store.load_scenario(meta, events, res)
        cov = coverage(folder, events, ctx.warnings)
        with (cfg.processed_dir / f"{ctx.scenario}.events.jsonl").open("w", encoding="utf-8") as fh:
            for d in events:
                fh.write(json.dumps(d, ensure_ascii=False) + "\n")
        manifest["scenarios"][ctx.scenario] = {"meta": meta, "graph": counts, "coverage": cov,
                                               "claims": len(res["claims"]),
                                               "relations": dict(Counter(r.type for r in res["relations"])),
                                               "seconds": round(time.time() - t0, 1)}
        print(f"{ctx.scenario}: {len(events)} events -> {len(res['claims'])} claims, "
              f"{dict(Counter(r.type for r in res['relations']))}, {len(res['incidents'])} incidents; "
              f"files {cov['totals']}; graph {counts} ({time.time() - t0:.1f}s)")
    (cfg.processed_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False),
                                                     encoding="utf-8")
    store.close()
    print(f"wrote {cfg.processed_dir / 'manifest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
