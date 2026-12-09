import type { ReactNode } from "react";
import { useApi, q, hhmm, type Cite as CiteT } from "../api";
import { Badge, Cite, ConfidenceView, ErrorBox, Loading, useCtx } from "./Common";

type Evidence = {
  message: Record<string, any>; at: string; delivered_to: { party: string; evidence: string; reach: string }[];
  claims: { id: string; predicate: string; value: string; subject_label: string; span: string; span_start: number; span_end: number }[];
};

function Highlight({ text, spans }: { text: string; spans: [number, number][] }) {
  const sorted = [...spans].filter(([a, b]) => b > a).sort((x, y) => x[0] - y[0]);
  const parts: ReactNode[] = [];
  let pos = 0;
  sorted.forEach(([a, b], i) => {
    if (a < pos) return;
    parts.push(<span key={`t${i}`}>{text.slice(pos, a)}</span>);
    parts.push(<mark key={`m${i}`}>{text.slice(a, b)}</mark>);
    pos = b;
  });
  parts.push(<span key="end">{text.slice(pos)}</span>);
  return <div className="quote">{parts}</div>;
}

export function EvidenceDrawer({ cite, onClose }: { cite: CiteT; onClose: () => void }) {
  const { sid, asof } = useCtx();
  const { data, error, loading } = useApi<Evidence>(q(sid, `evidence/${encodeURIComponent(cite.event)}`, asof));
  const m = data?.message;
  const spans: [number, number][] = [];
  if (cite.span_start != null && cite.span_end != null) spans.push([cite.span_start, cite.span_end]);
  return (
    <aside className="drawer" role="dialog" aria-label="Evidence">
      <button className="btn close" onClick={onClose} aria-label="Close">✕</button>
      <h1>Evidence</h1>
      <div className="small muted">EXERCISE — synthetic data. Original text, unmodified except the exercise label.</div>
      {loading && <Loading />}
      <ErrorBox e={error} />
      {m && (
        <>
          <table className="small" style={{ margin: "10px 0" }}>
            <tbody>
              <tr><th>Time</th><td>{data!.at} <span className="muted">(time quality: {m.time_quality})</span></td></tr>
              <tr><th>Channel</th><td>{m.channel} <span className="muted">[{m.source} / {m.kind}]</span></td></tr>
              <tr><th>From</th><td>{m.author_person || m.author_raw} {m.author_role && <span className="muted">— {m.author_role}</span>} {m.author_cell && <span className="chip">{m.author_cell}</span>} {m.author_org && <span className="chip">{m.author_org}</span>}</td></tr>
              {m.logged_by && <tr><th>Logged by</th><td>{m.logged_by}</td></tr>}
              {m.title && <tr><th>Title</th><td>{m.title}</td></tr>}
              <tr><th>File</th><td><code>{m.file}</code><div className="muted">{JSON.stringify(m.locator)}</div></td></tr>
              <tr><th>Record id</th><td><code>{m.id}</code></td></tr>
              {m.sensitivity && <tr><th>Label</th><td>{m.sensitivity}</td></tr>}
              <tr><th>Language</th><td>{m.lang || "?"}</td></tr>
            </tbody>
          </table>
          <Highlight text={m.text || ""} spans={spans} />
          <h2>Reached (evidence strength)</h2>
          {data!.delivered_to.length === 0 ? <div className="muted small">No recipients recorded.</div> :
            data!.delivered_to.map((d, i) => <span key={i} className="chip">{d.party}: {d.evidence} <span className="muted">({d.reach})</span></span>)}
          <div className="small muted">Addressed/channel/broadcast/public is not proof of receipt.</div>
          <h2>Statements extracted from this record</h2>
          {data!.claims.length === 0 ? <div className="muted small">None.</div> :
            <ul className="small">{data!.claims.map((c) => <li key={c.id}><b>{c.subject_label}</b> · {c.predicate} = {c.value}</li>)}</ul>}
        </>
      )}
    </aside>
  );
}

type Asset = {
  subject: string; label: string; grid: Record<string, any>; neighbours: { site_id: string; name: string; circuits: string[] }[];
  facts: any[]; history: any[]; actions: any[]; note: string;
};

export function AssetDrawer({ subject, onClose }: { subject: string; onClose: () => void }) {
  const { sid, asof } = useCtx();
  const { data, error, loading } = useApi<Asset>(q(sid, `assets/${encodeURIComponent(subject)}`, asof));
  return (
    <aside className="drawer" role="dialog" aria-label="Asset">
      <button className="btn close" onClick={onClose} aria-label="Close">✕</button>
      {loading && <Loading />}
      <ErrorBox e={error} />
      {data && (
        <>
          <h1>{data.label}</h1>
          <div className="small muted">{data.note}</div>
          <div className="row small" style={{ margin: "8px 0" }}>
            {data.grid.kv && <span className="chip">{Array.isArray(data.grid.kv) ? data.grid.kv.join("/") : data.grid.kv} kV</span>}
            {data.grid.region && <span className="chip">{data.grid.region}</span>}
            {data.grid.municipality && <span className="chip">{data.grid.municipality}</span>}
            {data.grid.from_name && <span className="chip">{data.grid.from_name} → {data.grid.to_name}</span>}
            <span className="chip">{data.subject}</span>
          </div>
          <h2>Reported status (as of replay time)</h2>
          {data.facts.length === 0 && <div className="muted">No status reported in the evidence up to this time.</div>}
          {data.facts.map((f) => (
            <div className="card" key={f.key}>
              <h3>{f.predicate_label}: {f.current ? <b>{f.current.value}</b> : <span className="muted">no reference value</span>}
                <Badge kind={f.status}>{f.status}</Badge> {f.current && <Cite c={f.current.cite} />}</h3>
              {f.current && <div className="small muted">since {hhmm(f.current.since)} · reported by {f.current.party} · {f.current.modality}</div>}
              {f.current && <ConfidenceView c={f.current.confidence} />}
              {f.conflicts.filter((c: any) => c.status === "open").map((c: any) => (
                <div key={c.id} className="small" style={{ marginTop: 6 }}><Badge kind="open">conflict</Badge> {c.claim.value} ({c.claim.party}) — {c.reason} <Cite c={c.claim.cite} /></div>
              ))}
            </div>
          ))}
          <h2>History</h2>
          <div className="timeline small">
            {data.history.map((h, i) => (
              <div key={i}><b>{hhmm(h.at)}</b> {h.predicate}: {h.value} <span className="muted">— {h.party}{!h.assertive && ` (not counted: ${h.exclusion})`}</span> <Cite c={h.cite} /></div>
            ))}
          </div>
          {data.actions.length > 0 && <><h2>Logged actions mentioning it</h2>
            <ul className="small">{data.actions.map((a) => <li key={a.id}>{hhmm(a.at)} {a.text} — {a.owner} — {a.status}</li>)}</ul></>}
          {data.neighbours.length > 0 && <><h2>Directly connected (synthetic grid)</h2>
            <div className="small">{data.neighbours.map((n) => <span key={n.site_id} className="chip">{n.name} via {n.circuits.slice(0, 2).join(", ")}</span>)}</div>
            <div className="small muted">Topology only. No energisation or safety state is inferred from it.</div></>}
        </>
      )}
    </aside>
  );
}
