# Architecture

How Crisis Graph turns messages into one picture, and where to find each step in the code.

```mermaid
flowchart TD
  A["data/ or live/"] --> B["adapters/: one reader per channel"]
  B --> C["MessageEvents: one format for everything"]
  C --> D["claims.py: rules read facts (EN/NL/FR)"]
  C --> E["ai_extract.py: AI proposes extra facts (optional)"]
  D --> F["analysis.py: compare facts over time"]
  E --> F
  F --> G[("Neo4j, label :CG")]
  G --> H["service.py: what was known at time t"]
  H --> I["situation.py, attention.py, gaps.py"]
  H --> J["ask.py, handover.py, report.py"]
  I --> K["api.py and the web app"]
  J --> K
  L["public/: Elia Open Data and weather"] --> M[("Neo4j, label :CGPublic")]
  M --> K
```

## Code map

**Reading messages**

| File | Job |
| --- | --- |
| `adapters/` | One reader per channel: EECOMM, logging workbook, Teams, WhatsApp, Jabber, e-mail, calls, transcripts, press, social, forms, notes, live inbox |
| `ingest.py`, `schema.py`, `context.py` | Run the readers; the one message format; the scenario around it |
| `roster.py`, `grid.py`, `names.py` | Who is who; which substation or line is meant; plain names for people |
| `timeparse.py`, `textutil.py`, `office.py` | Small helpers: times, text, Office files |

**Understanding them**

| File | Job |
| --- | --- |
| `claims.py` | Reads facts with rules, and recognises questions, hearsay, estimates, corrections and acknowledgments |
| `llm.py`, `ai_extract.py` | Optional AI (Gemini or local) and its guards |
| `analysis.py` | Works out which fact replaces, contradicts or confirms which; incidents, deliveries, actions, reporting |
| `pipeline.py`, `build.py`, `store.py` | Run all steps for a scenario; import command; Neo4j |

**Showing it**

| File | Job |
| --- | --- |
| `service.py` | Everything known at a given moment: facts, confidence, conflicts, who has what |
| `situation.py` | The main screen: bottom line, key facts, what changed, why a fact is believed |
| `attention.py`, `gaps.py` | The warnings. `attention.py`: wrong and old values. `gaps.py`: information that did not travel |
| `wording.py` | Plain words for facts |
| `ask.py`, `handover.py`, `report.py` | Questions, shift handover, management report |
| `pdf.py`, `fonts/` | The same reports as a PDF |
| `experts.py`, `live.py`, `exercise_context.py` | Expert input, live incidents, grid context from the exercise |
| `public/` | Real Elia data, weather and the energy outlook |
| `api.py`, `config.py` | Web server; settings from `.env` |

**Checking it**: `verify.py`, `score_key.py`, `answer_key.py` (see [VERIFICATION.md](VERIFICATION.md)).

**Web app** (`frontend/src/`): `simple/` is the app people see. `pages/` and `components/` are a detailed view for
developers, with no button in the app: open it with `?view=analyst` in the address.

## Rules the code must keep

1. **No looking ahead.** Facts are compared walking forward in time. Every relation carries the time it became known and
   every query filters on `t <= as_of`.
2. **A weaker source never silently replaces a stronger one.** Each kind of fact has its own order of authority: grid
   companies for customer numbers, the fire brigade for fires, the cyber centre (CCB) for cyber, Elia's control room for
   the grid. A different value from a weaker source becomes a conflict.
3. **Questions, quotes, hearsay and unclear place names are kept as evidence, never counted as facts.**
4. **Being addressed is not the same as having received.** Only an explicit acknowledgment or a logged call counts.
5. **Never conclude that something is safe or energised** from the grid layout or from silence.
6. **Public data and exercise data never mix.** Separate labels, separate clocks.
7. **Information only.** No endpoint sends, assigns, approves or controls anything.

## What is in the graph

| Node | Meaning |
| --- | --- |
| `Message` | One record from any channel |
| `Claim` | One statement about one thing, with its value, time and exact text |
| `Party` | A team, organisation or person |
| `Incident`, `Action`, `Report` | Grouped events; who said they would do what; notifications to authorities |
| `Site`, `Circuit`, `Topic` | Substations, lines, and subjects without a place (customers, solar loss) |
| `Annotation` | Expert input; survives re-imports |

Main relations: `EVIDENCED_BY`, `ABOUT`, `SUPERSEDES`, `CONFLICTS_WITH`, `CORROBORATES`, `REPEATS`, `SENT_BY`,
`DELIVERED_TO`, `ACKNOWLEDGED`, `PART_OF`, `CONCERNS`, `OWNED_BY`. Scenarios never share a relation.

## Confidence

A number from 0 to 100: source's role 35%, strength of evidence 25%, freshness 20%, independent confirmation 20%. The app
lists what is missing. It is a rule of thumb, not a probability.

## Keeping AI in check

- It reads only messages in which the rules found nothing, or that a question brought up.
- Every fact must quote the message word for word, contain its own numbers, and name a place that exists on the grid.
- It may fill a gap or agree. It can never overrule a rule-based fact or raise a conflict.
- Answers must have sources; figures that were corrected, or that appear in no source, are blocked.
- Everything it produces is labelled. Without AI the app still works.
