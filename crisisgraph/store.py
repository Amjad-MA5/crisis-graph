"""Neo4j graph store: schema, loading and as-of Cypher queries.

Every node carries the label :CG (so a reset only ever touches CrisisGraph data) and a
`scenario` property (except the shared synthetic grid). Every node and relationship that
belongs to the crisis timeline carries `t`: epoch milliseconds (UTC) at which it entered
the record. All reads take `$asof` and filter `t <= $asof`, so no query sees the future.

Graph model
    (:Message)                       one record from any channel (Teams post, call note, PDF section ...)
    (:Claim)-[:EVIDENCED_BY]->(:Message)
    (:Claim)-[:ABOUT]->(:Site|:Circuit|:Topic)      (:Claim)-[:CANDIDATE]->(:Site|:Circuit) if ambiguous
    (:Claim)-[:PART_OF]->(:Incident)-[:CONCERNS]->(:Site|:Circuit|:Topic)
    (:Claim)-[:SUPERSEDES|CONFLICTS_WITH|CORROBORATES|REPEATS {t, reason, resolved_t}]->(:Claim)
    (:Message)-[:SENT_BY]->(:Party)  (:Message)-[:DELIVERED_TO {evidence, reach}]->(:Party)
    (:Party)-[:ACKNOWLEDGED {t, kind, span}]->(:Message)
    (:Action)-[:LOGGED_IN]->(:Message)  (:Action)-[:OWNED_BY]->(:Party)
    (:Report)-[:EVIDENCED_BY]->(:Message) (:Report)-[:TO]->(:Party)
    (:Circuit)-[:CONNECTS]->(:Site)
"""
from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any, Iterable

from neo4j import GraphDatabase

from .analysis import party_of, t_ms
from .config import Settings

LABELS = ("Scenario", "Message", "Claim", "Site", "Circuit", "Topic", "Party", "Incident", "Action", "Report",
          "Annotation")


def _chunks(rows: list, n: int = 500) -> Iterable[list]:
    for i in range(0, len(rows), n):
        yield rows[i:i + n]


