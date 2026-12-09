"""The synthetic grid (data/grid/): stations, circuits, name lookup and mentions in text.

    python -m crisisgraph.grid data/grid --find "Brussels-Sud 150 back, 380.231 closed"
    python -m crisisgraph.grid data/grid --events out/SYN-2027-S2_Substation_fire_380kV.jsonl

A station is one site (site_id) with one node per voltage level. Circuits are lines,
transformers and couplings between nodes; parallel circuits share a circuit_group
('380.231/232'). Distances come from the coordinates, which are synthetic: the messages can
disagree with them (S2 says SPL-West is 600 m from Pepingen; the grid puts it 3.9 km away,
directly linked by 380.270/271). So 'near' should combine stated distance, direct
connection and geometry, never geometry alone.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .textutil import fold

VOLTAGES = (380, 220, 150, 110, 70, 36, 30)
_CIRCUIT = re.compile(r"(?<![\d.,])(?P<kv>380|220|150|110|70|36|30)\.(?P<first>\d{1,4})(?P<more>(?:/\d{1,4})*)(?![\d,]|\.\d)")


@dataclass
class Station:
    site_id: str
    name: str
    kv: list[int]
    lat: float
    lon: float
    municipality: str
    region: str
    country: str
    node_kind: str
    node_ids: list[str] = field(default_factory=list)


@dataclass
class Circuit:
    circuit_id: str
    group: str | None
    kind: str          # line | transformer | coupling
    kv: int
    from_site: str | None
    to_site: str | None
    from_name: str
    to_name: str
    length_km: float


@dataclass
class Mention:
    start: int
    end: int
    text: str
    kind: str                 # station | circuit
    ids: list[str]            # site ids or circuit ids
    kv: int | None = None
    place_name: bool = False  # the name is also a municipality: may mean the town, not the asset


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    return 2 * 6371000 * math.asin(math.sqrt(math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2))


def _name_pattern(name: str) -> str:
    """'Sint-Pieters-Leeuw-West' also matches 'Sint-Pieters-Leeuw West'."""
    return r"[-\s]".join(re.escape(part) for part in name.split("-"))


class Grid:
    def __init__(self, stations: dict[str, Station], circuits: list[Circuit]):
        self.stations = stations
        self.circuits = circuits
        self.by_circuit: dict[str, list[Circuit]] = defaultdict(list)
        self.by_name: dict[str, list[str]] = defaultdict(list)
        self.adjacent: dict[str, set[str]] = defaultdict(set)
        for c in circuits:
            self.by_circuit[c.circuit_id].append(c)
            if c.kind == "line" and c.from_site and c.to_site and c.from_site != c.to_site:
                self.adjacent[c.from_site].add(c.to_site)
                self.adjacent[c.to_site].add(c.from_site)
        self.municipalities = {fold(s.municipality) for s in stations.values() if s.municipality}
        aliases: dict[str, str] = {}
        for s in stations.values():
            self.by_name[fold(s.name)].append(s.site_id)
            parts = s.name.split("-")
            if len(parts) >= 4 and all(p[:1].isupper() for p in parts[:3]):  # Sint-Pieters-Leeuw-West -> SPL-West
                aliases["".join(p[0] for p in parts[:3]) + "-" + "-".join(parts[3:])] = s.name
        for alias, name in aliases.items():
            self.by_name.setdefault(fold(alias), list(self.by_name[fold(name)]))
        names = sorted({s.name for s in stations.values()} | set(aliases), key=len, reverse=True)
        self._alias = aliases
        # Case-sensitive on purpose: station names are proper nouns, and short ones ('As') are also words.
        self._station_re = re.compile(
            r"(?<![\w-])(?P<name>" + "|".join(_name_pattern(n) for n in names) + r")"
            r"(?:\s*(?P<kv>" + "|".join(map(str, VOLTAGES)) + r")(?:\s*(?i:kv))?)?(?![\w-])")

    @classmethod
    def load(cls, grid_dir: Path) -> "Grid":
        grid_dir = Path(grid_dir)
        nodes: dict[str, dict] = {}
        with (grid_dir / "stations.csv").open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                nodes[row["geo_node_id"]] = row
        by_site: dict[str, list[dict]] = defaultdict(list)
        for row in nodes.values():
            by_site[row["site_id"] or f"N{row['geo_node_id']}"].append(row)
        stations = {}
        for site, rows in by_site.items():
            r0 = rows[0]
            stations[site] = Station(
                site_id=site, name=r0["station"] or r0["display_name"],
                kv=sorted({int(float(r["kv"])) for r in rows if r["kv"]}, reverse=True),
                lat=sum(float(r["latitude"]) for r in rows) / len(rows),
                lon=sum(float(r["longitude"]) for r in rows) / len(rows),
                municipality=r0["municipality"], region=r0["region"], country=r0["country"],
                node_kind=r0["node_kind"], node_ids=[r["geo_node_id"] for r in rows])
        site_of = {nid: (row["site_id"] or f"N{nid}") for nid, row in nodes.items()}
        circuits = []
        with (grid_dir / "circuits.csv").open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                circuits.append(Circuit(
                    circuit_id=row["circuit_id"], group=row["circuit_group"] or None, kind=row["kind"],
                    kv=int(float(row["kv"])) if row["kv"] else 0,
                    from_site=site_of.get(row["from_node"]), to_site=site_of.get(row["to_node"]),
                    from_name=row["from_name"], to_name=row["to_name"],
                    length_km=float(row["length_km"] or 0)))
        return cls(stations, circuits)

    # ---------------------------------------------------------------- lookups

    def station(self, name: str) -> list[Station]:
        """Sites for a name: 'Bastogne 220 kV', 'SPL-West', 'Sint-Pieters-Leeuw West'."""
        key = fold(re.sub(r"\s*\b(" + "|".join(map(str, VOLTAGES)) + r")\s*(kv)?\s*$", "", name, flags=re.I))
        key = key.replace(" ", "-") if key not in self.by_name else key
        return [self.stations[s] for s in self.by_name.get(key, [])]

    def circuit(self, ref: str) -> list[Circuit]:
        """'380.231', '380.231/232' or '150.87/88/89' -> every matching circuit."""
        m = _CIRCUIT.search(ref)
        if not m:
            return []
        out = []
        for num in [m.group("first")] + [x for x in m.group("more").split("/") if x]:
            out += self.by_circuit.get(f"{m.group('kv')}.{num}", [])
        return out

    def distance_m(self, site_a: str, site_b: str) -> float:
        a, b = self.stations[site_a], self.stations[site_b]
        return haversine_m(a.lat, a.lon, b.lat, b.lon)

    def neighbours(self, site_id: str) -> set[str]:
        """Sites one line away."""
        return set(self.adjacent.get(site_id, ()))

    def within(self, site_id: str, metres: float) -> list[tuple[str, float]]:
        out = [(s, self.distance_m(site_id, s)) for s in self.stations if s != site_id]
        return sorted([x for x in out if x[1] <= metres], key=lambda x: x[1])

    # ---------------------------------------------------------------- text

    def find_mentions(self, text: str) -> list[Mention]:
        found: list[Mention] = []
        for m in _CIRCUIT.finditer(text or ""):
            cids = sorted({c.circuit_id for c in self.circuit(m.group(0))})
            if cids:
                found.append(Mention(m.start(), m.end(), m.group(0), "circuit", cids, int(m.group("kv"))))
        taken = [(f.start, f.end) for f in found]
        for m in self._station_re.finditer(text or ""):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            raw = m.group("name")
            name = self._alias.get(next((a for a in self._alias if fold(a) == fold(raw).replace(" ", "-")), ""), raw)
            sites = self.station(name)
            if not sites:
                continue
            kv = int(m.group("kv")) if m.group("kv") else None
            if kv:
                sites = [s for s in sites if kv in s.kv] or sites
            place = fold(raw) in self.municipalities and kv is None
            found.append(Mention(m.start(), m.end(), m.group(0), "station", [s.site_id for s in sites], kv, place))
        return sorted(found, key=lambda f: f.start)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("grid_dir", type=Path)
    ap.add_argument("--find", help="print the asset mentions in this text")
    ap.add_argument("--events", type=Path, help="events.jsonl: report which assets the scenario mentions")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    grid = Grid.load(args.grid_dir)
    print(f"{len(grid.stations)} sites, {len(grid.circuits)} circuits")
    if args.find:
        for m in grid.find_mentions(args.find):
            names = [grid.stations[i].name for i in m.ids] if m.kind == "station" else m.ids
            print(f"  {m.text!r:32} {m.kind:8} {names} kv={m.kv}{'  (also a town name)' if m.place_name else ''}")
    if args.events:
        stations, circuits, places = Counter(), Counter(), Counter()
        unknown = Counter()
        for line in args.events.read_text(encoding="utf-8").splitlines():
            text = json.loads(line)["text"]
            for m in grid.find_mentions(text):
                if m.kind == "circuit":
                    circuits[m.text] += 1
                elif m.place_name:
                    places[m.text] += 1
                else:
                    stations[grid.stations[m.ids[0]].name + (f" {m.kv}" if m.kv else "")] += 1
            for m in re.finditer(r"(?<![\d.,])(380|220|150|110|70)\.\d{1,4}(?:/\d{1,4})*", text):
                if not grid.circuit(m.group(0)):
                    unknown[m.group(0)] += 1
        print("stations:", ", ".join(f"{k} x{v}" for k, v in stations.most_common(25)))
        print("circuits:", ", ".join(f"{k} x{v}" for k, v in circuits.most_common(25)))
        print("names that are also towns (check context):", ", ".join(f"{k} x{v}" for k, v in places.most_common(15)))
        if unknown:
            print("circuit-like numbers not in the grid:", dict(unknown))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
