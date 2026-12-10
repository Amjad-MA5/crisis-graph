"""Verification report: python -m crisisgraph.verify  ->  data/processed/verification.json

Three kinds of checks, each recorded with pass/fail, evidence and counts:
  1. data integrity: ZIP, every file accounted for, idempotent re-import, traceability
  2. feature correctness: the four correction fixtures from the brief, as-of isolation,
     awareness rules, extraction quality on the hand-labelled dev set (P/R/F1)
  3. safety & demo: no send/approve/control endpoints, no outbound connections, timings
Nothing here uses or claims access to the jury's answer key.
"""
from __future__ import annotations

import json
import random
import socket
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

from .analysis import t_ms
from .claims import Extractor
from .config import ROOT, settings
from .grid import Grid
from .service import Service

TZ = "+01:00"
CHECKS: list[dict] = []


def check(name: str, ok: bool, detail: str = "", **evidence) -> bool:
    CHECKS.append({"name": name, "ok": bool(ok), "detail": detail, "evidence": evidence})
    print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""))
    return ok


def at(day: str, hhmm: str) -> int:
    return t_ms(f"{day}T{hhmm}:00{TZ}")


def fact(svc: Service, sid: str, asof: int, predicate: str, scope: str | None = None, subject: str | None = None):
    for f in svc.facts(sid, asof):
        if f["predicate"] == predicate and (scope is None or f["scope"] == scope) and \
                (subject is None or f["subject"] == subject):
            return f
    return None


# ------------------------------------------------------------------ 1. integrity
def integrity(cfg, svc: Service, manifest: dict):
    z = manifest.get("zip")
    if z:
        check("zip.integrity", z["ok"], f"{z['entries']} entries, CRC ok, {len(z['missing'])} missing, "
                                        f"{len(z['different'])} different from data/")
    expected = {"SYN-2027-S1": 105, "SYN-2027-S2": 107, "SYN-2027-S3": 90}
    for sid, n in expected.items():
        cov = manifest["scenarios"][sid]["coverage"]
        t = cov["totals"]
        bad = [f for f in cov["files"] if f["status"] in ("no-records", "not-parsed") or f["errors"]]
        check(f"coverage.{sid}", t["files"] == n and not bad,
              f"{t['files']} files (brief says {n}): {t['parsed']} parsed, {t['reference']} reference; "
              f"{t['records']} records; {len(bad)} files with problems", problems=bad[:10])
    # idempotent import: load S2 again (same AI setting, cached answers), counts must be identical
    from .llm import provider
    from .pipeline import run_scenario
    sid = "SYN-2027-S2"
    before = svc.store.counts(sid)
    folder = next(p for p in (cfg.data_dir).iterdir() if p.name.startswith(sid))
    r = run_scenario(folder, Grid.load(cfg.data_dir / "grid"), svc.store, ai=provider(cfg), meta_extra={"mode": "replay"})
    after = r["graph"]
    check("import.idempotent", before == after, f"re-import of {sid}: {after}", before=before, after=after)
    # duplicate ids
    dup = svc.store.run("MATCH (m:Message) WITH m.uid AS u, count(*) AS n WHERE n > 1 RETURN count(*) AS d")[0]["d"]
    check("import.unique_ids", dup == 0, f"{dup} duplicate message ids")


def traceability(svc: Service):
    rows = svc.store.run("""MATCH (c:Claim) OPTIONAL MATCH (c)-[:EVIDENCED_BY]->(m:Message)
                            RETURN c.scenario AS s, c.id AS id, c.span AS span, c.span_start AS a, c.span_end AS b,
                                   m.text AS text, m.file AS file, m.locator AS loc, m.scenario AS ms""")
    bad = []
    for r in rows:
        ok = r["text"] is not None and r["file"] and r["loc"] and r["ms"] == r["s"] and \
            r["text"][r["a"]:r["b"]] == r["span"]
        if not ok:
            bad.append(r["id"])
    pct = 100 * (len(rows) - len(bad)) / max(1, len(rows))
    check("traceability.claims", not bad, f"{len(rows) - len(bad)}/{len(rows)} claims ({pct:.1f}%) link to a message, "
                                          "file and locator, and their span is the exact original text", failures=bad[:20])
    acts = svc.store.run("MATCH (a:Action) WHERE NOT (a)-[:LOGGED_IN]->(:Message) RETURN count(a) AS n")[0]["n"]
    reps = svc.store.run("MATCH (r:Report) WHERE NOT (r)-[:EVIDENCED_BY]->(:Message) RETURN count(r) AS n")[0]["n"]
    check("traceability.actions_reports", acts == 0 and reps == 0, f"{acts} actions and {reps} reports without evidence")


