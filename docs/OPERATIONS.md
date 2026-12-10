# Operations

Running, configuring and moving Crisis Graph. Settings live in `.env`; [.env.example](../.env.example) lists them all.
Never commit `.env`.

## Commands

| To do | Command |
| --- | --- |
| Start the app | `python -m crisisgraph.api` |
| Load or reload the exercises | `python -m crisisgraph.build` (one of them: `--only S2`; without AI: `--no-ai`) |
| Check the dataset against its ZIP | `python -m crisisgraph.build --zip "C:\path\to\dataset.zip"` |
| Clear the graph | `python -m crisisgraph.build --reset` (only removes this app's own data) |
| Is it running? | <http://127.0.0.1:8000/api/health> |
| API documentation | <http://127.0.0.1:8000/docs> |
| Open at a moment | <http://127.0.0.1:8000/?s=SYN-2027-S2&t=10:40> |
| Work on the web app | `cd frontend; npm run dev`, then <http://localhost:5173> |

## On another laptop

```powershell
python tools/make_release.py          # makes release/crisis-graph-<date>.zip
```

The ZIP includes the built web app, so Node is not needed. Unzip it, then: install requirements, fill in `.env`, run
`crisisgraph.build`, run `crisisgraph.api`. On a Mac:

```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env                  # fill in NEO4J_PASSWORD
python3 -m crisisgraph.build --no-ai && python3 -m crisisgraph.api
```

## AI

| `CRISISGRAPH_LLM` | Meaning |
| --- | --- |
| `rules` | No AI, fully offline (default) |
| `gemini` | Google Gemini; also set `GEMINI_API_KEY`. **Exercise text is sent to Google**; the app shows this at the top |
| `ollama` | A model on this machine. Use this in Elia's own environment |

Run `python -m crisisgraph.build` after switching. Results are kept in `data/processed/ai_cache.sqlite`.

## Public data and weather

| `CRISISGRAPH_PUBLIC` | Meaning |
| --- | --- |
| `fixture` | A made-up offline example, labelled as such (default) |
| `elia` | Real Elia Open Data and Open-Meteo weather |
| `off` | Switched off |

Requests contain only dataset names, public locations for the weather, and times; never anything from the exercise. A source
that does not answer is shown as unavailable, never as zero. Without internet, "what if sources run out" still works from
`data/reference/energy_reference.json` (rebuild: `python -m crisisgraph.public.energy_reference`).

| Dataset | Shown as |
| --- | --- |
| ODS002, ODS086, ODS210 | Demand, wind and sun forecasts |
| ODS160 | Flows with neighbours. Plus means Belgium exports |
| ODS202 | Power plants that are out |
| ODS164 | Bids to reduce production. Offered is not the same as used |
| ODS161, ODS169, ODS057 | Imbalance price, system imbalance, frequency. Not validated by Elia |

## Live incidents

Each live incident is a folder in `live/`. The app checks it every 5 seconds and updates the screen.

```powershell
python -m crisisgraph.live simulate --scenario SYN-2027-S2 --speed 30     # an exercise as if it happens now
python -m crisisgraph.live new LIVE-2027-001 --name "Storm north" --roster path\to\roster.csv
python -m crisisgraph.live status
```

Drop channel exports into the folder, or push messages in (set `CRISISGRAPH_INGEST_TOKEN` first):

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/live/LIVE-2027-001/messages -H "X-Ingest-Token: <token>" -H "Content-Type: application/json" --data "@message.json"
```

```json
{"text": "Courcelles 380 kV back in service", "sent_at": "2027-03-01T10:05:00+01:00", "source": "teams", "author": "Michiel De Smet"}
```

## Docker

Written but not yet tested.

```powershell
docker compose up -d --build
docker compose run --rm app python -m crisisgraph.build
```

Both services are only reachable from the machine itself. To share the app, put a reverse proxy with single sign-on in front
of port 8000 and use local AI.

## If something is wrong

| You see | Do this |
| --- | --- |
| Page does not open | Start the app again; check that Neo4j is running |
| "Unauthorized" from Neo4j | Check `NEO4J_PASSWORD` in `.env` |
| No scenarios | `python -m crisisgraph.build` |
| "PDF support is missing" | `pip install -r requirements.txt` |
| A change does not show | Python: restart. Web app: `npm run build`, then reload. Reading messages: `crisisgraph.build` |
| Port 8000 in use | Another copy is running. Close it, or set `CRISISGRAPH_PORT` |
