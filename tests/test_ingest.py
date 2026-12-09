"""Tests on the organisers' three scenarios and grid. Run: python -m pytest"""
from __future__ import annotations

import json
import unittest
from collections import Counter
from datetime import time
from pathlib import Path

from crisisgraph.answer_key import validate
from crisisgraph.grid import Grid
from crisisgraph.ingest import find_scenarios, ingest
from crisisgraph.timeparse import parse_clock

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
S1 = DATA / "SYN-2027-S1_Winter_storm_icing"
S2 = DATA / "SYN-2027-S2_Substation_fire_380kV"
S3 = DATA / "SYN-2027-S3_Cyber_and_sabotage"
GRID = DATA / "grid"


class TimeParsing(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_clock("07u42"), time(7, 42))
        self.assertEqual(parse_clock("08h45"), time(8, 45))
        self.assertEqual(parse_clock("09:20"), time(9, 20))
        self.assertEqual(parse_clock("08:00:17"), time(8, 0, 17))
        self.assertEqual(parse_clock(0.3319444444444444), time(7, 58))
        self.assertIsNone(parse_clock(""))
        self.assertIsNone(parse_clock("closed"))


@unittest.skipUnless(DATA.exists(), "data folder not present")
class AllScenarios(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = {folder.name: ingest(folder) for folder in find_scenarios(DATA)}

    def test_three_scenarios_found(self):
        self.assertEqual(sorted(self.runs), sorted(p.name for p in (S1, S2, S3)))

    def test_clean_runs(self):
        for name, (events, ctx) in self.runs.items():
            ids = [e.id for e in events]
            self.assertEqual(len(ids), len(set(ids)), name)
            self.assertTrue(all(e.sent_at for e in events), name)
            self.assertEqual(ctx.warnings, [], name)
            self.assertEqual([e.sent_at for e in events], sorted(e.sent_at for e in events), name)
            self.assertTrue(all(e.scenario == ctx.scenario for e in events), name)

    def test_people_resolved(self):
        for name, (events, _) in self.runs.items():
            for e in events:
                if e.source in ("call", "email", "teams", "jabber", "transcript") or (e.source == "whatsapp" and e.kind == "message"):
                    self.assertNotEqual(e.author.kind, "unknown", f"{name} {e.id} {e.author.raw}")


@unittest.skipUnless(S2.exists(), "S2 not present")
class SubstationFire(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events, cls.ctx = ingest(S2)
        cls.by_id = {e.id: e for e in cls.events}

    def test_counts_per_source(self):
        c = Counter(e.source for e in self.events)
        expected = {"teams": 117, "call": 42, "email": 27, "social": 34, "sms": 3, "transcript": 31,
                    "eecomm": 24, "notes": 11, "form": 3, "press": 8}
        for source, n in expected.items():
            self.assertEqual(c[source], n, source)
        self.assertEqual(sum(1 for e in self.events if e.source == "whatsapp" and e.kind == "message"), 65)

    def test_eecomm_table_and_label(self):
        ev = self.by_id["eecomm/v02#transmission-or-ccp"]
        rows = {r["asset"]: r for r in ev.fields["table"]}
        self.assertEqual(rows["Customers"]["loss_mw"], "approx. 650,000")
        self.assertEqual(rows["Customers"]["info_validated"], "no")
        self.assertEqual(ev.sensitivity, "Restricted")

    def test_article_update_released_at_its_own_time(self):
        upd = self.by_id["press/0915-news-le-courrier-du-pays#update-1"]
        self.assertTrue(upd.sent_at.startswith("2027-02-11T10:40"))
        self.assertNotIn("13h", self.by_id["press/0915-news-le-courrier-du-pays"].text)

    def test_email_reply_linked(self):
        self.assertEqual(self.by_id["email/1012-re-exercise-update-traction-substations"].reply_to,
                         "email/1010-exercise-update-traction-substations-hal")

    def test_dev_answer_key_is_valid(self):
        key = json.loads((ROOT / "answer_key" / "SYN-2027-S2.dev.json").read_text(encoding="utf-8"))
        schema = json.loads((ROOT / "answer_key" / "schema.json").read_text(encoding="utf-8"))
        errors, _ = validate(key, set(self.by_id), schema)
        self.assertEqual(errors, [])


@unittest.skipUnless(S1.exists() and S3.exists(), "S1/S3 not present")
class StormAndCyber(unittest.TestCase):
    def test_hidden_row_kept_and_flagged(self):
        events, _ = ingest(S1)
        hidden = [e for e in events if e.source == "logging" and e.fields.get("hidden_row")]
        self.assertEqual([e.locator["sheet"] for e in hidden], ["SUD Bastogne 220 kV"])

    def test_handwritten_note_lines(self):
        events, _ = ingest(S1)
        notes = [e for e in events if e.source == "notes" and e.locator["file"].startswith("notes/1650")]
        self.assertEqual(len(notes), 3)

    def test_jabber_and_local_notes(self):
        events, _ = ingest(S3)
        jab = [e for e in events if e.source == "jabber"]
        self.assertEqual(len(jab), 64)
        self.assertTrue(all(e.author.kind == "person" for e in jab))
        self.assertTrue(any(e.importance == "high" for e in jab))
        notes = [e for e in events if e.source == "notes"]
        self.assertEqual(len(notes), 7)
        self.assertTrue(any(e.fields.get("line_clock") for e in notes))


@unittest.skipUnless(GRID.exists(), "grid not present")
class GridLookups(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.grid = Grid.load(GRID)

    def test_circuits(self):
        ends = {(c.from_name, c.to_name) for c in self.grid.circuit("380.231/232")}
        self.assertEqual(ends, {("Dilbeek 380 kV", "Sint-Pieters-Leeuw-West 380 kV")})
        self.assertEqual({c.circuit_id for c in self.grid.circuit("150.87/88/89")}, {"150.87", "150.88", "150.89"})

    def test_stations_and_aliases(self):
        spl = self.grid.station("SPL-West")
        self.assertEqual([s.name for s in spl], ["Sint-Pieters-Leeuw-West"])
        self.assertEqual([s.name for s in self.grid.station("Bastogne 220 kV")], ["Bastogne"])

    def test_pepingen_and_spl_west_are_directly_linked(self):
        pep = self.grid.station("Pepingen")[0].site_id
        spl = self.grid.station("Sint-Pieters-Leeuw-West")[0].site_id
        self.assertIn(spl, self.grid.neighbours(pep))
        self.assertGreater(self.grid.distance_m(pep, spl), 1000)  # the messages say 600 m

    def test_mentions(self):
        ms = self.grid.find_mentions("SPL-West 380 back via 380.231; explosion in Sint-Pieters-Leeuw; 50.25 Hz; as planned")
        kinds = [(m.text, m.kind, m.place_name) for m in ms]
        self.assertIn(("SPL-West 380", "station", False), kinds)
        self.assertIn(("380.231", "circuit", False), kinds)
        self.assertIn(("Sint-Pieters-Leeuw", "station", True), kinds)
        self.assertFalse(any(m.text in ("50.25", "as") for m in ms))


if __name__ == "__main__":
    unittest.main()
