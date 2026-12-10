# Crisis Graph — one crisis, one consistent picture, every team informed

A locally runnable, **read-only** demonstrator for Elia AI Hackathon 2026, Challenge 3 "Crisis Response Intelligence".
It turns the multilingual, multi-channel crisis records of the three synthetic scenarios into a time-aware, sourced
common operating picture stored in **Neo4j**, and shows it in a web app with a replay clock.

**Scope: information only.** There is no approval workflow, no button that sends, assigns or approves anything, no
outgoing message of any kind and no grid-control action. The system interprets evidence and shows findings,
uncertainty and gaps. All data is **EXERCISE** data (synthetic), marked as such everywhere.

## Quick start

Requirements: Python 3.11+, Node 20+ (only to rebuild the web app), and a local Neo4j 5.x/2025+ (Neo4j Desktop, or
`docker compose up -d` with the included `docker-compose.yml`).

```powershell
pip install -r requirements.txt
copy .env.example .env                 # then set NEO4J_PASSWORD (URI must be 127.0.0.1/localhost)
python -m crisisgraph.build --zip "C:\path\to\1_dataset_for_teams(1).zip"   # verify ZIP, import all 3 scenarios
cd frontend; npm install; npm run build; cd ..   # only needed after UI changes (frontend/dist is served)
python -m crisisgraph.api              # http://127.0.0.1:8000   (health: /api/health, API docs: /docs)
```

