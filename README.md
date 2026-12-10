# Crisis Graph

**One crisis, one consistent picture, every team informed.**

In a grid crisis, information arrives through a dozen channels in three languages, and people end up working with
different numbers. Crisis Graph reads all of it, builds one picture with the source behind every fact, and warns when
somebody has wrong or old information, or was never told.

Built for Elia's Grid Infrastructure Haickathon 2026, Challenge 3 "Crisis Response Intelligence". All crisis data is the
synthetic exercise data provided for the challenge.

> **Information only.** The app never sends a message, assigns a task, approves anything or controls the grid.
> It shows what is known, how sure that is, and what a person could check.

## Start it

You need Python 3.11+, Node 20+ and a local [Neo4j](https://neo4j.com/download/) that is running.

**Once**

```powershell
pip install -r requirements.txt
copy .env.example .env                                  # then fill in NEO4J_PASSWORD
cd frontend; npm install; npm run build; cd ..          # build the web app
python -m crisisgraph.build                             # load the three exercises into Neo4j
```

**Every time**

```powershell
python -m crisisgraph.api
```

Open <http://127.0.0.1:8000> and press **Guided demo**. On a Mac use `python3`, `cp` and `&&`; Docker, AI and live data
are explained in [docs/OPERATIONS.md](docs/OPERATIONS.md).

## What you see

| On screen | What it answers |
| --- | --- |
| Bottom line | What is going on, in one or two sentences |
| Key facts and map | How bad is it, where, and how sure are we |
| Needs attention | Who has a wrong or old number, who may not have been told, what to check |
| Timeline | What did we know at 10:20? Drag it and everything goes back to that moment |
| Question box | Ask in English, Dutch or French; every answer shows its sources |
| Reports | A one-page management report and the shift handover |
| Energy outlook | Real public data: the week ahead, help from neighbours, what if energy sources run out |
| Full analysis | Every fact, conflict, team and action, for specialists |

Click anything to see why it is believed and to open the original message.

## How it works

```mermaid
flowchart LR
  A["Messages<br/>12 channels, EN/NL/FR"] --> B["Facts<br/>read by rules, helped by AI"]
  B --> C["Compare over time<br/>corrected, conflicting, confirmed"]
  C --> D[("Neo4j graph")]
  D --> E["One screen<br/>as of any moment"]
```

- **Every fact has a source**: the exact words, message and time.
- **No looking ahead**: at 10:20 the app only knows what was known at 10:20.
- **AI proposes, rules verify**: an AI fact must quote the message and can never overrule a stated fact.
- **Can stay in-house**: AI is optional and can run on a local machine.

More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## How reliable is it

| Check | Result |
| --- | --- |
| Facts it picks up that are right (messages it had not seen) | 93% |
| Facts in those messages it picks up | 54%, our main thing to improve |
| Planted problems it warns about (our own list, not the jury's) | 23 of 26 |
| Facts that link to their exact source text | 100% |

How this was measured, and what it misses: [docs/VERIFICATION.md](docs/VERIFICATION.md).

## Where things are

| Folder | What is in it |
| --- | --- |
| [crisisgraph/](crisisgraph/) | The app: reading messages, finding problems, the API |
| [frontend/](frontend/) | The web app (React) |
| [data/](data/) | The exercise dataset and grid (never edited) |
| [answer_key/](answer_key/) | Our own list of planted problems, used to check the warnings |
| [tests/](tests/) | Automatic tests |
| [docs/](docs/) | [Architecture](docs/ARCHITECTURE.md) · [Verification](docs/VERIFICATION.md) · [Operations](docs/OPERATIONS.md) · [Demo script](docs/DEMO.md) |
| [pitch/](pitch/) | Slides, demo video and Q&A sheet |
| [tools/](tools/) | Pack the app for another laptop |

`data/processed/`, `live/` and `release/` are made by the app and stay out of git.

## Working on it

```powershell
pip install -r requirements-dev.txt
python -m ruff check .                # code style
python -m pytest                      # tests (start the app first to include the browser tests)
python -m crisisgraph.verify          # full verification report
python -m crisisgraph.score_key       # which planted problems are caught
```

After changing `frontend/`: `npm run build`. After changing how messages are read: `python -m crisisgraph.build`.
Restart the app after any Python change.

## Credits

Exercise data: Elia Haickathon 2026 (synthetic). Public grid data: Elia Transmission Belgium, under the Elia Open Data
Licence. Weather: Open-Meteo (CC BY 4.0). Borders: Natural Earth.