class Store:
    def __init__(self, cfg: Settings):
        self.cfg = cfg
        self.driver = GraphDatabase.driver(cfg.neo4j_uri, auth=(cfg.neo4j_user, cfg.neo4j_password),
                                           notifications_min_severity="OFF")
        self.db = cfg.neo4j_database

    def close(self) -> None:
        self.driver.close()

    def run(self, cypher: str, **params) -> list[dict]:
        records, _summary, _keys = self.driver.execute_query(cypher, params, database_=self.db)
        return [r.data() for r in records]

    def write(self, cypher: str, rows: list[dict], **params) -> None:
        for chunk in _chunks(rows):
            self.driver.execute_query(cypher, {"rows": chunk, **params}, database_=self.db)

    def ping(self) -> dict:
        self.driver.verify_connectivity()
        r = self.run("CALL dbms.components() YIELD name, versions, edition RETURN name, versions[0] AS version, edition")
        return r[0] if r else {}

    # ------------------------------------------------------------------ schema
    def ensure_schema(self) -> None:
        for label in LABELS:
            self.run(f"CREATE CONSTRAINT cg_{label.lower()}_uid IF NOT EXISTS FOR (n:{label}) REQUIRE n.uid IS UNIQUE")
        for label in ("Message", "Claim", "Incident", "Action", "Report", "Party", "Annotation"):
            self.run(f"CREATE INDEX cg_{label.lower()}_scen_t IF NOT EXISTS FOR (n:{label}) ON (n.scenario, n.t)")
        self.run("CREATE INDEX cg_claim_key IF NOT EXISTS FOR (n:Claim) ON (n.scenario, n.key)")
        self.run("CREATE INDEX cg_site_id IF NOT EXISTS FOR (n:Site) ON (n.site_id)")
        self.run("CREATE INDEX cg_circuit_id IF NOT EXISTS FOR (n:Circuit) ON (n.circuit_id)")
        self.run("CREATE FULLTEXT INDEX cg_message_text IF NOT EXISTS FOR (n:Message) ON EACH [n.text, n.title]")

    def reset(self, scenario: str | None = None) -> int:
        """Delete CrisisGraph data. A scenario reload keeps expert annotations (human input is never lost);
        a full reset removes everything labelled :CG."""
        total = 0
        while True:
            if scenario:
                r = self.run("MATCH (n:CG {scenario:$s}) WHERE NOT n:Annotation WITH n LIMIT 5000 DETACH DELETE n "
                             "RETURN count(*) AS n", s=scenario)
            else:
                r = self.run("MATCH (n:CG) WITH n LIMIT 5000 DETACH DELETE n RETURN count(*) AS n")
            n = r[0]["n"] if r else 0
            total += n
            if n == 0:
                return total

    # ------------------------------------------------------------------ load
    def load_grid(self, grid) -> None:
        sites = [{"uid": f"site:{s.site_id}", "site_id": s.site_id, "name": s.name, "kv": s.kv, "lat": s.lat,
                  "lon": s.lon, "municipality": s.municipality, "region": s.region, "country": s.country}
                 for s in grid.stations.values()]
        self.write("UNWIND $rows AS r MERGE (n:CG:Site {uid:r.uid}) SET n += r", sites)
        circuits = {}
        for c in grid.circuits:
            circuits.setdefault(c.circuit_id, {"uid": f"circuit:{c.circuit_id}", "circuit_id": c.circuit_id,
                                               "grp": c.group, "kind": c.kind, "kv": c.kv,
                                               "from_site": c.from_site, "to_site": c.to_site,
                                               "from_name": c.from_name, "to_name": c.to_name,
                                               "length_km": c.length_km})
        rows = list(circuits.values())
        self.write("UNWIND $rows AS r MERGE (n:CG:Circuit {uid:r.uid}) SET n += r", rows)
        self.write("""UNWIND $rows AS r MATCH (c:Circuit {uid:r.uid})
                      MATCH (a:Site {site_id:r.from_site}) MERGE (c)-[:CONNECTS]->(a)""",
                   [r for r in rows if r["from_site"]])
        self.write("""UNWIND $rows AS r MATCH (c:Circuit {uid:r.uid})
                      MATCH (b:Site {site_id:r.to_site}) MERGE (c)-[:CONNECTS]->(b)""",
                   [r for r in rows if r["to_site"]])

    def load_scenario(self, meta: dict, events: list[dict], res: dict) -> dict[str, int]:
        s = meta["id"]
        self.reset(s)
        self.run("MERGE (n:CG:Scenario {uid:$uid}) SET n += $props", uid=f"{s}", props={
            "scenario": s, "id": s, "name": meta["name"], "folder": meta["folder"], "date": meta["date"],
            "start": meta["start"], "end": meta["end"], "start_t": t_ms(meta["start"]), "end_t": t_ms(meta["end"]),
            "tz": meta["tz"], "counts": json.dumps(meta["counts"]), "time_window": meta.get("time_window", ""),
            "mode": meta.get("mode", "replay"), "last_ingest": meta.get("last_ingest")})

        # parties
        parties: dict[str, dict] = {}

        def add_party(key, label, ptype, cat):
            parties.setdefault(key, {"uid": f"{s}|party|{key}", "scenario": s, "key": key, "label": label,
                                     "type": ptype, "category": cat})
        for e in events:
            add_party(*party_of(e.get("author")))
            for d in res["deliveries"][e["id"]]:
                add_party(d["party"], d["label"], d["type"], d["category"])
        for a in res["actions"]:
            add_party(a["owner"], a["owner_label"], "internal" if a["owner"] != "unknown" else "unknown", None)
        for r in res["reporting"]:
            add_party(r["audience"], r["audience"], "external", None)
        self.write("UNWIND $rows AS r MERGE (n:CG:Party {uid:r.uid}) SET n += r", list(parties.values()))

        # messages
        msgs = []
        for e in events:
            a = e.get("author") or {}
            pk = party_of(a)
            msgs.append({
                "uid": f"{s}|{e['id']}", "scenario": s, "id": e["id"], "source": e["source"], "kind": e["kind"],
                "channel": e["channel"], "t": t_ms(e["sent_at"]), "at": e["sent_at"], "time_quality": e["time_quality"],
                "text": e["text"], "title": e.get("title"), "lang": e.get("lang"), "importance": e.get("importance"),
                "sensitivity": e.get("sensitivity"), "reply_to": e.get("reply_to"),
                "author_raw": a.get("raw"), "author_person": a.get("person"), "author_role": a.get("role"),
                "author_cell": a.get("cell"), "author_org": a.get("org"), "party": pk[0], "party_label": pk[1],
                "logged_by": (e.get("logged_by") or {}).get("raw"),
                "file": (e.get("locator") or {}).get("file"), "locator": json.dumps(e.get("locator") or {}),
                "recipients": json.dumps([{k: r.get(k) for k in ("raw", "kind", "person", "role", "cell", "org", "reach")}
                                          for r in e.get("recipients") or []], ensure_ascii=False),
                "fields": json.dumps({k: v for k, v in (e.get("fields") or {}).items() if k != "columns"},
                                     ensure_ascii=False, default=str)[:4000],
                "content_hash": e.get("content_hash"), "exercise": True})
        self.write("UNWIND $rows AS r MERGE (n:CG:Message {uid:r.uid}) SET n += r", msgs)
        self.write("""UNWIND $rows AS r MATCH (m:Message {uid:r.uid}) MATCH (p:Party {uid:r.puid})
                      MERGE (m)-[:SENT_BY]->(p)""",
                   [{"uid": m["uid"], "puid": f"{s}|party|{m['party']}"} for m in msgs])
        sent = {e["id"]: e["sent_at"] for e in events}
        deliv_rows = [{"uid": f"{s}|{eid}", "puid": f"{s}|party|{d['party']}", "evidence": d["evidence"],
                       "reach": d["reach"], "t": t_ms(sent[eid])}
                      for eid, ds in res["deliveries"].items() for d in ds]
        self.write("""UNWIND $rows AS r MATCH (m:Message {uid:r.uid}) MATCH (p:Party {uid:r.puid})
                      MERGE (m)-[d:DELIVERED_TO]->(p) SET d.evidence = r.evidence, d.reach = r.reach, d.t = r.t""",
                   deliv_rows)
        self.write("""UNWIND $rows AS r MATCH (m:Message {uid:r.uid}) MATCH (p:Party {uid:r.puid})
                      MERGE (p)-[a:ACKNOWLEDGED {ack_event:r.ack_event}]->(m)
                      SET a.t = r.t, a.kind = r.kind, a.span = r.span""",
                   [{"uid": f"{s}|{a['refers_to']}", "puid": f"{s}|party|{a['party']}", "ack_event": a["event"],
                     "t": t_ms(a["t"]), "kind": a["kind"], "span": a["span"]} for a in res["acks"]])

        # topics, claims and relations
        claims = res["claims"]
        topics = {c.subject: c.subject_label for c in claims if c.subject_type in ("topic", "unresolved")}
        self.write("UNWIND $rows AS r MERGE (n:CG:Topic {uid:r.uid}) SET n += r",
                   [{"uid": f"{s}|{k}", "scenario": s, "key": k, "label": v} for k, v in topics.items()])
        crow = []
        for c in claims:
            st = res["states"][c.id]
            d = c.to_dict()
            d.update({"uid": f"{s}|{c.id}", "t": t_ms(c.reported_at), "authority": st.authority,
                      "directness": st.directness, "party": st.party, "party_label": st.party_label,
                      "assertive": st.assertive, "exclusion": st.exclusion, "role": st.role,
                      "ref_from_t": t_ms(st.ref_from), "ref_until_t": t_ms(st.ref_until),
                      "superseded_reason": st.superseded_reason, "incident": res["assign"].get(c.id),
                      "valid_from_t": t_ms(c.valid_from) if c.valid_from and len(c.valid_from) > 19 else None})
            crow.append(d)
        self.write("UNWIND $rows AS r MERGE (n:CG:Claim {uid:r.uid}) SET n += r", crow)
        self.write("""UNWIND $rows AS r MATCH (c:Claim {uid:r.uid}) MATCH (m:Message {uid:r.muid})
                      MERGE (c)-[:EVIDENCED_BY]->(m)""",
                   [{"uid": f"{s}|{c.id}", "muid": f"{s}|{c.event_id}"} for c in claims])
        about_site = [{"uid": f"{s}|{c.id}", "sid": c.subject[5:]} for c in claims if c.subject.startswith("site:")]
        about_circ = [{"uid": f"{s}|{c.id}", "cid": c.subject} for c in claims if c.subject.startswith("circuit:")]
        about_topic = [{"uid": f"{s}|{c.id}", "tuid": f"{s}|{c.subject}"} for c in claims
                       if c.subject_type in ("topic", "unresolved")]
        self.write("UNWIND $rows AS r MATCH (c:Claim {uid:r.uid}) MATCH (x:Site {site_id:r.sid}) MERGE (c)-[:ABOUT]->(x)",
                   about_site)
        self.write("UNWIND $rows AS r MATCH (c:Claim {uid:r.uid}) MATCH (x:Circuit {uid:r.cid}) MERGE (c)-[:ABOUT]->(x)",
                   about_circ)
        self.write("UNWIND $rows AS r MATCH (c:Claim {uid:r.uid}) MATCH (x:Topic {uid:r.tuid}) MERGE (c)-[:ABOUT]->(x)",
                   about_topic)
        cand = [{"uid": f"{s}|{c.id}", "cand": k} for c in claims for k in c.candidates]
        self.write("""UNWIND $rows AS r MATCH (c:Claim {uid:r.uid})
                      MATCH (x) WHERE (x:Site OR x:Circuit) AND x.uid = r.cand MERGE (c)-[:CANDIDATE]->(x)""", cand)
        for rtype in ("SUPERSEDES", "CONFLICTS_WITH", "CORROBORATES", "REPEATS"):
            rows = [{"a": f"{s}|{r.src}", "b": f"{s}|{r.dst}", "t": t_ms(r.t), "reason": r.reason,
                     "resolved_t": t_ms(r.resolved_t), "resolved_reason": r.resolved_reason,
                     "resolved_by": r.resolved_by} for r in res["relations"] if r.type == rtype]
            self.write(f"""UNWIND $rows AS r MATCH (a:Claim {{uid:r.a}}) MATCH (b:Claim {{uid:r.b}})
                           CREATE (a)-[x:{rtype}]->(b) SET x.t = r.t, x.reason = r.reason,
                           x.resolved_t = r.resolved_t, x.resolved_reason = r.resolved_reason,
                           x.resolved_by = r.resolved_by""", rows)

        # incidents
        inc_rows = [{"uid": f"{s}|{i.id}", "scenario": s, "id": i.id, "label": i.label, "kind": i.kind,
                     "t": t_ms(i.t), "at": i.t, "tab": i.tab, "workstream": i.workstream,
                     "subjects": sorted(i.subjects), "predicates": sorted(i.predicates), "scopes": sorted(i.scopes)}
                    for i in res["incidents"]]
        self.write("UNWIND $rows AS r MERGE (n:CG:Incident {uid:r.uid}) SET n += r", inc_rows)
        self.write("""UNWIND $rows AS r MATCH (c:Claim {uid:r.uid}) MATCH (i:Incident {uid:r.iuid})
                      MERGE (c)-[:PART_OF]->(i)""",
                   [{"uid": f"{s}|{cid}", "iuid": f"{s}|{iid}"} for cid, iid in res["assign"].items()])
        self.write("""UNWIND $rows AS r MATCH (i:Incident {uid:r.iuid})
                      OPTIONAL MATCH (x:Site {site_id:r.site}) OPTIONAL MATCH (y:Circuit {uid:r.subject})
                      WITH i, coalesce(x, y) AS a WHERE a IS NOT NULL MERGE (i)-[:CONCERNS]->(a)""",
                   [{"iuid": f"{s}|{i.id}", "subject": sub, "site": sub[5:] if sub.startswith("site:") else None}
                    for i in res["incidents"] for sub in i.subjects])

        # actions & reporting
        act_rows = [{**a, "uid": f"{s}|action|{a['id']}", "scenario": s, "t": t_ms(a["t"]),
                     "status_t": t_ms(a["status_t"]), "export_t": t_ms(a["export_t"]),
                     "muid": f"{s}|{a['event']}", "puid": f"{s}|party|{a['owner']}"} for a in res["actions"]]
        self.write("UNWIND $rows AS r MERGE (n:CG:Action {uid:r.uid}) SET n += r {.*, muid:null, puid:null}",
                   act_rows)
        self.write("""UNWIND $rows AS r MATCH (a:Action {uid:r.uid}) MATCH (m:Message {uid:r.muid})
                      MERGE (a)-[:LOGGED_IN]->(m)""", act_rows)
        self.write("""UNWIND $rows AS r MATCH (a:Action {uid:r.uid}) MATCH (p:Party {uid:r.puid})
                      MERGE (a)-[:OWNED_BY]->(p)""", act_rows)
        rep_rows = []
        for i, r in enumerate(res["reporting"]):
            rep_rows.append({"uid": f"{s}|report|{i}", "scenario": s, "audience": r["audience"], "kind": r["kind"],
                             "event": r["event"], "t": t_ms(r["t"]), "at": r["t"], "stated_time": r["stated_time"],
                             "text": r["text"], "obligation": r["obligation"], "due": r["due"],
                             "anomaly": r["anomaly"], "acks": json.dumps(r.get("acks") or [], ensure_ascii=False),
                             "muid": f"{s}|{r['event']}", "puid": f"{s}|party|{r['audience']}"})
        self.write("""UNWIND $rows AS r MERGE (n:CG:Report {uid:r.uid}) SET n += r {.*, muid:null, puid:null}""",
                   rep_rows)
        self.write("""UNWIND $rows AS r MATCH (x:Report {uid:r.uid}) MATCH (m:Message {uid:r.muid})
                      MERGE (x)-[:EVIDENCED_BY]->(m)""", rep_rows)
        self.write("""UNWIND $rows AS r MATCH (x:Report {uid:r.uid}) MATCH (p:Party {uid:r.puid})
                      MERGE (x)-[:TO]->(p)""", rep_rows)
        return self.counts(s)

    # ------------------------------------------------------------------ expert input (append-only)
    def add_annotation(self, s: str, rec: dict) -> dict:
        self.run("CREATE (a:CG:Annotation) SET a = $p", p={**rec, "uid": f"{s}|ann|{rec['id']}", "scenario": s})
        return rec

    def annotations(self, s: str, asof: int | None = None) -> list[dict]:
        rows = self.run("""MATCH (a:Annotation {scenario:$s}) WHERE $asof IS NULL OR a.t <= $asof
                           RETURN a {.*} AS a ORDER BY a.t, a.created_at""", s=s, asof=asof)
        return [r["a"] for r in rows]

    def counts(self, s: str) -> dict[str, int]:
        out = {}
        for label in ("Message", "Claim", "Party", "Incident", "Action", "Report", "Topic"):
            out[label] = self.run(f"MATCH (n:{label} {{scenario:$s}}) RETURN count(n) AS n", s=s)[0]["n"]
        out["relationships"] = self.run("MATCH (n:CG {scenario:$s})-[r]->() RETURN count(r) AS n", s=s)[0]["n"]
        return out

    # ------------------------------------------------------------------ queries (all as-of)
    def scenarios(self) -> list[dict]:
        return self.run("MATCH (n:Scenario) RETURN n {.*} AS s ORDER BY n.id")

    def claims(self, s: str, asof: int) -> list[dict]:
        return [r["c"] for r in self.run(
            """MATCH (c:Claim {scenario:$s})-[:EVIDENCED_BY]->(m:Message) WHERE c.t <= $asof
               RETURN c {.*, source:m.source, channel:m.channel, file:m.file, locator:m.locator,
                         author:coalesce(m.author_person, m.author_raw), role:m.author_role} AS c
               ORDER BY c.t""", s=s, asof=asof)]

    def relations(self, s: str, asof: int) -> list[dict]:
        return self.run(
            """MATCH (a:Claim {scenario:$s})-[r:SUPERSEDES|CONFLICTS_WITH|CORROBORATES|REPEATS]->(b:Claim)
               WHERE r.t <= $asof
               RETURN type(r) AS type, a.id AS src, b.id AS dst, r.t AS t, r.reason AS reason,
                      CASE WHEN r.resolved_t <= $asof THEN r.resolved_t END AS resolved_t,
                      CASE WHEN r.resolved_t <= $asof THEN r.resolved_reason END AS resolved_reason,
                      CASE WHEN r.resolved_t <= $asof THEN r.resolved_by END AS resolved_by
               ORDER BY r.t""", s=s, asof=asof)

    def messages(self, s: str, ids: list[str]) -> dict[str, dict]:
        rows = self.run("MATCH (m:Message {scenario:$s}) WHERE m.id IN $ids RETURN m {.*} AS m", s=s, ids=ids)
        return {r["m"]["id"]: r["m"] for r in rows}

    def message(self, s: str, mid: str, asof: int) -> dict | None:
        rows = self.run("""MATCH (m:Message {scenario:$s, id:$id}) WHERE m.t <= $asof
                           OPTIONAL MATCH (m)-[d:DELIVERED_TO]->(p:Party)
                           WITH m, collect({party:p.label, evidence:d.evidence, reach:d.reach}) AS deliv
                           OPTIONAL MATCH (c:Claim)-[:EVIDENCED_BY]->(m)
                           RETURN m {.*} AS m, deliv, collect(c {.id, .predicate, .value, .subject_label, .span,
                                  .span_start, .span_end}) AS claims""", s=s, id=mid, asof=asof)
        return rows[0] if rows else None

    def awareness(self, s: str, asof: int) -> list[dict]:
        """Every (party, claim) pair with evidence that the party sent, received or acknowledged it."""
        return self.run(
            """MATCH (c:Claim {scenario:$s})-[:EVIDENCED_BY]->(m:Message) WHERE c.t <= $asof AND c.assertive
               CALL (c, m) {
                 MATCH (m)-[d:DELIVERED_TO]->(p:Party) RETURN p, d.evidence AS evidence, m.t AS t, m.id AS via
                 UNION
                 MATCH (m)-[:SENT_BY]->(p:Party) RETURN p, 'source' AS evidence, m.t AS t, m.id AS via
                 UNION
                 MATCH (p:Party)-[a:ACKNOWLEDGED]->(m) WHERE a.t <= $asof
                 RETURN p, a.kind AS evidence, a.t AS t, a.ack_event AS via
               }
               RETURN p.key AS party, p.label AS label, p.type AS type, p.category AS category,
                      c.id AS claim, c.key AS key, evidence, t, via""", s=s, asof=asof)

    def incidents(self, s: str, asof: int) -> list[dict]:
        return [r["i"] for r in self.run(
            "MATCH (i:Incident {scenario:$s}) WHERE i.t <= $asof RETURN i {.*} AS i ORDER BY i.t", s=s, asof=asof)]

    def actions(self, s: str, asof: int) -> list[dict]:
        return [r["a"] for r in self.run(
            """MATCH (a:Action {scenario:$s}) WHERE a.t <= $asof RETURN a {.*} AS a ORDER BY a.t""", s=s, asof=asof)]

    def reports(self, s: str, asof: int) -> list[dict]:
        return [r["r"] for r in self.run(
            """MATCH (r:Report {scenario:$s}) WHERE r.t <= $asof RETURN r {.*} AS r ORDER BY r.t""", s=s, asof=asof)]

    def acks(self, s: str, asof: int) -> list[dict]:
        return self.run(
            """MATCH (p:Party {scenario:$s})-[a:ACKNOWLEDGED]->(m:Message) WHERE a.t <= $asof
               RETURN p.label AS party, a.kind AS kind, a.t AS t, a.span AS span, a.ack_event AS event,
                      m.id AS refers_to ORDER BY a.t""", s=s, asof=asof)

    def messages_upto(self, s: str, asof: int) -> list[dict]:
        """Every message of a scenario known by the replay cutoff (used by the exercise context)."""
        return [r["m"] for r in self.run(
            """MATCH (m:Message {scenario:$s}) WHERE m.t <= $asof
               RETURN m {.id, .t, .at, .text, .source, .channel, .party, .party_label, .author_person, .author_role,
                         .file, .locator} AS m ORDER BY m.t""", s=s, asof=asof)]

    def timeline(self, s: str) -> list[dict]:
        return self.run("""MATCH (m:Message {scenario:$s}) RETURN m.t AS t, m.source AS source ORDER BY m.t""", s=s)

    def channel_counts(self, s: str, asof: int) -> list[dict]:
        return self.run("""MATCH (m:Message {scenario:$s}) WHERE m.t <= $asof
                           RETURN m.source AS source, count(*) AS n ORDER BY n DESC""", s=s, asof=asof)

    def search(self, s: str, asof: int, q: str, limit: int = 8) -> list[dict]:
        return self.run(
            """CALL db.index.fulltext.queryNodes('cg_message_text', $q) YIELD node, score
               WHERE node.scenario = $s AND node.t <= $asof
               RETURN node {.id, .source, .channel, .at, .t, .text, .title, .party_label, .author_person,
                            .lang, .file, .locator} AS m, score ORDER BY score DESC LIMIT $limit""",
            s=s, asof=asof, q=q, limit=limit)

    def grid_sites(self, ids: list[str]) -> dict[str, dict]:
        rows = self.run("MATCH (x:Site) WHERE x.site_id IN $ids RETURN x {.*} AS x", ids=ids)
        return {r["x"]["site_id"]: r["x"] for r in rows}

    def neighbours(self, site_id: str) -> list[dict]:
        """Sites one line away (a traversal over the synthetic grid; not an operational analysis)."""
        return self.run("""MATCH (a:Site {site_id:$id})<-[:CONNECTS]-(c:Circuit {kind:'line'})-[:CONNECTS]->(b:Site)
                           WHERE b <> a RETURN DISTINCT b.site_id AS site_id, b.name AS name,
                           collect(c.circuit_id) AS circuits""", id=site_id)

    def quality(self, s: str) -> dict:
        return {
            "time_quality": self.run("""MATCH (m:Message {scenario:$s}) RETURN m.time_quality AS q, count(*) AS n
                                        ORDER BY n DESC""", s=s),
            "unresolved_senders": self.run("""MATCH (m:Message {scenario:$s})-[:SENT_BY]->(p:Party)
                                              WHERE p.type = 'unknown' RETURN p.label AS sender, count(*) AS n
                                              ORDER BY n DESC LIMIT 20""", s=s),
        }
