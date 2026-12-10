# Crisis Graph

**One crisis, one consistent picture, every team informed.**

When the power grid is in trouble, everybody is talking at once: e-mails, calls, chats, logbooks, in three languages.
Crisis Graph reads it all, shows what is going on, and warns when somebody has the wrong information or was never told.

[![Demo video: Crisis Graph follows a substation fire minute by minute](docs/images/demo.webp)](<pitch/Demo video.mp4>)

*The real app in 93 seconds. [Open the full-quality video](<pitch/Demo video.mp4>)*

| I want to... | Go to |
| --- | --- |
| Understand what it does and why it matters | [In plain words](#in-plain-words) (2 minutes) |
| Run it | [Get it running](#get-it-running) |
| Understand or change the code | [For developers](#for-developers) |
| Present it | [Pitch deck](pitch/index.html) and [demo script](docs/DEMO.md) |

Built for Elia's Grid Infrastructure Haickathon 2026, Challenge 3 "Crisis Response Intelligence". All crisis messages are
made up for the exercise.

---

## In plain words

### The problem

In a crisis the information is usually there, but not everybody has it. One team works with a number that another team
corrected half an hour ago. Somebody writes "we must tell the fire brigade", and nobody does. People find out too late.

### What it looks like in practice

Two moments from the substation fire exercise. This is the screen at 08:40:

![Crisis Graph during a substation fire: a map of Belgium, the key facts, and a warning that the fire brigade may not have been told](docs/images/screen.png)

| | What happened | What Crisis Graph does |
| --- | --- | --- |
| **Safety** | At 08:35 a high-voltage line 600 m from the fire is switched on again. The fire brigade is only told at 09:15, **40 minutes later**. | Shows an urgent warning by 08:36: "The fire brigade may not have been told." |
| **Trust** | At 10:00 the number of customers affected turns out to be 525,000, not 650,000. At 10:30 the National Crisis Centre still reports 650,000. | Warns at 10:20, **before the mistake**: "National Crisis Centre may have missed an update." |

### What you get

- **The situation in two sentences**, with the key facts and a map.
- **Warnings that help you act**: what is wrong, why it matters and what to check.
- **Proof for everything**: click any fact to read the original message.
- **A timeline you can rewind**: see what was known at any moment.
- **Answers to your questions** in English, Dutch or French.
- **Ready-made reports as PDF**: a short report for management and a handover for the next shift, in English, Dutch or French.
- **An energy outlook** with real Elia data: can neighbouring countries help, and what if wind, sun or gas runs out?

### What people ask us

**Does it make decisions?** No. It informs, people decide. It never sends a message, gives an order or touches the grid.

**Can I trust it?** It shows the source of every fact and says when something is uncertain. In our test on messages it had
not seen, 93% of the facts it reported were right, but it found only about half of the facts that were there. It supports
the crisis team; it does not replace reading. [All results](docs/VERIFICATION.md)

**Is our data safe?** It runs on your own computer. The AI is optional: use one on your own machine, or Google's, which
means the messages are sent to Google. The screen always shows whether AI is on.

**Is it ready for a real crisis?** Not yet. It is a working demonstrator on three made-up crises. Real use needs sign-in,
links to Elia's own systems and testing on more crises.

---

## Get it running

You need [Python 3.11+](https://www.python.org/downloads/), [Node 20+](https://nodejs.org/) and
[Neo4j](https://neo4j.com/download/) (a database, running on your computer).

**First time**, in PowerShell from the project folder:

```powershell
# 1. Install
pip install -r requirements.txt

# 2. Make your settings file, then open .env and fill in your Neo4j password
copy .env.example .env

# 3. Build the web app
cd frontend
npm install
npm run build
cd ..

# 4. Load the three exercises
python -m crisisgraph.build
```

**Every time after that:**

```powershell
python -m crisisgraph.api
```

Open <http://127.0.0.1:8000> and press **Guided demo**.

Something not working, or using a Mac? See [Operations](docs/OPERATIONS.md#if-something-is-wrong).

---

## For developers

### How it works

```mermaid
flowchart LR
  A["Messages<br/>12 channels, EN/NL/FR"] -->|adapters| B["Facts<br/>rules, plus optional AI"]
  B -->|compare over time| C[("Neo4j")]
  C -->|as of time t| D["API<br/>FastAPI"]
  D --> E["Web app<br/>React, MapLibre"]
```

1. **Read.** One adapter per channel turns every file into the same `MessageEvent`.
2. **Extract.** Multilingual rules turn messages into claims: subject, value, time, certainty and the exact source text.
3. **Compare.** Walking forward in time: which claim corrects, contradicts or confirms which?
4. **Store.** Messages, claims, parties and their relations go into Neo4j, each with the time it became known.
5. **Show.** Every query asks "what was known at time *t*?", so the timeline can never show the future.

### Design choices

| Choice | Why |
| --- | --- |
| A graph database | The questions are about connections: who said what, who received it, what replaced it |
| Rules first, AI second | Predictable and works offline. AI must quote the message and can never overrule a rule |
| Authority per kind of fact | Grid companies win on customer numbers, the fire brigade on fires. Others raise a conflict, never a silent change |
| Told is not the same as received | Only an explicit confirmation or a logged call counts |
| Public data kept apart | Real Elia data has its own labels and clock and never mixes with the exercise |
| Information only | No endpoint sends, assigns, approves or controls anything; a check guards this |

### Where things are

```
crisisgraph/       Python backend
  adapters/        one reader per channel
  claims.py        messages to facts
  analysis.py      compare facts over time
  store.py         Neo4j
  situation.py     the main screen
  attention.py     warnings: wrong or old values
  gaps.py          warnings: information that did not travel
  ask.py           questions and answers
  pdf.py           reports as PDF
  public/          Elia Open Data, weather, energy outlook
  api.py           web server
frontend/          React + TypeScript web app
data/              exercise dataset and grid (never edit)
answer_key/        our own list of planted problems
tests/             automatic tests
docs/              everything else
pitch/             pitch deck and demo video
```

### Common tasks

| To do | Command |
| --- | --- |
| Install the developer tools | `pip install -r requirements-dev.txt` |
| Run the tests | `python -m pytest` (start the app first to include the browser tests) |
| Check the code style | `python -m ruff check .` |
| Measure quality | `python -m crisisgraph.verify` and `python -m crisisgraph.score_key` |
| Work on the web app | `cd frontend; npm run dev` |
| Browse the API | <http://127.0.0.1:8000/docs> |
| Pack it for another laptop | `python tools/make_release.py` |

| After changing... | Do this |
| --- | --- |
| How messages are read | `python -m crisisgraph.build`, then restart |
| Other Python code | Restart the app |
| The web app | `npm run build` in `frontend/`, then refresh the page |

**Adding a channel:** write a module in `crisisgraph/adapters/` with a `read(ctx)` function that yields `MessageEvent`s, and
register it in `adapters/__init__.py`.

### Quality today

| Check | Result |
| --- | --- |
| Precision / recall on unseen messages | 0.93 / 0.54 (our target was 0.90 / 0.80) |
| Planted problems caught (our own list, not the jury's) | 23 of 26 |
| Facts linked to their exact source text | 100% |
| Automatic tests | 158 pass |

### More

[Architecture](docs/ARCHITECTURE.md) · [Verification](docs/VERIFICATION.md) · [Operations: AI, live data, Docker](docs/OPERATIONS.md) · [Demo script](docs/DEMO.md)

---

Public grid data: Elia Transmission Belgium, Elia Open Data Licence. Weather: Open-Meteo (CC BY 4.0). Borders: Natural Earth.
