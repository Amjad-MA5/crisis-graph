"""Turn scenario folders into time-ordered streams of MessageEvents (JSON Lines).

    python -m crisisgraph.ingest data                      # every scenario under data/
    python -m crisisgraph.ingest data/SYN-2027-S2_Substation_fire_380kV --out out/s2.jsonl

With a folder holding several scenarios, each one is written to <out-dir>/<scenario>.jsonl.
The output is what the replay engine streams and what claim extraction reads.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from .adapters import ADAPTERS
from .context import Context, build_context
from .schema import MessageEvent

SOURCE_ORDER = {name: i for i, name in enumerate(
    ("teams", "jabber", "whatsapp", "call", "email", "transcript", "logging", "eecomm", "notes", "form",
     "press", "social", "sms"))}
CHANNEL_FOLDERS = {"teams", "jabber", "whatsapp", "email", "calls", "transcripts", "social", "eecomm",
                   "logging", "press", "forms", "notes", "api"}


def is_scenario(folder: Path) -> bool:
    return folder.is_dir() and ((folder / "incident.json").exists() or any((folder / name).is_dir() for name in CHANNEL_FOLDERS))


def find_scenarios(root: Path) -> list[Path]:
    """The folder itself if it is a scenario, else its scenario subfolders."""
    root = Path(root)
    if is_scenario(root):
        return [root]
    return sorted(p for p in root.iterdir() if is_scenario(p))


def ingest(root: Path, only: list[str] | None = None, date: str | None = None,
           utc_offset: str | None = None) -> tuple[list[MessageEvent], Context]:
    ctx = build_context(Path(root), date, utc_offset)
    events: list[MessageEvent] = []
    for name, read in ADAPTERS.items():
        if only and name not in only:
            continue
        try:
            events.extend(read(ctx))
        except Exception as exc:  # one broken channel must not stop the others
            ctx.warn(f"adapter {name} failed: {type(exc).__name__}: {exc}")
    seen: Counter[str] = Counter()
    for ev in events:  # ids must be unique; suffix duplicates rather than drop them
        ev.scenario = ctx.scenario
        seen[ev.id] += 1
        if seen[ev.id] > 1:
            ctx.warn(f"duplicate id {ev.id}; renamed to {ev.id}~{seen[ev.id]}")
            ev.id = f"{ev.id}~{seen[ev.id]}"
    events.sort(key=lambda e: (e.sent_at or "9999", SOURCE_ORDER.get(e.source, 99), e.id))
    return events, ctx


def summary(events: list[MessageEvent], ctx: Context) -> str:
    by_source = Counter(e.source for e in events)
    by_quality = Counter(e.time_quality for e in events)
    unresolved = Counter(e.author.raw for e in events
                         if e.author and e.author.kind == "unknown" and e.kind in ("message", "form"))
    times = [e.sent_at for e in events if e.sent_at]
    lines = [
        f"Scenario {ctx.scenario}  date {ctx.date}  tz {ctx.tz}",
        f"{len(events)} events  from {min(times) if times else '-'} to {max(times) if times else '-'}",
        "by source:  " + ", ".join(f"{k} {v}" for k, v in sorted(by_source.items(), key=lambda kv: SOURCE_ORDER.get(kv[0], 99))),
        "time quality:  " + ", ".join(f"{k} {v}" for k, v in by_quality.most_common()),
    ]
    if unresolved:
        lines.append("unresolved senders:  " + ", ".join(f"{k!r} x{v}" for k, v in unresolved.most_common(8)))
    if ctx.warnings:
        lines.append(f"{len(ctx.warnings)} warnings:")
        lines += [f"  - {w}" for w in ctx.warnings[:20]]
    return "\n".join(lines)


def _write(events: list[MessageEvent], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fh:
        for ev in events:
            fh.write(json.dumps(ev.to_dict(), ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", type=Path, help="a scenario folder, or a folder of scenario folders (e.g. data)")
    ap.add_argument("--out", type=Path, help="output file (one scenario) or folder (several); default out/")
    ap.add_argument("--only", help="comma-separated adapters: " + ",".join(ADAPTERS))
    ap.add_argument("--date", help="scenario date YYYY-MM-DD if it cannot be inferred")
    ap.add_argument("--utc-offset", help="e.g. +01:00 if it cannot be inferred")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    scenarios = find_scenarios(args.root)
    if not scenarios:
        print(f"No scenario folders found in {args.root}")
        return 1
    for folder in scenarios:
        events, ctx = ingest(folder, args.only.split(",") if args.only else None, args.date, args.utc_offset)
        if args.out and args.out.suffix == ".jsonl" and len(scenarios) == 1:
            out = args.out
        else:
            out = (args.out or Path("out")) / f"{folder.name}.jsonl"
        _write(events, out)
        print(summary(events, ctx))
        print(f"wrote {out}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
