# Elia AI Hackathon 2026 — Challenge 3: Crisis Response Intelligence
## Synthetic crisis dataset (for teams)

[SYNTHETIC – EXERCISE // OEFENING // EXERCICE]

This package contains three fully synthetic federal-level grid crises, a synthetic grid to put them on a map, and a cleaned sample from real crisis exercises. Use it to build and test your demonstrator.

| Folder | Scenario | Date / time window | Items |
|---|---|---|---|
| `SYN-2027-S1_Winter_storm_icing` | Winter storm with offshore wind shutdown, iced 220 kV lines in the south, conductor on a motorway in the north, EMS failover, evening-peak adequacy | Tue 19 Jan 2027, 13:45–21:00 | ~490 |
| `SYN-2027-S2_Substation_fire_380kV` | Transformer fire in a 380 kV substation, large outage in Brussels / Flemish Brabant / Hainaut, step-by-step restoration | Thu 11 Feb 2027, 07:35–13:00 | ~470 |
| `SYN-2027-S3_Cyber_and_sabotage` | Cyber incident (office IT down, PV inverter vendor) combined with physical sabotage in the port of Antwerp, Hainaut and Liège | Thu 25 Feb 2027, 08:50–16:30 | ~450 |

Each scenario folder has its own `README.md` with the starting situation and a description of every file type (EECOMM exports, logging workbook, Teams/WhatsApp/Jabber exports, e-mails, call notes, briefing transcripts, press, social media, NCCN forms, notes) and a fictional contact roster.

## Grid (`grid/`)

- `Belgium.geo.json` — the original synthetic network (Map2Grid, based on public OSM data).
- `Belgium_synthetic_named.geo.json` — the same network with extra properties: station names derived from the nearest municipality (`display_name`, `station`), voltage, country and region on nodes; Elia-style circuit IDs (`circuit_id`, e.g. `220.142`; parallel circuits share a `circuit_group`, e.g. `150.157/158`), voltage, length and end-station names on branches.
- `stations.csv`, `circuits.csv` — the same information as tables.

All names in the messages (e.g. "Bastogne 220 kV", "380.141 Nevele - Waarschoot") can be resolved with these files. **Names and circuit numbers are synthetic** and do not correspond to real Elia assets; some substations near the border carry the name of the nearest French or Dutch town.

## Rules

- Everything is synthetic or anonymised. People, phone numbers (+32 000 …), e-mail addresses (`*.example`), companies, hospitals, activists and news outlets are fictional. Public bodies are named for realism only.
- The answer key (planted conflicts, outdated partners, false alarms) is held by the jury.