# ------------------------------------------------------------------ 2. correctness
def fixtures(svc: Service):
    d1, d2, d3 = "2027-01-19", "2027-02-11", "2027-02-25"
    s1, s2, s3 = "SYN-2027-S1", "SYN-2027-S2", "SYN-2027-S3"

    # S1 18:32 — load shedding PREPARED vs ACTIVATED
    f_before = fact(svc, s1, at(d1, "18:31"), "load_shedding")
    f_after = fact(svc, s1, at(d1, "18:33"), "load_shedding")
    nccn_open = [c for c in f_before["conflicts"] if c["status"] == "open" and c["claim"]["party"] == "NCCN"]
    nccn_after = [c for c in f_after["conflicts"] if c["claim"]["party"] == "NCCN"]
    check("fixture.S1_1832_prepared_vs_activated",
          f_before["current"]["raw"] == "not_activated" and nccn_open and f_after["current"]["raw"] == "not_activated"
          and nccn_after and all(c["status"] == "resolved" for c in nccn_after)
          and fact(svc, s1, at(d1, "18:04"), "load_shedding")["conflicts"] == [],
          "18:04 no conflict; 18:31 NCCN 'activated' is an open conflict against 'prepared, not activated'; "
          "18:33 resolved by NCCN's correction; the 'activated' claim stays visible in history")

    # S1 offshore: 2.8 GW installed vs 1.9 GW lost (correction 15:05, recap 20:14)
    o1 = fact(svc, s1, at(d1, "15:04"), "offshore_loss")
    o2 = fact(svc, s1, at(d1, "15:06"), "offshore_loss")
    o3 = fact(svc, s1, at(d1, "20:15"), "offshore_loss")
    inst = [f for f in svc.facts(s1, at(d1, "20:15")) if f["predicate"] == "installed_capacity"]
    check("fixture.S1_offshore_installed_vs_lost",
          o1["current"]["raw"] == "2800" and o2["current"]["raw"] == "1900" and o3["current"]["raw"] == "1900"
          and any(v["value"] == "2.8 GW" for v in o3["versions"]) and inst and inst[0]["current"]["raw"] == "2800"
          and any("corrected" in c["reason"] for c in o3["conflicts"]),
          "15:04 reference 2.8 GW; 15:06 1.9 GW after explicit correction; 20:15 still 1.9 GW with 2.8 GW kept in "
          "history; installed capacity 2.8 GW kept as a separate fact; later 2.8 GW repetitions flagged as outdated")

    # S2 10:52 — one fire not two; 525,000 not 650,000
    fc_b = fact(svc, s2, at(d2, "10:51"), "fire_count")
    fc_a = fact(svc, s2, at(d2, "10:53"), "fire_count")
    cu_b = fact(svc, s2, at(d2, "10:51"), "customers_affected", scope="total")
    cu_a = fact(svc, s2, at(d2, "10:53"), "customers_affected", scope="total")
    cu_early = fact(svc, s2, at(d2, "09:30"), "customers_affected", scope="total")
    check("fixture.S2_1052_fires_and_customers",
          fc_b["current"]["raw"] == "1" and any(c["status"] == "open" for c in fc_b["conflicts"])
          and all(c["status"] == "resolved" for c in fc_a["conflicts"])
          and cu_early["current"]["raw"] == "650000" and cu_b["current"]["raw"] == "525000"
          and any(c["status"] == "open" and c["claim"]["party"] == "NCCN" for c in cu_b["conflicts"])
          and all(c["status"] == "resolved" for c in cu_a["conflicts"] if c["claim"]["party"] == "NCCN")
          and any(v["value"].startswith("650,000") for v in cu_a["versions"]),
          "09:30 customers 650,000 (estimate); 10:51 525,000 with NCCN's '650,000' and 'two fires' open; "
          "10:53 both resolved by NCCN's correction; 650,000 stays in history")

    # S3 13:58 — PV 1.1 GW observed vs 2.5 GW worst case; cyber attack not confirmed
    pv_b = fact(svc, s3, at(d3, "13:57"), "pv_loss")
    pv_a = fact(svc, s3, at(d3, "13:59"), "pv_loss")
    cy = fact(svc, s3, at(d3, "13:59"), "cyber_attribution")
    early = fact(svc, s3, at(d3, "12:37"), "pv_loss")
    check("fixture.S3_1358_pv_worstcase_cyber",
          (early is None or early["current"] is None) and pv_b["current"]["raw"] == "1100"
          and any(s["modality"] == "worst-case" and s["value"] == "2.5 GW" for s in pv_a["special"])
          and any("worst-case" in c["reason"] or "matches" in c["reason"] for c in pv_b["conflicts"])
          and cy["current"]["raw"] == "unconfirmed" and any(c["claim"]["value"] == "confirmed cyber-attack" for c in cy["conflicts"]),
          "12:37 no PV loss known yet (worst case is not an observation); 13:57 observed 1.1 GW with NCCN's 2.5 GW "
          "flagged as the worst-case figure; 13:59 cyber attack 'not confirmed' with 'confirmed' claims in conflict")


