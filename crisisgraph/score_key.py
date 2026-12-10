"""How many of the planted problems does the app flag in time?

    python -m crisisgraph.score_key

The jury holds the real answer key. answer_key/plants.json is OUR OWN reading of the messages: for each
problem, when it could first be noticed, when it was solved, and words its warning must contain. A problem
counts as caught when such a warning is on the attention list at any moment in that window. The rules were
written while looking at these same exercises, so this shows coverage, not how well it does on a new one.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from .analysis import t_ms
from .service import Service, hm
from .situation import situation

KEY = Path(__file__).resolve().parents[1] / "answer_key" / "plants.json"


def score(svc: Service | None = None) -> list[dict]:
    svc = svc or Service()
    out = []
    for p in json.loads(KEY.read_text(encoding="utf-8"))["items"]:
        day = svc.scenario(p["scenario"])["start"][:10]
        t0, t1 = (t_ms(f"{day}T{x}:00+01:00") for x in (p["from"], p["to"]))
        rx = re.compile(p["match"], re.I)
        first = None
        for t in range(t0, t1 + 1, 120000):
            hit = next((a for a in situation(svc, p["scenario"], t)["attention_all"] if rx.search(a["title"] + " " + a["text"])), None)
            if hit:
                first = (t, hit["title"])
                break
        out.append(dict(p, caught=first is not None, at=hm(first[0]) if first else None, as_=first[1] if first else None,
                        early=round((t1 - first[0]) / 60000) if first else None))
    return out


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    rows = score()
    for r in rows:
        print(f"{'caught ' if r['caught'] else 'MISSED '} {r['scenario'][-2:]} {r['id']:4} {r['title']}" + (f"  -> {r['at']}, {r['early']} min before it was solved" if r["caught"] else ""))
    n = sum(r["caught"] for r in rows)
    print(f"\n{n} of {len(rows)} caught")


if __name__ == "__main__":
    main()
