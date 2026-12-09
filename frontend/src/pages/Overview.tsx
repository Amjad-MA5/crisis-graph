import { useState } from "react";
import { hhmm, q, useApi, type Cite as CiteT } from "../api";
import { Badge, Cite, Empty, ErrorBox, Loading, useCtx } from "../components/Common";

type Inc = {
  id: string; label: string; kind: string; level: string; score: number; reasons: { points: number; why: string }[];
  facts: { label: string; value: string; status: string; since: string; confidence: number | null; cite: CiteT; key: string }[];
  first_at: string; last_at: string; open_conflicts: number; stale_teams: number; reported_by: string[]; regions: string[]; n_claims: number;
};
type Ov = {
  name: string; as_of: string; last_updated: string;
  kpis: Record<string, number>; channels: { source: string; n: number }[]; attention: Inc[];
  changes: { at: string; type: string; subject: string; predicate: string; from: string; to: string; reason: string; cite: CiteT }[];
};

export function IncidentCard({ i }: { i: Inc }) {
  const { sid, asof } = useCtx();
  const [open, setOpen] = useState(false);
  const det = useApi<any>(open ? q(sid, `incidents/${encodeURIComponent(i.id)}`, asof) : null);
  return (
    <div className="card">
      <h3><Badge kind={i.level}>{i.level.toUpperCase()} · {i.score}</Badge>{i.label}
        {i.kind === "derived" && <span className="chip">derived from messages</span>}
        {i.regions.map((r) => <span key={r} className="chip">{r}</span>)}</h3>
      <div className="small">{i.reasons.map((r, k) => <span key={k} className="chip">{r.points > 0 ? "+" : ""}{r.points} {r.why}</span>)}</div>
      <table className="small" style={{ marginTop: 6 }}>
        <tbody>
          {i.facts.slice(0, 4).map((f) => (
            <tr key={f.key}><td>{f.label}</td><td><b>{f.value}</b></td><td><Badge kind={f.status}>{f.status}</Badge></td>
              <td className="muted">since {hhmm(f.since)} · conf. {f.confidence ?? "–"}</td><td><Cite c={f.cite} /></td></tr>
          ))}
        </tbody>
      </table>
      <div className="row small muted" style={{ marginTop: 4 }}>
        first {hhmm(i.first_at)} · last {hhmm(i.last_at)} · {i.n_claims} statements · reported by {i.reported_by.join(", ") || "–"}
        <button className="btn" onClick={() => setOpen((o) => !o)}>{open ? "Hide timeline" : "Timeline"}</button>
      </div>
      {open && (det.loading ? <Loading /> : det.data && (
        <div className="timeline small" style={{ marginTop: 8 }}>
          {det.data.timeline.map((t: any, k: number) => (
            <div key={k}><b>{hhmm(t.at)}</b> {t.subject} · {t.predicate}: {t.value} <span className="muted">— {t.party} ({t.modality}){!t.assertive && `; not counted: ${t.exclusion}`}</span> <Cite c={t.cite} /></div>
          ))}
        </div>
      ))}
    </div>
  );
}

export default function Overview() {
  const { sid, asof } = useCtx();
  const { data, error, loading } = useApi<Ov>(q(sid, "overview", asof));
  const [level, setLevel] = useState("all");
  const [role, setRole] = useState("all");
  const [region, setRegion] = useState("all");
  if (error) return <ErrorBox e={error} />;
  if (!data) return <Loading />;
  const k = data.kpis;
  const roles = [...new Set(data.attention.flatMap((i) => i.reported_by))].sort();
  const regions = [...new Set(data.attention.flatMap((i) => i.regions))].sort();
  const att = data.attention.filter((i) => (level === "all" || i.level === level) && (role === "all" || i.reported_by.includes(role)) && (region === "all" || i.regions.includes(region)));
  return (
    <div>
      <h1>{data.name} {loading && <span className="loading small">updating</span>}</h1>
      <div className="small muted" style={{ marginBottom: 10 }}>As of {data.as_of} · last statement {hhmm(data.last_updated)} · all figures are reported by sources in the exercise data, not measured.</div>
      <div className="kpis">
        <div className="kpi"><div className="n">{k.incidents}</div><div className="l">incidents with evidence</div></div>
        <div className="kpi"><div className="n">{k.critical_high}</div><div className="l">critical / high attention</div></div>
        <div className="kpi"><div className="n" style={{ color: k.unresolved_conflicts ? "var(--red)" : undefined }}>{k.unresolved_conflicts}</div><div className="l">unresolved conflicts</div></div>
        <div className="kpi"><div className="n" style={{ color: k.stale_teams ? "var(--orange)" : undefined }}>{k.stale_teams}</div><div className="l">team × fact possibly outdated</div></div>
        <div className="kpi"><div className="n">{k.ambiguous_claims}</div><div className="l">statements not counted (questions, hearsay, ambiguous)</div></div>
        <div className="kpi"><div className="n">{k.sources_ingested}<span className="muted small"> / {k.sources_total}</span></div><div className="l">records up to now / in scenario</div></div>
      </div>
      <div className="grid2" style={{ marginTop: 14 }}>
        <section>
          <h2>Attention feed</h2>
          <div className="row small" style={{ marginBottom: 8 }}>
            <label>Level <select value={level} onChange={(e) => setLevel(e.target.value)}><option>all</option><option>critical</option><option>high</option><option>medium</option><option>low</option></select></label>
            <label>Reported by <select value={role} onChange={(e) => setRole(e.target.value)}><option>all</option>{roles.map((r) => <option key={r}>{r}</option>)}</select></label>
            <label>Region <select value={region} onChange={(e) => setRegion(e.target.value)}><option>all</option>{regions.map((r) => <option key={r}>{r}</option>)}</select></label>
            <span className="muted">Ranking = severity described in evidence + recency + conflicts + team gaps. It is not a decision.</span>
          </div>
          {att.length === 0 ? <Empty>No incident matches.</Empty> : att.map((i) => <IncidentCard key={i.id} i={i} />)}
        </section>
        <section>
          <h2>What changed</h2>
          {data.changes.length === 0 && <Empty>No corrections or conflicts yet.</Empty>}
          {data.changes.map((c, i) => (
            <div key={i} className="card small">
              <div className="row"><b>{hhmm(c.at)}</b><Badge kind={c.type === "CONFLICTS_WITH" ? "open" : "resolved"}>{c.type === "CONFLICTS_WITH" ? "conflict" : "value changed"}</Badge><Cite c={c.cite} /></div>
              {c.type === "CONFLICTS_WITH"
                ? <div>{c.subject} · {c.predicate}: <b>{c.to}</b> <span className="muted">vs current reference</span> <b>{c.from}</b></div>
                : <div>{c.subject} · {c.predicate}: <s className="muted">{c.from}</s> → <b>{c.to}</b></div>}
              <div className="muted">{c.reason}</div>
            </div>
          ))}
          <h2>Records per channel (up to now)</h2>
          <div>{data.channels.map((c) => <span key={c.source} className="chip">{c.source}: {c.n}</span>)}</div>
        </section>
      </div>
    </div>
  );
}