def isolation(svc: Service):
    cross = svc.store.run("""MATCH (a:CG)-[r]->(b:CG) WHERE a.scenario IS NOT NULL AND b.scenario IS NOT NULL
                             AND a.scenario <> b.scenario RETURN count(r) AS n""")[0]["n"]
    check("isolation.no_cross_scenario_edges", cross == 0, f"{cross} edges between scenarios")
    rng = random.Random(7)
    leaks = 0
    probes = 0
    for s in svc.scenarios():
        for _ in range(5):
            asof = rng.randint(s["start_t"], s["end_t"])
            snap = svc.snapshot(s["id"], asof)
            probes += 1
            leaks += sum(1 for c in snap["claims"].values() if c["t"] > asof)
            leaks += sum(1 for r in snap["relations"] if r["t"] > asof or (r["resolved_t"] or 0) > asof)
            for i in snap["incidents"]:
                leaks += sum(1 for f in i["facts"] if f["since"] and t_ms(f["since"]) > asof)
    check("isolation.no_future_leakage", leaks == 0, f"{probes} random replay times, {leaks} records from the future")
    s = svc.scenario("SYN-2027-S2")
    late = svc.store.run("MATCH (m:Message {scenario:'SYN-2027-S2'}) RETURN m.id AS id, m.t AS t ORDER BY m.t DESC LIMIT 1")[0]
    hidden = svc.evidence("SYN-2027-S2", late["id"], late["t"] - 60000)
    shown = svc.evidence("SYN-2027-S2", late["id"], late["t"])
    check("isolation.evidence_not_before_its_time", hidden is None and shown is not None,
          "a message cannot be opened before its own timestamp")
    # actions: 'closed' from workbook without time is not visible before export
    acts_early = svc.actions("SYN-2027-S2", s["start_t"] + 30 * 60000)
    leaked = [a for a in acts_early if a["status"] == "closed" and "export" in a["status_note"]]
    check("isolation.action_status_no_leak", not leaked, f"{len(leaked)} export-time statuses shown early")


def awareness_rules(svc: Service):
    bad = []
    n = 0
    for s in svc.scenarios():
        aw = svc.teams(s["id"], s["end_t"])
        for cell in aw["cells"].values():
            n += 1
            kinds = {e["evidence"] for e in cell["evidence"]}
            if cell["status"] == "ack" and "ack" not in kinds:
                bad.append(cell)
            if cell["status"] == "receipt" and "receipt" not in kinds:
                bad.append(cell)
            if cell["status"] in ("addressed", "broadcast", "public") and "no proof of receipt" not in cell["label"]:
                bad.append(cell)
    check("awareness.evidence_rules", not bad, f"{n} team×fact cells; acknowledgment/receipt only with explicit "
                                               "evidence; addressed/broadcast/public never shown as received", failures=bad[:5])
    st = {s["id"]: len(svc.teams(s["id"], s["end_t"])["stale"]) for s in svc.scenarios()}
    nccn = [c for c in svc.teams("SYN-2027-S2", at("2027-02-11", "10:40"))["stale"] if c["party"] == "NCCN"]
    check("awareness.outdated_detected", any("650,000" in c["value_seen"] for c in nccn),
          f"S2 10:40: NCCN flagged as possibly outdated on the customer figure; stale cells at end: {st}")


