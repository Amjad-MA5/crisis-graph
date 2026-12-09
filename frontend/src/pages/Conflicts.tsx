import { useState } from "react";
import { hhmm, q, useApi } from "../api";
import { Badge, Cite, ConfidenceView, Empty, ErrorBox, Loading, useCtx } from "../components/Common";

export default function Conflicts() {
  const { sid, asof } = useCtx();
  const { data, error } = useApi<any>(q(sid, "conflicts", asof));
  const [show, setShow] = useState<"open" | "all">("all");
  if (error) return <ErrorBox e={error} />;
  if (!data) return <Loading />;
  const confs = data.conflicts.filter((c: any) => show === "all" || c.status === "open");
  return (
    <div>
      <h1>Conflicting and corrected information</h1>
      <div className="small muted">Both sides are always shown with their source. Nothing is silently chosen: the "current reference" is the
        value the most authoritative source for this kind of fact reported last, and it is labelled as such.</div>
      <div className="row" style={{ margin: "10px 0" }}>
        <div className="pill-toggle"><button className={show === "all" ? "on" : ""} onClick={() => setShow("all")}>All</button><button className={show === "open" ? "on" : ""} onClick={() => setShow("open")}>Unresolved</button></div>
      </div>
      <h2>Conflicts ({confs.length})</h2>
      {confs.length === 0 && <Empty>No conflicting claims up to this time.</Empty>}
      {confs.map((c: any) => (
        <div className="card" key={c.id}>
          <h3>{c.subject_label} · {c.predicate_label}{c.scope && c.scope !== "total" && ` (${c.scope})`}
            <Badge kind={c.status}>{c.status === "open" ? "unresolved" : `resolved ${hhmm(c.resolved_at)}`}</Badge>
            <span className="muted small">detected {hhmm(c.at)}</span></h3>
          <div className="vs">
            <div><div className="small muted">Conflicting statement</div><b>{c.claim.value}</b><div className="small">{c.claim.party} · {hhmm(c.claim.cite.at)} <Cite c={c.claim.cite} /></div>
              <div className="small muted">“{c.claim.cite.span}”</div></div>
            <div className="mid">vs</div>
            <div><div className="small muted">Current reference</div><b>{c.reference.value}</b><div className="small">{c.reference.party} · {hhmm(c.reference.cite.at)} <Cite c={c.reference.cite} /></div>
              <div className="small muted">“{c.reference.cite.span}”</div></div>
          </div>
          <div className="small" style={{ marginTop: 6 }}><b>Why flagged:</b> {c.reason}</div>
          {c.resolution && <div className="small"><b>Resolution:</b> {c.resolution}</div>}
        </div>
      ))}
      <h2>Corrections and value changes ({data.corrections.length})</h2>
      <table>
        <thead><tr><th>Time</th><th>Fact</th><th>From</th><th>To</th><th>Why</th><th>Source</th></tr></thead>
        <tbody>
          {data.corrections.map((c: any, i: number) => (
            <tr key={i}><td>{hhmm(c.at)}</td><td>{c.subject} · {c.predicate}{c.scope && c.scope !== "total" && ` (${c.scope})`}</td>
              <td className="muted"><s>{c.from}</s> <Cite c={c.old_cite} /></td><td><b>{c.to}</b></td><td>{c.explicit ? <Badge kind="resolved">explicit</Badge> : null} {c.reason}</td><td><Cite c={c.cite} /></td></tr>
          ))}
        </tbody>
      </table>
      <h2>Facts with several values over time</h2>
      {data.facts.map((f: any) => <FactCard key={f.key} f={f} />)}
    </div>
  );
}

function FactCard({ f }: { f: any }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="card">
      <h3>{f.subject_label} · {f.predicate_label}{f.scope && f.scope !== "total" && ` (${f.scope})`}
        {f.current ? <>: <b>{f.current.value}</b> <Badge kind={f.status}>{f.status}</Badge> <Cite c={f.current.cite} /></> : <span className="muted">no reference</span>}
        <button className="btn small" onClick={() => setOpen((o) => !o)}>{open ? "Hide" : "Why this value?"}</button></h3>
      <div className="small">Versions: {f.versions.map((v: any, i: number) => <span key={i} className="chip">{hhmm(v.at)} {v.value} — {v.party} <Cite c={v.cite} /></span>)}</div>
      {f.special.length > 0 && <div className="small">Not observations (kept separate): {f.special.map((s: any, i: number) => <span key={i} className="chip">{s.modality}: {s.value} ({hhmm(s.at)}, {s.party}) <Cite c={s.cite} /></span>)}</div>}
      {open && f.current && <div style={{ marginTop: 8 }}><ConfidenceView c={f.current.confidence} />
        {f.excluded.length > 0 && <div className="small" style={{ marginTop: 6 }}>Not counted: {f.excluded.map((x: any, i: number) => <span key={i} className="chip">{x.value} — {x.why} <Cite c={x.cite} /></span>)}</div>}</div>}
    </div>
  );
}
