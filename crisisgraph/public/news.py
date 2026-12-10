"""News fact-checking against public observations. Only configured feeds are read.

A short claim is extracted from each headline (today: Belgian import/export with one neighbour) and
compared with the published physical flow for that border near the publication time:
  Corroborated  — the published flow has the claimed direction
  Conflicting   — the published flow has the opposite direction
  Insufficient evidence — no comparable observation (time, border) is available
  Reported      — a claim we cannot compare (e.g. prices abroad, causes, outages)
Republished copies (same normalised title) count as one source. A forecast, a price move or a
social post alone never confirms an outage or its cause.
"""
from __future__ import annotations

import hashlib
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from .qh import iso, parse

COUNTRY = {"FR": r"france|frankrijk|la france", "NL": r"netherlands|nederland|pays-bas",
           "DE": r"germany|duitsland|allemagne", "LU": r"luxembourg|luxemburg",
           "GB": r"great britain|britain|the uk|united kingdom|groot-brittannië|grande-bretagne"}
IMPORT_RX = r"import\w*|importeer\w*|importe\w*|invoer"
EXPORT_RX = r"export\w*|exporteer\w*|exporte\w*|uitvoer"


def norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9à-ÿ]+", " ", t.lower()).strip()


def claim_of(title: str) -> dict | None:
    t = title.lower()
    if not re.search(r"belgi|belgique", t):
        return None
    d = "import" if re.search(IMPORT_RX, t) else "export" if re.search(EXPORT_RX, t) else None
    partner = next((c for c, rx in COUNTRY.items() if re.search(rx, t)), None)
    if d and partner:
        return {"topic": "border_flow", "partner": partner, "direction": d}
    return None


def check(item: dict, flows: list[dict]) -> tuple[str, str]:
    """flows: observations {border, start, value}. Returns (status, why)."""
    c = item.get("claim")
    if not c:
        return "Reported", "No comparable public observation for this kind of claim."
    pub = parse(item.get("published"))
    cands = [f for f in flows if f.get("border") == f"BE-{c['partner']}" and f.get("value") is not None
             and pub and abs(parse(f["start"]) - pub) <= timedelta(hours=1)]
    if not cands:
        return "Insufficient evidence", "No published flow for that border within one hour of publication."
    f = min(cands, key=lambda f: abs(parse(f["start"]) - pub))
    actual = "export" if f["value"] > 0 else "import" if f["value"] < 0 else "zero"
    if actual == c["direction"]:
        return "Corroborated", f"ODS160 shows {abs(f['value']):.0f} MW {actual} at {f['start'][11:16]} UTC."
    return "Conflicting", f"ODS160 shows {actual} ({f['value']:.0f} MW) at {f['start'][11:16]} UTC."


def parse_feed(xml: bytes, feed_url: str, retrieved: datetime) -> list[dict]:
    root = ET.fromstring(xml)
    out = []
    items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
    publisher = urllib.parse.urlparse(feed_url).hostname or feed_url
    for it in items[:50]:
        title = (it.findtext("title") or it.findtext("{http://www.w3.org/2005/Atom}title") or "").strip()
        link = it.findtext("link") or ""
        if not link:
            le = it.find("{http://www.w3.org/2005/Atom}link")
            link = le.get("href") if le is not None else ""
        when = it.findtext("pubDate") or it.findtext("{http://www.w3.org/2005/Atom}updated") or ""
        try:
            pub = parsedate_to_datetime(when) if "," in when else datetime.fromisoformat(when.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            pub = None
        if not title:
            continue
        out.append(make_item(title, link, publisher, pub, retrieved))
    return out


def make_item(title: str, link: str, publisher: str, published: datetime | None, retrieved: datetime,
              synthetic: bool = False) -> dict:
    return {"uid": hashlib.sha256(norm_title(title).encode()).hexdigest()[:16], "title": title[:300],
            "link": link, "publisher": publisher, "published": iso(published) if published else None,
            "retrieved": iso(retrieved), "claim_json": None, "synthetic": synthetic}


def fetch_feeds(urls: list[str], retrieved: datetime, timeout: float = 10.0) -> tuple[list[dict], list[str]]:
    items, errors = [], []
    for u in urls:
        if urllib.parse.urlparse(u).scheme != "https":
            errors.append(f"{u}: only https feeds are allowed")
            continue
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "crisis-graph-demo/0.3"})
            with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (operator-configured feed)
                items += parse_feed(r.read(), u, retrieved)
        except Exception as exc:
            errors.append(f"{urllib.parse.urlparse(u).hostname}: {type(exc).__name__}")
    return items, errors


def synthetic_items(now: datetime) -> list[dict]:
    """Offline demo items. Every one is labelled 'Synthetic example'."""
    t = now.astimezone(timezone.utc) - timedelta(minutes=40)
    return [
        make_item("Belgium imports electricity from France as cold spell continues", "https://example.org/a",
                  "Synthetic Daily", t, now, True),
        make_item("Belgium imports electricity from France as cold spell continues", "https://example.org/a-copy",
                  "Synthetic Wire (republished)", t, now, True),
        make_item("België exporteert stroom naar Groot-Brittannië", "https://example.org/b", "Synthetisch Nieuws",
                  t - timedelta(minutes=5), now, True),
        make_item("Prijzen in Frankrijk schieten omhoog na storing", "https://example.org/c", "Synthetisch Nieuws",
                  t - timedelta(minutes=10), now, True),
    ]