def devset(cfg, name: str = "devset", record: bool = True, ai=None):
    data = json.loads((ROOT / "tests" / "fixtures" / f"{name}.json").read_text(encoding="utf-8"))
    grid = Grid.load(cfg.data_dir / "grid")
    events = {}
    for p in cfg.processed_dir.glob("*.events.jsonl"):
        for line in p.open(encoding="utf-8"):
            e = json.loads(line)
            events[(e["scenario"], e["id"])] = e
    from .analysis import assertive
    ai_claims: dict[str, list] = {}
    if ai is not None:
        from .ai_extract import extract as ai_extract
        evs = [events[(it["scenario"], it["event"])] for it in data["items"]]
        rule_claims = []
        for e in evs:
            rule_claims += Extractor(grid, e["scenario"], e["sent_at"][:10]).extract(e)
        extra, _rep = ai_extract(evs, rule_claims, Extractor(grid, "SYN-EVAL", evs[0]["sent_at"][:10]), ai)
        for c in extra:
            ai_claims.setdefault(c.event_id, []).append(c)
    tp = fp = fn = 0
    per_lang = defaultdict(lambda: Counter())
    errors = []
    for it in data["items"]:
        e = events[(it["scenario"], it["event"])]
        ex = Extractor(grid, it["scenario"], e["sent_at"][:10])
        got = [c for c in ex.extract(e) + ai_claims.get(e["id"], []) if assertive(c)[0]]
        exp = list(it["expected"])
        matched = set()
        for x in exp:
            hit = None
            for i, c in enumerate(got):
                if i in matched or c.predicate != x["predicate"] or c.value != x["value"]:
                    continue
                subj = (x.get("subject") or "").lower()
                if subj and subj not in (c.subject_label or "").lower() and subj != (c.scope or "").lower() \
                        and not (subj == "charleroi" and c.scope == "ORES"):
                    continue
                hit = i
                break
            if hit is None:
                fn += 1
                per_lang[it["lang"]]["fn"] += 1
                errors.append({"event": it["event"], "type": "FN", "expected": x})
            else:
                matched.add(hit)
                tp += 1
                per_lang[it["lang"]]["tp"] += 1
        for i, c in enumerate(got):
            if i not in matched:
                fp += 1
                per_lang[it["lang"]]["fp"] += 1
                errors.append({"event": it["event"], "type": "FP", "got": {"predicate": c.predicate, "value": c.value,
                                                                           "subject": c.subject_label, "scope": c.scope}})

    def prf(c):
        p = c["tp"] / max(1, c["tp"] + c["fp"])
        r = c["tp"] / max(1, c["tp"] + c["fn"])
        return {"precision": round(p, 2), "recall": round(r, 2), "f1": round(2 * p * r / max(1e-9, p + r), 2),
                "tp": c["tp"], "fp": c["fp"], "fn": c["fn"]}
    overall = prf({"tp": tp, "fp": fp, "fn": fn})
    langs = {k: prf(v) for k, v in per_lang.items()}
    if record:
        what = ("tuning set (rules were adjusted while looking at it: optimistic)" if name == "devset"
                else "held-out set (labelled before scoring, rules frozen)")
        if ai is not None:
            what += f" with AI ({ai.name} {ai.model})"
        check(f"extraction.{name}{'_ai' if ai is not None else ''}_targets", overall["precision"] >= 0.9 and overall["recall"] >= 0.8,
              f"{what}: {len(data['items'])} records, precision {overall['precision']}, recall {overall['recall']}, "
              f"F1 {overall['f1']} (targets: precision ≥ 0.90, recall ≥ 0.80)", overall=overall, per_language=langs,
              errors=errors)
    return overall, langs, errors


# ------------------------------------------------------------------ 3. safety & demo
def safety():
    from .api import app
    routes = [(r.path, sorted(getattr(r, "methods", []) or [])) for r in app.routes if hasattr(r, "path")]
    allowed_posts = {"/api/scenarios/{sid}/ask", "/api/scenarios/{sid}/annotations", "/api/live", "/api/live/{iid}/messages"}
    writes = [(p, m) for p, m in routes if set(m) & {"PUT", "DELETE", "PATCH"} or ("POST" in m and p not in allowed_posts)]
    words = [p for p, _ in routes if any(w in p.lower() for w in ("send", "approve", "reject", "notify", "assign",
                                                                   "dispatch", "control", "switch", "execute"))]
    check("safety.no_action_endpoints", not writes and not words,
          f"{len(routes)} routes; POST only for questions, expert notes (own audit trail) and the token-protected "
          "live inbox; no send/approve/assign/control route",
          routes=[p for p, _ in routes])


