"""Neo4j storage for public context, in its own namespace (label :CGPublic).

Exercise data uses the label :CG and a `scenario` property; nothing here carries either, so an
exercise reset never touches public data and no exercise query can traverse into it.

Logical model
    (:PubDataset {uid})
    (:PubArea {uid:'BE'|'FR'|...})<-[:BETWEEN]-(:PubBorder {uid:'BE-FR'})          one identity per pair
    (:PubObservation {uid:'ods160|BE-FR|<start>'})-[:FOR_BORDER]->(:PubBorder)
                                                  -[:FROM_DATASET]->(:PubDataset)
    (:PubObsRevision {uid})-[:REVISION_OF]->(:PubObservation)                         earlier values kept
    (:PubInterval {uid:'ods164|<start>'})-[:CURRENT]->(:PubBidSnapshot {uid:'ods164|<start>|<hash>'})
    (:PubBid {uid:'<snapshot>|<n>'})-[:IN_SNAPSHOT]->(:PubBidSnapshot)               all bids, multiplicity kept
    (:PubNews {uid})
Writes are idempotent (MERGE on stable ids + uniqueness constraints) and each refresh is written in
one transaction. A refresh never replaces a value with one retrieved earlier.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from .elia import BORDERS, CREDIT, DATASETS, LICENCE_URL

LABELS = ("PubDataset", "PubArea", "PubBorder", "PubObservation", "PubObsRevision", "PubInterval", "PubBidSnapshot",
          "PubBid", "PubNews", "PubWeather")


class PublicStore:
    def __init__(self, store):
        self.store = store              # the existing crisisgraph.store.Store (same driver, same database)

    def ensure_schema(self) -> None:
        for label in LABELS:
            self.store.run(f"CREATE CONSTRAINT cgp_{label.lower()}_uid IF NOT EXISTS FOR (n:{label}) REQUIRE n.uid IS UNIQUE")
        self.store.run("CREATE INDEX cgp_obs_start IF NOT EXISTS FOR (n:PubObservation) ON (n.dataset, n.start)")
        self.store.run("MERGE (a:CGPublic:PubArea {uid:'BE'}) SET a.name = 'Belgium'")
        rows = [{"code": c, "name": n} for c, n in BORDERS]
        self.store.write("""UNWIND $rows AS r
            MERGE (p:CGPublic:PubArea {uid:r.code}) SET p.name = r.name
            MERGE (b:CGPublic:PubBorder {uid:'BE-' + r.code}) SET b.partner = r.code, b.name = 'Belgium–' + r.name
            WITH b, p MATCH (be:PubArea {uid:'BE'}) MERGE (b)-[:BETWEEN]->(be) MERGE (b)-[:BETWEEN]->(p)""", rows)

    def _tx(self, fn):
        with self.store.driver.session(database=self.store.db) as s:
            return s.execute_write(fn)

    def dataset_status(self, ds: str, mode: str, ok: bool, retrieved_at: str, error: str | None = None,
                       source_url: str | None = None) -> None:
        props = {"uid": ds, "title": DATASETS[ds]["title"], "credit": CREDIT, "licence_url": LICENCE_URL,
                 "page_url": f"https://opendata.elia.be/explore/dataset/{ds}/information/", "mode": mode,
                 "last_attempt": retrieved_at}
        if ok:
            props.update({"last_success": retrieved_at, "last_error": None, "source_url": source_url})
        else:
            props["last_error"] = error
        self.store.run("MERGE (d:CGPublic:PubDataset {uid:$uid}) SET d += $p", uid=ds, p=props)

    # ------------------------------------------------------------------ bids: complete-interval snapshots
    def write_bid_snapshot(self, start: str, rows: list[dict], complete: bool, retrieved_at: str, mode: str,
                           source_url: str) -> dict:
        """Publish one interval's bids atomically. Identical content re-uses the existing snapshot
        (idempotent); an older retrieval never becomes current over a newer one."""
        canon = json.dumps(sorted((json.dumps(r, sort_keys=True) for r in rows)), sort_keys=True)
        h = hashlib.sha256(canon.encode()).hexdigest()[:16]
        suid = f"ods164|{start}|{h}"

        def work(tx):
            tx.run("MERGE (i:CGPublic:PubInterval {uid:$iuid}) SET i.dataset='ods164', i.start=$start",
                   iuid=f"ods164|{start}", start=start)
            # MERGE on the unique id: a concurrent refresh waits for this one and then finds the snapshot,
            # so bids are created exactly once per distinct snapshot.
            isnew = tx.run("""MERGE (s:CGPublic:PubBidSnapshot {uid:$suid})
                              ON CREATE SET s.dataset='ods164', s.start=$start, s.hash=$h, s.retrieved_at=$ra,
                                            s.complete=$complete, s.bids=$n, s.mode=$mode, s.source_url=$url, s._new=true,
                                            s.seen_at=$ra
                              ON MATCH SET s.seen_at = CASE WHEN $ra > coalesce(s.seen_at, s.retrieved_at) THEN $ra
                                                            ELSE coalesce(s.seen_at, s.retrieved_at) END
                              WITH s, coalesce(s._new, false) AS isnew REMOVE s._new
                              WITH s, isnew MATCH (i:PubInterval {uid:$iuid}) MERGE (s)-[:FOR_INTERVAL]->(i)
                              RETURN isnew""", suid=suid, start=start, h=h, ra=retrieved_at, complete=complete,
                           n=len(rows), mode=mode, url=source_url, iuid=f"ods164|{start}").single()["isnew"]
            if isnew:
                tx.run("""UNWIND $rows AS r MATCH (s:PubBidSnapshot {uid:$suid})
                          CREATE (b:CGPublic:PubBid) SET b = r, b.uid = $suid + '|' + toString(r.n)
                          CREATE (b)-[:IN_SNAPSHOT]->(s)""",
                       suid=suid, rows=[{**{k: v for k, v in r.items() if v is not None}, "n": i}
                                        for i, r in enumerate(rows)])
            existed = not isnew
            # point CURRENT at this snapshot unless a newer retrieval is already current
            tx.run("""MATCH (i:PubInterval {uid:$iuid}) MATCH (s:PubBidSnapshot {uid:$suid})
                      OPTIONAL MATCH (i)-[c:CURRENT]->(old:PubBidSnapshot)
                      WITH i, s, c, old
                      WHERE old IS NULL OR old.uid = s.uid
                         OR coalesce(old.seen_at, old.retrieved_at) < coalesce(s.seen_at, s.retrieved_at)
                      FOREACH (_ IN CASE WHEN c IS NULL OR old.uid <> s.uid THEN [1] ELSE [] END |
                               DELETE c MERGE (i)-[:CURRENT]->(s))""", iuid=f"ods164|{start}", suid=suid)
            return {"snapshot": suid, "new": not existed}
        return self._tx(work)

    def bid_snapshot(self, start: str) -> dict | None:
        rows = self.store.run("""MATCH (:PubInterval {uid:$iuid})-[:CURRENT]->(s:PubBidSnapshot)
                                 OPTIONAL MATCH (b:PubBid)-[:IN_SNAPSHOT]->(s)
                                 RETURN s {.*} AS s, collect(b {.*}) AS bids""", iuid=f"ods164|{start}")
        if not rows:
            return None
        return {"snapshot": rows[0]["s"], "bids": rows[0]["bids"]}

    def snapshot_history(self, start: str) -> list[dict]:
        return [r["s"] for r in self.store.run("""MATCH (s:PubBidSnapshot {dataset:'ods164', start:$start})
                                                   RETURN s {.*} AS s ORDER BY s.retrieved_at""", start=start)]

    # ------------------------------------------------------------------ observations with revisions
    def write_observations(self, ds: str, rows: list[dict], retrieved_at: str, mode: str, source_url: str) -> dict:
        """rows: {key, start, metric, unit, value, quality, border?, publisher_label?}. One transaction."""
        def work(tx):
            res = tx.run("""UNWIND $rows AS r
                MERGE (d:CGPublic:PubDataset {uid:$ds})
                MERGE (o:CGPublic:PubObservation {uid: $ds + '|' + r.key})
                ON CREATE SET o.dataset=$ds, o.start=r.start, o.metric=r.metric, o.unit=r.unit, o.value=r.value,
                              o.quality=r.quality, o.retrieved_at=$ra, o.mode=$mode, o.source_url=$url,
                              o.publisher_label=r.publisher_label, o.revisions=0, o.created=true
                WITH o, r, d, o.created AS created
                REMOVE o.created
                MERGE (o)-[:FROM_DATASET]->(d)
                WITH o, r, created
                // a different value retrieved later: keep the old one as a revision, then update
                FOREACH (_ IN CASE WHEN created IS NULL AND o.retrieved_at < $ra AND
                                        (o.value <> r.value OR (o.value IS NULL) <> (r.value IS NULL)) THEN [1] ELSE [] END |
                    CREATE (rv:CGPublic:PubObsRevision {uid: o.uid + '|' + o.retrieved_at, value:o.value,
                            quality:o.quality, retrieved_at:o.retrieved_at, source_url:o.source_url})
                    CREATE (rv)-[:REVISION_OF]->(o)
                    SET o.value = r.value, o.quality = r.quality, o.retrieved_at = $ra, o.source_url = $url,
                        o.revisions = coalesce(o.revisions, 0) + 1)
                FOREACH (_ IN CASE WHEN created IS NULL AND o.retrieved_at < $ra THEN [1] ELSE [] END |
                    SET o.last_seen = $ra)
                RETURN count(o) AS n""", rows=rows, ds=ds, ra=retrieved_at, mode=mode, url=source_url)
            tx.run("""UNWIND $rows AS r WITH r WHERE r.border IS NOT NULL
                      MATCH (o:PubObservation {uid: $ds + '|' + r.key}) MATCH (b:PubBorder {uid:r.border})
                      MERGE (o)-[:FOR_BORDER]->(b)""", rows=rows, ds=ds)
            return res.single()["n"]
        return {"written": self._tx(work)}

    def observations(self, ds: str, since: str) -> list[dict]:
        return [r["o"] for r in self.store.run(
            """MATCH (o:PubObservation {dataset:$ds}) WHERE o.start >= $since
               OPTIONAL MATCH (o)-[:FOR_BORDER]->(b:PubBorder)
               RETURN o {.*, border: b.uid} AS o ORDER BY o.start""", ds=ds, since=since)]

    def revisions(self, uid: str) -> list[dict]:
        return [r["r"] for r in self.store.run("""MATCH (r:PubObsRevision)-[:REVISION_OF]->(:PubObservation {uid:$u})
                                                   RETURN r {.*} AS r ORDER BY r.retrieved_at""", u=uid)]

    def datasets(self) -> dict[str, dict]:
        return {r["d"]["uid"]: r["d"] for r in self.store.run("MATCH (d:PubDataset) RETURN d {.*} AS d")}

    # ------------------------------------------------------------------ news
    def write_news(self, items: list[dict]) -> None:
        self.store.write("""UNWIND $rows AS r MERGE (n:CGPublic:PubNews {uid:r.uid})
                            ON CREATE SET n = r
                            ON MATCH SET n.copies = coalesce(n.copies, 1) + CASE WHEN r.link IN coalesce(n.links, [])
                                         THEN 0 ELSE 1 END,
                                         n.links = CASE WHEN r.link IN coalesce(n.links, []) THEN n.links
                                                   ELSE coalesce(n.links, []) + r.link END""",
                         [dict(i, links=[i["link"]], copies=1) for i in items])

    def news(self, limit: int = 20) -> list[dict]:
        return [r["n"] for r in self.store.run("MATCH (n:PubNews) RETURN n {.*} AS n ORDER BY n.published DESC LIMIT $l",
                                               l=limit)]

    def purge(self) -> int:
        """Remove all public data (tests / reset). Exercise data is untouched."""
        n = 0
        while True:
            r = self.store.run("MATCH (n:CGPublic) WITH n LIMIT 5000 DETACH DELETE n RETURN count(*) AS n")
            if not r or r[0]["n"] == 0:
                return n
            n += r[0]["n"]
