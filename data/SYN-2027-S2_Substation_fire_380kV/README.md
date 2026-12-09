# SYN-2027-S2 — Transformer fire at a 380 kV substation, large outage and step-by-step restoration

[SYNTHETIC – EXERCISE // OEFENING // EXERCICE]

**Everything in this folder is synthetic.** People, phone numbers, e-mail addresses, customers, hospitals and news outlets are fictional. Public bodies (NCCN, FOD Economie, DSOs, Infrabel, fire and police zones, the Governor's crisis cell, neighbouring TSOs) are named for realism only — none of these messages were ever written by them. Station and line names come from the synthetic grid in `../grid/` and do not correspond to real Elia assets.

## Starting situation (Thursday 11 February 2027, 07:35)

- Normal winter morning, morning peak building up (about 11.8 GW national load), dry weather, light easterly wind.
- Maintenance is ongoing on the 380 kV circuits 380.231/232 Dilbeek - Sint-Pieters-Leeuw-West (both open).
- At 07:38 the national dispatching receives a transformer alarm in a 380 kV substation. What follows is a large outage touching Brussels, Flemish Brabant and Hainaut, and a restoration that lasts until early afternoon.
- The crisis runs from about 07:40 to 13:00.

## What you get

| Folder / file | What it is |
|---|---|
| `eecomm/` | Successive exports (PDF) of the central crisis tool EECOMM. Each cell overwrites its section, so every version is a snapshot. |
| `logging/Crisis_Logging_*.xlsx` | Detailed logging workbook of the crisis cells and regional cells: one tab per incident, an `ACTIES` action list and an `overview`. Mixed time formats, NL/FR/EN, hidden rows and tab colours are part of the realism (blue = South, green = solved). |
| `teams/*.json` | Teams channel exports (one file per channel). |
| `whatsapp/*.txt` | WhatsApp group exports (Android format) with field staff and partners. |
| `email/*.eml` | E-mails (open with any mail client or parse as RFC 822). |
| `calls/*.txt` | Call notes written by secretaries during phone calls. |
| `transcripts/*.txt` | Unedited speech-to-text transcripts of briefing rounds in the main crisis room. |
| `press/` | Press releases (.docx, published or draft) and articles from fictional news outlets (.html). |
| `social/` | Social media monitoring export (official and public posts) and the internal SMS broadcast log. |
| `forms/` | Notification forms exchanged with NCCN (.docx). |
| `notes/` | Whiteboard notes and exports of the synoptic post-its. |
| `roster_crisis_contacts.csv` | Fictional contact list: who has which role, in which cell, for which organisation. |

Every message carries a time (Europe/Brussels, CET) and a sender. Use `roster_crisis_contacts.csv` to resolve sender names to roles and cells. Locations can be placed on the map with `../grid/stations.csv`, `../grid/circuits.csv` and `../grid/Belgium_synthetic_named.geo.json` (station names and line numbers such as `220.142` are in the GeoJSON properties).

Expect what you would see in a real crisis: duplicates, different languages for the same fact, figures that are corrected later, partners who are not told everything, and contradictions. An answer key exists, but it is held by the jury.
