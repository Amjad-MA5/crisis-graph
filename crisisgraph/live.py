"""Live incidents: a watched folder per incident, refreshed into the graph within seconds.

Layout (CRISISGRAPH_LIVE, default ./live):
    live/<INCIDENT-ID>/incident.json        {"id", "name", "date": "YYYY-MM-DD", "utc_offset": "+01:00"}
    live/<INCIDENT-ID>/roster*.csv          who is who (same format as the exercise rosters)
    live/<INCIDENT-ID>/teams|whatsapp|email|calls|...   exports dropped in by people or connectors
    live/<INCIDENT-ID>/api/*.jsonl          messages pushed through POST /api/live/<id>/messages

The API process runs a LiveManager thread: every few seconds it fingerprints each incident folder
and, when something changed, re-runs the pipeline (rules + AI, cached) and reloads that incident.
Expert input survives reloads. Nothing is ever sent out.

CLI:
    python -m crisisgraph.live new LIVE-2027-001 --name "Storm, north"          # create an empty incident
    python -m crisisgraph.live simulate --scenario SYN-2027-S2 --speed 30        # replay a scenario as if live
    python -m crisisgraph.live status
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import settings

_file_locks: dict[str, threading.Lock] = {}


def incident_dirs(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir() and (p / "incident.json").exists())


def fingerprint(folder: Path) -> str:
    parts = []
    for p in sorted(folder.rglob("*")):
        if p.is_file():
            st = p.stat()
            parts.append(f"{p.relative_to(folder).as_posix()}:{st.st_size}:{st.st_mtime_ns}")
    return "|".join(parts)


def create_incident(root: Path, iid: str, name: str, date: str | None = None, utc_offset: str = "+01:00",
                    roster: Path | None = None) -> Path:
    if not iid or any(c in iid for c in "/\\.:") or len(iid) > 60:
        raise ValueError("incident id: letters, digits and dashes only")
    folder = root / iid
    (folder / "api").mkdir(parents=True, exist_ok=True)
    meta = {"id": iid, "name": name, "date": date or datetime.now().date().isoformat(), "utc_offset": utc_offset,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (folder / "incident.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    if roster and roster.exists():
        shutil.copy(roster, folder / "roster_crisis_contacts.csv")
    return folder


def append_messages(folder: Path, records: list[dict], file: str = "messages.jsonl") -> int:
    lock = _file_locks.setdefault(str(folder), threading.Lock())
    with lock:
        (folder / "api").mkdir(parents=True, exist_ok=True)
        with (folder / "api" / file).open("a", encoding="utf-8") as fh:
            for r in records:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return len(records)


class LiveManager:
    """Background refresher used by the API process."""

    def __init__(self, cfg, store, grid, ai, on_update=None):
        self.cfg, self.store, self.grid, self.ai = cfg, store, grid, ai
        self.on_update = on_update
        self.prints: dict[str, str] = {}
        self.status: dict[str, dict] = {}
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="crisisgraph-live", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def poke(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.refresh()
            except Exception as exc:  # keep the watcher alive
                self.status["_manager"] = {"error": f"{type(exc).__name__}: {exc}"}
            self._wake.wait(self.cfg.live_poll_s)
            self._wake.clear()

    def refresh(self) -> list[str]:
        from .pipeline import run_scenario
        changed = []
        for folder in incident_dirs(self.cfg.live_dir):
            fp = fingerprint(folder)
            iid = folder.name
            if self.prints.get(iid) == fp:
                continue
            meta = json.loads((folder / "incident.json").read_text(encoding="utf-8"))
            st = self.status.setdefault(iid, {"id": meta.get("id", iid), "name": meta.get("name", iid)})
            st.update({"state": "updating", "since": datetime.now(timezone.utc).isoformat(timespec="seconds")})
            t0 = time.time()
            try:
                r = run_scenario(folder, self.grid, self.store, ai=self.ai,
                                 meta_extra={"mode": "live", "name": meta.get("name", iid),
                                             "last_ingest": datetime.now(timezone.utc).isoformat(timespec="seconds")},
                                 processed_dir=self.cfg.processed_dir)
                st.update({"state": "ok" if r.get("events") else "waiting for messages", "events": r.get("events", 0),
                           "claims": r.get("claims", 0), "seconds": round(time.time() - t0, 1), "error": None,
                           "warnings": (r.get("coverage") or {}).get("warnings", [])[-5:],
                           "last_ingest": datetime.now(timezone.utc).isoformat(timespec="seconds")})
                if r.get("events"):
                    self._record(r)
                changed.append(iid)
            except Exception as exc:
                st.update({"state": "error", "error": f"{type(exc).__name__}: {exc}",
                           "trace": traceback.format_exc()[-800:]})
            self.prints[iid] = fp
        if changed and self.on_update:
            self.on_update(changed)
        return changed

    def _record(self, r: dict) -> None:
        """Keep the import manifest current (it also tells the API to drop cached views)."""
        mp = self.cfg.processed_dir / "manifest.json"
        lock = _file_locks.setdefault(str(mp), threading.Lock())
        with lock:
            m = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {"scenarios": {}}
            m.setdefault("scenarios", {})[r["scenario"]] = {k: r.get(k) for k in ("meta", "graph", "coverage", "claims",
                                                                                 "relations", "ai", "seconds")}
            mp.write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")


# --------------------------------------------------------------------------- simulator

def to_record(e: dict, shift: timedelta) -> dict:
    when = datetime.fromisoformat(e["sent_at"]) + shift
    a = e.get("author") or {}
    return {"id": e["id"].replace("/", "-"), "source": e["source"], "kind": e["kind"], "channel": e["channel"],
            "sent_at": when.isoformat(timespec="seconds"), "author": a.get("raw") or a.get("person"),
            "recipients": [r.get("raw") for r in e.get("recipients") or [] if r.get("raw")],
            "reach": (e.get("recipients") or [{}])[0].get("reach") if e.get("recipients") else None,
            "text": e["text"], "title": e.get("title"), "lang": e.get("lang"),
            "origin": (e.get("locator") or {}).get("file"), "fields": {k: v for k, v in (e.get("fields") or {}).items()
                                                                     if k in ("status", "who", "status_time", "official",
                                                                              "account", "duplicate_of")}}


def simulate(scenario: str, iid: str, speed: float, now: bool, via: str, limit: int | None = None) -> None:
    cfg = settings()
    src = cfg.processed_dir / f"{scenario}.events.jsonl"
    if not src.exists():
        raise SystemExit(f"{src} not found: run python -m crisisgraph.build first")
    events = [json.loads(line) for line in src.open(encoding="utf-8")]
    events = [e for e in events if e.get("sent_at") and e.get("time_quality") != "export"]
    events.sort(key=lambda e: e["sent_at"])
    first = datetime.fromisoformat(events[0]["sent_at"])
    shift = (datetime.now(first.tzinfo) - first) if now else timedelta(0)
    shift = timedelta(minutes=int(shift.total_seconds() // 60))
    folder_src = next((p for p in cfg.data_dir.iterdir() if p.name.startswith(scenario)), None)
    roster = next(folder_src.glob("roster*.csv"), None) if folder_src else None
    folder = cfg.live_dir / iid
    if folder.exists():
        shutil.rmtree(folder)
    create_incident(cfg.live_dir, iid, f"Live replay of {scenario}", (first + shift).date().isoformat(),
                    first.isoformat()[19:] or "+01:00", roster)
    print(f"live incident {iid} in {folder}; {len(events)} messages at {speed}x"
          f"{' (times shifted to now)' if now else ''}; via {via}")
    prev = first
    sent = 0
    for e in events[:limit]:
        t = datetime.fromisoformat(e["sent_at"])
        wait = (t - prev).total_seconds() / max(speed, 0.1)
        if wait > 0:
            time.sleep(min(wait, 15))
        prev = t
        rec = to_record(e, shift)
        if via == "http":
            import urllib.request
            req = urllib.request.Request(f"http://127.0.0.1:8000/api/live/{iid}/messages", method="POST",
                                         data=json.dumps([rec]).encode(),
                                         headers={"Content-Type": "application/json",
                                                  "X-Ingest-Token": cfg.ingest_token})
            urllib.request.urlopen(req, timeout=30).read()
        else:
            append_messages(folder, [rec])
        sent += 1
        print(f"  {sent:4d} {rec['sent_at'][11:16]} {rec['source']:10s} {(rec['text'] or '')[:70]!r}", flush=True)
    print("done")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new", help="create an empty live incident folder")
    n.add_argument("id")
    n.add_argument("--name", default="Live incident")
    n.add_argument("--date")
    n.add_argument("--utc-offset", default="+01:00")
    n.add_argument("--roster", type=Path)
    s = sub.add_parser("simulate", help="replay an exercise scenario into a live incident, as if it happened now")
    s.add_argument("--scenario", default="SYN-2027-S2")
    s.add_argument("--id", default="LIVE-DEMO")
    s.add_argument("--speed", type=float, default=30, help="30 = thirty times faster than real time")
    s.add_argument("--keep-times", action="store_true", help="keep the original 2027 timestamps")
    s.add_argument("--via", choices=("file", "http"), default="file", help="write to the inbox or POST to the API")
    s.add_argument("--limit", type=int)
    sub.add_parser("status", help="list live incidents")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = settings()
    if args.cmd == "new":
        print(create_incident(cfg.live_dir, args.id, args.name, args.date, args.utc_offset, args.roster))
    elif args.cmd == "simulate":
        simulate(args.scenario, args.id, args.speed, not args.keep_times, args.via, args.limit)
    else:
        for f in incident_dirs(cfg.live_dir):
            print(f.name, json.loads((f / "incident.json").read_text(encoding="utf-8")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