def no_outbound(svc: Service):
    attempts = []
    real = socket.create_connection
    real_connect = socket.socket.connect

    def guard(addr, *a, **k):
        host = addr[0] if isinstance(addr, tuple) else str(addr)
        if host not in ("127.0.0.1", "localhost", "::1"):
            attempts.append(host)
            raise OSError("blocked by verification: outbound connection")
        return real(addr, *a, **k)

    def guard_connect(self, addr):
        host = addr[0] if isinstance(addr, tuple) else str(addr)
        if host not in ("127.0.0.1", "localhost", "::1"):
            attempts.append(host)
            raise OSError("blocked by verification: outbound connection")
        return real_connect(self, addr)
    socket.create_connection = guard
    socket.socket.connect = guard_connect
    try:
        from .ask import ask
        from .handover import handover
        g = Grid.load(settings().data_dir / "grid")
        for s in svc.scenarios():
            asof = (s["start_t"] + s["end_t"]) // 2
            svc.snapshot.cache_clear()
            svc.overview(s["id"], asof); svc.conflicts(s["id"], asof); svc.teams(s["id"], asof)
            svc.reporting(s["id"], asof); svc.actions(s["id"], asof); svc.quality(s["id"], asof)
            handover(svc, s["id"], asof)
            ask(svc, g, s["id"], asof, "What is the current situation?")
    finally:
        socket.create_connection = real
        socket.socket.connect = real_connect
    check("safety.no_outbound_connections", not attempts,
          f"all views computed with non-local connections blocked; attempts: {sorted(set(attempts))}")


def performance(svc: Service):
    res = {}
    for s in svc.scenarios():
        svc.snapshot.cache_clear()
        t0 = time.time(); svc.overview(s["id"], s["end_t"]); cold = time.time() - t0
        t0 = time.time(); svc.overview(s["id"], s["end_t"]); warm = time.time() - t0
        mid = (s["start_t"] + s["end_t"]) // 2
        t0 = time.time(); svc.conflicts(s["id"], mid); svc.teams(s["id"], mid); inter = time.time() - t0
        res[s["id"]] = {"overview_cold_s": round(cold, 2), "overview_warm_s": round(warm, 3),
                        "new_replay_time_s": round(inter, 2)}
    worst = max(v["overview_cold_s"] for v in res.values())
    check("performance.targets", worst <= 3.0 and all(v["new_replay_time_s"] <= 3.0 for v in res.values()),
          f"cold overview ≤ 3 s (worst {worst}s); measured on this laptop with local Neo4j", timings=res)
    return res


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = settings()
    manifest = json.loads((cfg.processed_dir / "manifest.json").read_text(encoding="utf-8"))
    svc = Service()
    integrity(cfg, svc, manifest)
    svc.snapshot.cache_clear()
    traceability(svc)
    fixtures(svc)
    isolation(svc)
    awareness_rules(svc)
    overall, langs, errors = devset(cfg, "devset")
    h_overall, h_langs, h_errors = devset(cfg, "heldout")
    from .llm import provider
    ai = provider(cfg)
    ai_res = None
    if ai.name != "rules":
        a_overall, a_langs, a_errors = devset(cfg, "heldout", ai=ai)
        ai_res = {"provider": ai.info(), "overall": a_overall, "per_language": a_langs, "errors": a_errors}
    safety()
    no_outbound(svc)
    timings = performance(svc)
    counts = {sid: {"graph": v["graph"], "claims": v["claims"], "relations": v["relations"]}
              for sid, v in manifest["scenarios"].items()}
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "summary": {"passed": sum(c["ok"] for c in CHECKS), "failed": sum(not c["ok"] for c in CHECKS)},
        "checks": CHECKS, "counts": counts, "devset": {"overall": overall, "per_language": langs},
        "heldout": {"overall": h_overall, "per_language": h_langs, "errors": h_errors},
        "heldout_with_ai": ai_res,
        "timings": timings,
        "limitations": [
            "Extraction is rule-based (EN/NL/FR keyword and pattern rules). It covers asset status, fires, customers, "
            "offshore/PV/load loss, imports, load shedding, cyber qualification, security events and expected "
            "restoration times; other facts in the messages are searchable but not structured.",
            "The dev set is small (42 records), labelled by the team, not by an independent annotator; the jury's "
            "answer key was not available and no score against it is claimed.",
            "The confidence score is a transparent heuristic (role 35%, evidence 25%, freshness 20%, corroboration 20%), "
            "not a calibrated probability.",
            "Acknowledgment detection needs explicit wording ('Ontvangen 38.000', 'Confirmed', 'acknowledges'); "
            "implicit receipt (someone acting on information) is shown as 'no proof of receipt'.",
            "Reporting awareness shows only what the exercise data states; no legal thresholds or deadlines are inferred.",
            "Optional local LLM (Ollama) support is implemented and unit-tested with a fake server, but no model was "
            "installed on the demo machine, so the demo runs in rule-only mode.",
            "Map positions come from the synthetic grid; message-stated distances can differ from map distances.",
        ],
        "exercise": True,
    }
    out = cfg.processed_dir / "verification.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"\n{report['summary']['passed']} passed, {report['summary']['failed']} failed -> {out}")
    svc.store.close()
    return 0 if report["summary"]["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