| Task | Command |
| --- | --- |
| Import (all scenarios, idempotent) | `python -m crisisgraph.build` (`--only S2`, `--data <folder>`, `--zip <file>`) |
| Reset the graph | `python -m crisisgraph.build --reset` (deletes only nodes labelled `:CG`) |
| Run app + API | `python -m crisisgraph.api` (also watches `live/` for live incidents) |
| Live incident from a scenario | `python -m crisisgraph.live simulate --scenario SYN-2027-S2 --speed 30` |
| Import without AI | `python -m crisisgraph.build --no-ai` |
| Health check | `GET /api/health` (Neo4j version, scenarios loaded, LLM mode) |
| Tests | `python -m pytest` (unit; Neo4j and browser tests run when the DB / app are up) |
| Verification report | `python -m crisisgraph.verify` → `data/processed/verification.json` (also on the Data quality page) |
| Frontend dev server | `cd frontend; npm run dev` (http://localhost:5173, proxies `/api`) |
| Deep link | `http://127.0.0.1:8000/?s=SYN-2027-S2&t=10:40#conflicts` |

Replay ("reset/replay") is in the app: play / pause / speed (1–30 min per second) / reset / jump to end. Every view
is computed **as of** the replay clock.

## What it does (the seven gaps)

| Gap | What the app shows | Where |
| --- | --- | --- |
| Prioritisation | Incidents ranked by severity described in the evidence (fire, security, customers, MW, assets out), recency, unresolved conflicts and team gaps, with every point of the score explained. Filters: level, reporting team, region. | Overview |
| Conflicting information | Both claims side by side with source, time and exact text; why it was flagged (contradiction, repeated corrected figure, worst-case/installed figure reported as observed); resolution time and reason; all versions kept. | Conflicts, asset drawer |
| Accountability | ACTIES rows and incident-tab actions with the source-reported owner ("Unknown (not stated)" when absent) and status. A status without its own time is only shown from the workbook export time. Nothing is assigned. | Actions |
| Communication confirmation | Team × fact matrix: stated it / addressed / broadcast / public (no proof of receipt) vs explicit receipt (phone call) vs explicit acknowledgment; "possibly outdated" when a team's latest evidence carries an older value. | Team awareness |
| Freshness | As-of time, last statement, age per fact, freshness in the confidence score, superseded values struck through. | everywhere |
| Handover | Brief generated at the replay time: situation, priorities, corroborated vs uncertain, conflicts, corrections, actions, team gaps, reporting, changes since, numbered citations. EN/NL/FR headings. Export Markdown/JSON/print-to-PDF. | Handover |
| Regulatory obligations | Only what the data says: notification forms, e-mails/calls to authorities, "NCCN notified 16:58"-type mentions, acknowledgments, and time anomalies. Requirement and due time are "not stated in the exercise data" unless a source states them. | Reporting |

**Two views.** The default is a one-screen view for anyone: a map, four key facts in plain words, at most four
"needs attention" items, a timeline and a question box. Click anything to see why it is believed, who has it and the
original messages. **▶ Guided demo** tells the story of the selected scenario in 6–10 steps on the real data
(S2 is the flagship: fire, a wrong estimate, a partner with an old figure, the correction, a question, the handover).
The **bottom line** says the whole situation in one or two sentences. Each warning shows what is wrong, why it matters and a
suggested check for a person to do (the app never sends anything). Questions are answered in the language they are asked in. Warnings also cover information that did not travel: somebody
noted that a party must be told and nothing shows it happened, a "false alarm" that was real, two places with almost the same
name, an overview that is already out of date, or a colleague pointing at two versions (`crisisgraph/gaps.py`).
`python -m crisisgraph.score_key` checks the warnings against our own list of planted problems (not the jury's key).
**Energy outlook** (real public data, never mixed with the exercise) shows the week ahead with the weather, whether the
neighbouring countries could help, and what happens if wind, sun, nuclear, gas or everything runs out. It uses Elia Open Data
(demand, wind and sun forecasts, flows by border, plants out) and Open-Meteo weather (CC BY 4.0); without internet the "what if"
part still works from `data/reference/energy_reference.json` (one year of Elia data; rebuild with
`python -m crisisgraph.public.energy_reference`). Set `CRISISGRAPH_PUBLIC=elia` for live data.
**Full analysis** opens the analyst view with every page below; **?** explains the screen and who is who.

Also: a map of the synthetic grid (offline, no tiles) with reported statuses and a clickable asset drawer; cited Q&A
in EN/NL/FR that answers "Insufficient evidence in the exercise data." when it cannot; a data-quality page with import
coverage, time quality, ambiguous assets, time anomalies and the verification report.

## AI, expert input, reports, live data, devices

**AI (Gemini or local).** Set `CRISISGRAPH_LLM=gemini` and `GEMINI_API_KEY=...` in `.env` (or `ollama` + a local
model for an on-premise setup; `rules` = no AI). Then `python -m crisisgraph.build` once: the AI reads the messages the
rules found nothing in (batches of 12) and proposes extra facts. Every AI fact must quote the message verbatim, its
numbers must be in the quote and its asset must exist on the grid; it is labelled "AI-extracted" and gets a lower
confidence. The AI also answers free-form questions from retrieved messages only (with sources; no new numbers),
phrases answers in NL/FR, and drafts the management-report summary (marked "drafted by AI — check before use").
All results are cached in `data/processed/ai_cache.sqlite`. **With Gemini, exercise text is sent to Google**; the app
shows "AI · <model> · cloud" in the header. For Elia's controlled environment use the local provider.

*Measured (Dec 2026, `gemini-3.5-flash-lite`, falls back to `gemini-3.1-flash-lite` when busy; larger flash models were
overloaded or took 10–70 s per call):* report summaries and free-form explanations work in ~1–16 s with sources.
AI extraction is deliberately limited to "AI proposes, rules verify": an AI fact may fill a gap or agree, never
override a rule-based fact or raise a conflict. A first unguarded run produced wrong facts (e.g. "ransomware detected"
read as a confirmed attack on the PV fleet, reconnection MW read as losses, "> 500,000" read as a count), creating 31
false conflicts; after the guards, 30 AI facts remain across the three scenarios and **held-out recall did not improve
(0.38 → 0.38)**. Gemini's proposals also vary between runs. Better prompts plus a fresh held-out set are the next step.

**Experts stay in control.** In any "why" panel an expert (name + role, remembered on that device) can **verify** a
value, **doubt** it, **correct** it with a note, or mark a warning **handled**; any input can be withdrawn. Inputs are
an append-only audit trail in Neo4j (survive re-imports and live reloads), appear on the tiles with a 👤 badge, and in
both reports. A correction is shown next to what the sources say, never instead of it; if new evidence arrives after
a correction or verification, a "please review" item appears. Nothing is sent, approved or executed.

**Reports.** *Reports* opens a one-page **management report** (status, key figures with certainty and trend, changes
since the last report, open issues, authorities and partners informed, expected milestones and open actions, expert
input, numbered sources) and the **shift handover**; EN/NL/FR, download or print.

**Live data.** Each live incident is a folder `live/<ID>/` with `incident.json`, a roster, the usual channel folders
(drop Teams/WhatsApp/e-mail exports in) and an `api/` inbox. The server watches the folders (every 5 s) and rebuilds the
incident in the graph when anything changes; the UI shows it with a red LIVE dot and follows the newest message.
```powershell
python -m crisisgraph.live simulate --scenario SYN-2027-S2 --speed 30      # replay S2 as if it happened now
python -m crisisgraph.live new LIVE-2027-001 --name "Storm north" --roster path\to\roster.csv
# connectors push messages (token from .env: CRISISGRAPH_INGEST_TOKEN)
curl -X POST http://127.0.0.1:8000/api/live/LIVE-2027-001/messages -H "X-Ingest-Token: <token>" ^
     -H "Content-Type: application/json" -d "{\"text\":\"Courcelles 380 kV back in service\",\"sent_at\":\"2027-03-01T10:05:00+01:00\",\"source\":\"teams\",\"author\":\"Michiel De Smet\"}"
```
**Devices.** The main screen adapts to laptop, tablet (single column, sticky timeline) and phone (map, facts, warnings,
question box; panels open full-screen). Tested at 1600×950, 820×1180 and 390×844.

**Deploying.** `docker compose up -d --build` starts Neo4j and the app (both bound to 127.0.0.1); then
`docker compose run --rm app python -m crisisgraph.build`. Mount `data/` and `live/`; keep `.env` (secrets) out of git.
For a shared deployment put a reverse proxy with single sign-on in front of port 8000 and use the local AI provider.
(The Dockerfile and compose file were written but not run on the development laptop, where Docker was not started.)

## Grid & market context (add-on)

One expandable card on the main screen (Situation), between the key facts and "Needs attention". It answers two
questions side by side, each with its own clock:

* **Exercise replay** (default, offline): what the exercise sources established by the replay time — imports (claim
  history), FCR/aFRR/mFRR activations or requests, frequency readings stated in messages, EMS/SCADA status (as an
  exercise source label), and neighbouring TSOs *only* when the roster and a cited exchange name them. Rewinding the
  clock restores the earlier state.
* **Public market context** (opt-in in the card): Elia Open Data on the real wall clock, read by a backend worker and
  cached in Neo4j under its own label (`:CGPublic`) — never mixed into exercise facts, statuses, priorities, conflicts,
  team records or published statements.

| Dataset | What is shown | Notes |
| --- | --- | --- |
| ODS164 | Downward balancing bids (aFRR, mFRR) for the quarter-hour containing *now* (inclusive start, exclusive end): bids, offered MW, bid-price range €/MWh, change vs previous ¼h | Whole interval paged before any total; "Partial coverage" withholds totals; day-ahead rows never selected; cumulative volumes never summed; distinct bids kept |
| ODS160 | Physical flow on the 5 borders (FR, NL, DE, LU, GB via Nemo Link), one common ¼h, change vs previous ¼h | Positive = Belgium exports (Elia's convention); zero ≠ missing; missing row = "No observation for this interval" (+ last known, separately dated); no total without full aligned coverage |
| ODS161 | Indicative minute imbalance price | Non-validated; not the settlement price |
| ODS169 | System imbalance and ACE | Non-validated minute values |
| ODS057 | Measured frequency with its age | Published daily; 50 Hz shown as nominal |

Each source shows **Fresh / Cached / Stale / Unavailable / Not configured**, retrieval time, the dataset page, the
Elia Open Data Licence and the credit "Elia Transmission Belgium SA". A failed refresh never shows as zero. Requests
carry only dataset ids and time filters. Flow-direction reversals become informational watch items (no invented
thresholds). News fact-checking compares headline claims with ODS160 (Reported / Corroborated / Conflicting /
Insufficient evidence; republished copies count once) — only for configured feeds (`CRISISGRAPH_NEWS_FEEDS`).
The handover and management report get a short **Context at handover** (exercise only); public figures appear only
in an explicitly selected, separately dated appendix (checkbox in *Reports*).

`CRISISGRAPH_PUBLIC=fixture` (default) uses a synthetic, offline stand-in labelled "Synthetic example";
`elia` uses the live API; `off` shows "Not configured".

**Feed status on the development laptop (10 Dec 2026):** ODS164, ODS160, ODS161, ODS169 and ODS057 returned real
records (`CRISISGRAPH_PUBLIC=elia`); the GB row of ODS160 was typically one ¼h behind the others; ODS057 was ~1.5 days
old (daily publication). Synthetic fixtures: all five datasets in tests and offline mode, plus news. Not configured:
news feeds, neighbouring-country prices, congestion notices, weather, solar/wind/nuclear and geopolitical sources.

**Mac launch** (Python 3.11+, Neo4j running locally):
```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env            # set NEO4J_PASSWORD; CRISISGRAPH_PUBLIC=fixture (offline) or elia
python3 -m crisisgraph.build --no-ai && python3 -m crisisgraph.api     # then open http://127.0.0.1:8000
```

**Two-minute jury walkthrough**
0. *(Innovation, actionability)* Substation fire, drag to **10:20**: "National Crisis Centre may have missed an update".
   At **10:30** it publishes the old number: the warning came ten minutes before the mistake.
1. *(Relevance, reliability)* Winter storm, drag to **18:31**: "National Crisis Centre says planned power cuts have started"
   (the Elia control room says prepared, not started). Step to **18:33**: it clears after NCCN's 18:32 correction; the history keeps both.
2. *(Actionability, usability)* Open **Grid & market context → Exercise replay**: imports 3.1 GW (was 900 MW),
   reserves, EMS back-up, and RTE/TenneT/Creos only because cited messages name them. Each row opens its source.
3. *(Innovation, reliability)* Switch to **Public market context** → *Show*: both clocks are visible. Read one bid
   interval (e.g. 13:00–13:15, "Complete", aFRR/mFRR offered MW and price range; "offered ≠ activated").
4. *(Reliability, security/privacy)* Open the ODS160 source line: dataset page, licence, query, retrieval time.
   Explain direction: "France −1,280 MW → Belgium imports 1,280 MW"; GB "No observation for this interval".
5. *(Scalability/maintainability)* Drag the replay back to 15:00: the exercise tab changes, the public clock does not —
   rewinding affects only the exercise. Reports → tick the public appendix: it is added separately dated.

## How it works

```
data/ (or the ZIP) ─► adapters (12 channels) ─► MessageEvents ─► rule-based claim extraction (EN/NL/FR)
      ─► forward-only analysis (supersedes / conflicts / corroborates, incidents, deliveries, acks, actions, reporting)
      ─► Neo4j (:CG nodes, every node/edge has time t)  ─► as-of Cypher queries ─► FastAPI ─► React + MapLibre
```

**Graph model (Neo4j).** `(:Message)` is one record from any channel. `(:Claim)-[:EVIDENCED_BY]->(:Message)` with the
exact span. `(:Claim)-[:ABOUT]->(:Site|:Circuit|:Topic)`, `[:CANDIDATE]` for ambiguous names.
`(:Claim)-[:SUPERSEDES|CONFLICTS_WITH|CORROBORATES|REPEATS {t, reason, resolved_t}]->(:Claim)`.
`(:Message)-[:SENT_BY|DELIVERED_TO {evidence, reach}]->(:Party)`, `(:Party)-[:ACKNOWLEDGED]->(:Message)`,
`(:Claim)-[:PART_OF]->(:Incident)-[:CONCERNS]->(:Site|:Circuit)`, `(:Action)-[:OWNED_BY]->(:Party)`,
`(:Report)-[:TO]->(:Party)`, `(:Circuit)-[:CONNECTS]->(:Site)` for the synthetic grid. Scenarios never share an edge.

**No future leakage.** Relations are derived by walking each fact forward in time; each carries the time `t` it became
derivable. Every query filters `t <= as_of`; a later resolution is only shown once the replay clock has passed it.

**Claims.** One statement about one thing: subject (site, circuit or topic), predicate, value (+unit, range), modality
(observed / estimate / forecast / worst-case / planned / …), polarity, reported time, valid-from time when stated,
qualifiers (question, hearsay, reported speech, speech-to-text, draft, secondary source, approximate). Questions,
quotes of other people's claims, hearsay and ambiguous asset names are kept as evidence but never counted as facts.

**Current value and confidence.** For each fact the "current reference" is the latest value from the most
authoritative source for that kind of fact (authority is per predicate: DSOs for customer counts, the fire brigade for
fires, CCB for cyber qualification, CCP/NCC for grid state…). Explicit corrections and estimate→reported refinements
supersede; a different value from a weaker source is a conflict, never a silent replacement. Confidence is a
transparent 0–100 heuristic: role 35 %, evidence 25 %, freshness 20 %, independent corroboration 20 %, with the
missing indicators listed. It is not a probability.

**Local and offline.** Only the local Neo4j is contacted (URIs must be localhost). An optional local model
(Ollama-compatible, e.g. Qwen/Mistral) can phrase answers or propose extra claims; its output is schema-validated,
must be grounded in the exact text, is cached, and falls back to rules when unavailable. The demo runs rule-only.

## Verification (measured on this machine, 9 Dec 2026)

`python -m crisisgraph.verify`: **21 of 22 checks pass**; the one failure is reported, not hidden.

| Check | Result |
| --- | --- |
| ZIP integrity, file coverage | 309 entries, CRC OK, identical to `data/`; 105 / 107 / 90 files per scenario all accounted for (parsed or reference); 0 problems |
| Idempotent import, unique ids | re-import gives identical counts; 0 duplicate ids |
| Traceability | 100 % of claims link to message, file and locator; every span is the exact original text |
| Correction fixtures | S1 18:32 prepared vs activated · S1 offshore 1.9 GW vs 2.8 GW installed · S2 10:52 one fire / 525,000 · S3 13:58 1.1 GW observed vs 2.5 GW worst case, attack not confirmed — all pass, history retained |
| Isolation | 0 cross-scenario edges; 0 future records at 15 random replay times; evidence cannot be opened before its time; no export-time action status shown early |
| Awareness rules | addressed/broadcast/public never shown as received; acks/receipts only with explicit evidence |
| Safety | only POST is the read-only question endpoint; no send/approve/assign/control route; no non-local connection while computing every view |
| Performance | cold overview 0.06–0.09 s, new replay time ≤ 0.07 s (local Neo4j, laptop) |
| Extraction — tuning set (42 records, rules adjusted on it) | precision 0.97, recall 0.93, F1 0.95 (optimistic) |
| Extraction — **held-out set** (30 records, labelled before scoring, rules frozen) | **precision 0.91, recall 0.38, F1 0.54 — recall target (≥ 0.80) not met** |

Held-out misses are mostly statuses written as nouns before the asset ("perte des liaisons 220.142 et 220.143"),
statuses implied in summary tables ("expected recovery time: weeks"), "fed via", false alarms without a security word
("rien constaté") and "1 100 MW" written with a space. FR recall is weakest (0.10 on the held-out set). These are the
next rules to add, after which a new held-out sample must be labelled. Tests: `python -m pytest` → 46 passed
(unit, Neo4j integration and an Edge browser smoke test).

Graph sizes: S1 564 messages / 209 claims / 22 incidents; S2 542 / 239 / 20; S3 508 / 124 / 22 (≈ 2,200–2,500
relationships each).

## Demo script (≈ 8 minutes)

Fastest: open http://127.0.0.1:8000 and press **▶ Guided demo** (Substation fire, about 2 minutes, auto-advances;
pause, back and next at any time). The manual script below uses **Full analysis** (analyst view) for depth.

1. In Full analysis, S1 at 13:45. Press ▶ at 10 min/s; watch the attention feed fill.
2. Stop at 15:10 (S1). Conflicts: offshore loss 2.8 GW was corrected to 1.9 GW at 15:05 ("2.8 GW is installed").
   Move to 18:20: FOD Economie still says 2.8 GW → open conflict "repeats a figure corrected at 15:05"; CCC's 17:00
   e-mail with 2.8 GW shows as resolved at 17:25, when CCC itself switched to 1.9 GW. The 83,000 newspaper figure vs
   38,000 (Fluvius) is open too.
3. 18:31: NCCN "tranche 7 activated" vs CCP "prepared, NOT activated" — open conflict. 18:33: resolved by NCCN.
4. Team awareness at 18:31: who has 1.9 vs 2.8 GW; "addressed" is not "received"; acknowledgments shown only when explicit.
5. Switch to S2, 10:40: Map — Pepingen, Courcelles, Brussels-Sud; click an asset → statuses, confidence breakdown, history.
   Overview: NCCN still has "650,000" and "two fires"; 10:53 both resolved.
6. Handover at 10:53 in NL; Ask "Hoeveel branden zijn er?" and "Qui sait que 525.000 clients sont touchés ?" — cited.
7. S3, 13:57: PV 1.1 GW observed vs 2.5 GW worst case reported as observed by NCCN; cyber attack "not confirmed" (CCB)
   vs Cabinet tweet. Jabber/WhatsApp backup traffic during the IT outage is in the evidence like any other channel.
8. Data quality: import coverage, time anomalies (e.g. S3 "notified 11:18" written at 11:14), verification report.

## Layout

```
crisisgraph/
  adapters/, ingest.py, schema.py, context.py, roster.py, timeparse.py, textutil.py, office.py   ingestion (12 channels)
  grid.py        synthetic grid: names, aliases, circuits, mentions in text
  claims.py      rule-based multilingual claim extraction (EN/NL/FR), corrections, acknowledgments
  analysis.py    forward-only relations, authority, incidents, deliveries, acks, actions, reporting
  store.py       Neo4j schema, loader, as-of Cypher queries
  service.py     as-of views: facts, confidence, conflicts, priority, awareness, actions, reporting, map, quality
  brief.py       handover brief and cited Q&A
  llm.py         optional local model provider (Ollama-compatible), validated and grounded
  api.py         FastAPI (read-only) + serves frontend/dist
  build.py       import CLI (ZIP check, coverage manifest)
  verify.py      verification report
frontend/        React + TypeScript + Vite + MapLibre (offline style)
tests/           unit, Neo4j integration, browser smoke; fixtures/devset.json, fixtures/heldout.json
answer_key/      our own S2 answer-key format and draft (not the jury's)
```

## Not in scope / next

Live messaging, approval workflows, task assignment, grid control and automated legal determinations are out of scope
by design. Next: the held-out recall gaps above, a second annotator for the labelled sets, multilingual embeddings for
paraphrase matching, role-based access, and secure ingest from authorised offline exports.
