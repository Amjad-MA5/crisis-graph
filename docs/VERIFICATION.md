# Verification

Measured on 10 December 2026 on a laptop. Run it again with `python -m crisisgraph.verify`; the report is also in the app,
at <http://127.0.0.1:8000/?view=analyst#quality>.

**21 of 23 checks pass.** The two that fail are the targets for how many facts are picked up from unseen messages.

## Reading facts from messages

Precision: of the facts it reports, how many are right. Recall: of the facts in the messages, how many it finds.
Our targets were 0.90 and 0.80.

| Sample | Precision | Recall |
| --- | --- | --- |
| Messages we tuned the rules on (42) | 0.90 | 0.93 |
| **Messages set aside for testing (30)** | **0.93** | **0.54** |
| The same, with AI | 0.94 | 0.58 |

So: what it reports is usually right, and it misses almost half. A missed fact is still in the messages and can be found
by searching or asking. Typical misses are statuses written as nouns ("perte des liaisons 220.142 et 220.143") and
statuses implied in a table.

## Catching the planted problems

`python -m crisisgraph.score_key` checks the warnings against our own list ([plants.json](../answer_key/plants.json)):
**23 of 26 caught** before people solved them. Not caught:

- the explosion rumour at Herstal (storm);
- an outdated BE-Alert overview;
- crews told late that a line was earthed (cyber).

We made this list and tuned the warnings on the same exercises, so expect a lower score on a new crisis. The jury's own
answer key has not been used.

## Everything else

| Check | Result |
| --- | --- |
| Every file read | 302 of 302, 0 problems, 1,614 messages |
| Every fact links to its exact source text | 628 of 628 |
| No record from the future | 0 found at 20 random moments |
| Scenarios kept apart | 0 links between them |
| Key corrections shown at the right minute | All 4 test cases |
| "Addressed" never shown as "received" | Pass |
| No way to send, approve or control | Pass |
| No outside connection while computing the crisis view | Pass |
| Opening a scenario | 0.14 s at worst |
| Importing twice gives the same result | Pass |
| Automatic tests | 158 pass |

## Limits

- The samples are small and labelled by us, not by an independent person.
- Rules cover outages, fires, customers, power losses, imports, load shedding, cyber, security and expected repair times.
  Other facts can be searched but are not compared.
- Somebody acting on information without confirming it shows as "no proof of receipt".
- With Gemini switched on, exercise text goes to Google, and its proposals vary between runs.
- Docker files are written but were not run on this laptop.

## Next

1. Better recall on unseen messages, tested on a new sample labelled by somebody else.
2. Matching facts that are worded differently.
3. Sign-in and roles.
