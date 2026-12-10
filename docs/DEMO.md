# Demo script

The quickest way is the **Guided demo** button: it tells the substation fire by itself in about two minutes. Below are the
moments to show by hand.

## Two minutes

| Scenario and time | Say | Point at |
| --- | --- | --- |
| Substation fire, **08:40** | "A line is live again and nobody has told the firefighters." | The red warning; open the original message |
| **10:20** | "The Crisis Centre still has 650,000. The real number is 525,000." | The warning, ten minutes before they publish the wrong number |
| **10:40** | "Now it happened. Two wrong numbers are out." | Both values and their sources |
| **10:53** | "They corrected it, and the warning is gone." | The bottom line: no conflicting information |
| Ask | "Hoeveel klanten zijn getroffen?" | The answer in Dutch, with sources |

## If there is more time

| Scenario and time | What it shows |
| --- | --- |
| Winter storm, **18:31** then **18:33** | The Crisis Centre says power cuts have started; the control room says prepared, not started. Solved two minutes later |
| Cyber and sabotage, **13:40** | Two places with almost the same name; a cyber attack announced too early; a worst case (2.5 GW) reported as real (1.1 GW) |
| Energy outlook | Real data: can the neighbours help, and what if everything runs out? Say clearly that this is not exercise data |
| <http://127.0.0.1:8000/?view=analyst#quality> | Only if the jury asks about quality: our own test results, including what it misses |

## By jury criterion

| Criterion | Show |
| --- | --- |
| Actionability | 08:40: who to tell, and why |
| Relevance | Three different crises, the same screen |
| Reliability | Click any number to see its source; our test results in [VERIFICATION.md](VERIFICATION.md) |
| Innovation | 10:20: warns before the mistake |
| Usability | Drag the timeline; ask in Dutch or French |
| Security and privacy | Information only; AI can run locally |
| Scalability | Any new channel is one small reader; live incidents |

## Before you start

1. Neo4j is running and <http://127.0.0.1:8000> opens.
2. Scenario: Substation fire. Browser in full screen.
3. No internet? Everything except the live energy data works. The video in [pitch/](../pitch/) is the backup.
