# CrisisGraph

Turns messy multi-channel crisis messages into one sourced, time-aware picture, and tracks who has been told what. Built for Elia's Challenge 3, "Crisis Response Intelligence".

The team explainer (what it is, the design, the data, the plan) lives in the shared doc "CrisisGraph — Project Explainer". This README covers only the code.

## Status

| Stage | State |
| --- | --- |
| 1. Adapters: raw channel exports to one event stream per scenario | Done, tested on S1, S2, S3 |
| Grid loader: stations, circuits, name lookup, mentions in text | Done |
| Answer-key format and our dev key for S2 | Done; S1 and S3 keys to write |
| 2. Claim extraction (LLM, structured output) | Next |
| 3. Graph in Neo4j (Cypher), rules, authority table | Next |
| 4. Who-knows-what, alerts, timers | Planned |
| 5. Drafts, handover, Q&A, UI, replay | Planned |

## Data

`data/` holds the organisers' package: three scenarios and the synthetic grid.

| Folder | Scenario | Events after ingest |
| --- | --- | --- |
| `SYN-2027-S1_Winter_storm_icing` | Winter storm with icing, Tue 19 Jan 2027, 13:45-21:00 | 564 |
| `SYN-2027-S2_Substation_fire_380kV` | Transformer fire at Pepingen, Thu 11 Feb 2027, 07:35-13:00 | 542 |
| `SYN-2027-S3_Cyber_and_sabotage` | Cyber incident and sabotage, Thu 25 Feb 2027, 08:50-16:30 (Teams down 11:20-14:05, Jabber backup) | 508 |
| `grid/` | 1,641 sites, 2,424 circuits; names and circuit ids are synthetic | |

## Quick start

```bash
pip install -r requirements.txt
python -m crisisgraph.ingest data --out out                 # one events file per scenario
python -m crisisgraph.grid data/grid --find "SPL-West 380 back via 380.231"
python -m crisisgraph.grid data/grid --events out/SYN-2027-S2_Substation_fire_380kV.jsonl
python -m crisisgraph.answer_key answer_key/SYN-2027-S2.dev.json --events out/SYN-2027-S2_Substation_fire_380kV.jsonl
python -m pytest
```

Ingest prints counts per source, the time range, unresolved senders and warnings per scenario. All three run with no warnings and every sender resolved.

## Layout

```
crisisgraph/
  schema.py         MessageEvent, Party, Recipient: the one format every adapter produces
  context.py        scenario folder, date, timezone, roster; inferred from the data
  roster.py         names, emails, roles, cells, orgs and social handles -> who is who
  timeparse.py      '07u42', '08h45', Excel fractions, ISO, RFC 2822, WhatsApp, EECOMM dates
  textutil.py       cleaning, slugs, HTML stripping, Dutch/French/English guess
  office.py         .xlsx and .docx readers (stdlib): hidden rows, tab colours, fills, sensitivity labels
  adapters/         one module per channel (incl. Jabber); register new ones in adapters/__init__.py
  grid.py           CLI + library: stations, circuits, aliases ("SPL-West"), direct links, mentions in text
  ingest.py         CLI: scenario folder (or folder of scenarios) -> time-ordered <scenario>.jsonl
  answer_key.py     CLI: validate an answer key against its schema and the events
answer_key/
  schema.json            the answer-key format (JSON Schema)
  SYN-2027-S2.dev.json   our own key for S2: 17 variations, 8 traps
tests/test_ingest.py     16 tests on all three scenarios and the grid
data/                    the organisers' scenarios and grid (synthetic)
```

## The grid

`crisisgraph.grid.Grid` groups the per-voltage nodes of `stations.csv` into sites and reads `circuits.csv`. It resolves "Bastogne 220 kV", "SPL-West" or "Sint-Pieters-Leeuw West" to a site, expands "380.231/232" or "150.87/88/89" to circuits, lists sites one line away (`neighbours`) and finds asset mentions in text. Mentions whose name is also a municipality ("Halle", "Sint-Pieters-Leeuw") are flagged `place_name`, because they may mean the town.

The coordinates are synthetic and can contradict the messages: S2 says SPL-West is 600 m from Pepingen, the grid says 3.9 km but links them directly by 380.270/271. Safety rules should use stated distances and direct links, not map distance alone.

## The event format

Every input becomes a `MessageEvent` (see `crisisgraph/schema.py`):

| Field | Meaning |
| --- | --- |
| `id` | Stable and readable: `whatsapp/elia-brandweer-pepingen#L13`, `logging/acties#R11`, `eecomm/v03#infrastructure-or-cci` |
| `source`, `kind` | Which adapter; message, system, publication, snapshot_section, log_entry or form |
| `sent_at`, `time_quality` | When it entered the record (ISO with offset), and how reliable that time is |
| `author`, `logged_by` | Who said it and who wrote it down (secretary, speech-to-text), resolved through the roster |
| `recipients` | Who received it and how: direct, cc, channel, broadcast or public |
| `text`, `lang`, `title` | Cleaned text with the exercise label removed |
| `reply_to` | The event this answers, when known |
| `sensitivity` | Microsoft sensitivity label, e.g. "Restricted" |
| `locator` | File plus line, row, sheet, page or section: the traceability link |
| `fields` | Source-specific extras: EECOMM table rows with "Info validated", logging status and tab colour, etc. |

Design choices worth knowing:

- **No future leaks in replay.** Logging rows are released at their own time. Tabs without times (overview, feedback) are released at the workbook's last time. A news article's later update becomes its own event.
- **Snapshots stay snapshots.** Each EECOMM version emits every section, with `fields.duplicate_of` set when the text did not change, so a stale section that survived into a newer export stays visible.
- **Group posts list members.** Teams and WhatsApp recipients are the channel plus everyone seen posting in it (`reach: channel`, meaning "probably saw it").

## Adding a channel

1. Create `crisisgraph/adapters/<name>.py` with `read(ctx) -> Iterator[MessageEvent]`.
2. Read files from `ctx.root / "<folder>"`; resolve people with `ctx.roster.resolve(...)`; parse times with `ctx.dt(...)` or `timeparse.parse_clock`.
3. Register it in `crisisgraph/adapters/__init__.py`.

## Answer keys

`answer_key/schema.json` defines the format. Each item has a type (or a `benign_*` trap type), severity, the entity and property it is about, when it became detectable and when it was resolved, its evidence as event ids with roles (outdated, current, correction, question, context, derived), and who should have been told by when. `SYN-2027-S2.dev.json` is our own reading of S2, not the jury's key; `key_confidence` says how sure we are about each item. Keys for S1 and S3, and our own scenario's key, will use the same format.
