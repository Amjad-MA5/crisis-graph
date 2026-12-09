import { useState } from "react";
import { hhmm, q, useApi } from "../api";
import { Badge, Cite, Empty, ErrorBox, Loading, useCtx } from "../components/Common";

const SHORT: Record<string, string> = { ack: "acknowledged", receipt: "received (call)", source: "stated it", addressed: "addressed", broadcast: "broadcast", public: "public", outdated: "possibly outdated" };

export default function Teams() {
  const { sid, asof } = useCtx();
  const { data, error } = useApi<any>(q(sid, "teams", asof));
  const [type, setType] = useState("all");
  const [onlyStale, setOnlyStale] = useState(false);
  const [sel, setSel] = useState<any>(null);
  if (error) return <ErrorBox e={error} />;
  if (!data) return <Loading />;
  const parties = data.parties.filter((p: any) => (type === "all" || p.type === type) &&
    (!onlyStale || data.columns.some((c: any) => data.cells[`${p.key}|${c.key}`]?.status === "outdated")));
  return (
    <div>
      <h1>Team awareness — who has which version</h1>
      <div className="row small" style={{ marginBottom: 8 }}>
        <label>Teams <select value={type} onChange={(e) => setType(e.target.value)}><option value="all">all</option><option value="internal">Elia cells</option><option value="external">external organisations</option></select></label>
        <label><input type="checkbox" checked={onlyStale} onChange={(e) => setOnlyStale(e.target.checked)} /> only teams with a possibly outdated value</label>
        <span className="muted">Informational: nothing is sent from here.</span>
      </div>
      {data.columns.length === 0 ? <Empty>No fact has changed value or been contested yet.</Empty> : (
        <div style={{ overflow: "auto", maxHeight: "60vh" }}>
          <table className="matrix">
            <thead><tr><th>Team</th>{data.columns.map((c: any) => <th key={c.key}>{c.label}<div className="muted small">now: {c.current}</div></th>)}</tr></thead>
            <tbody>
              {parties.map((p: any) => (
                <tr key={p.key}>
                  <th>{p.label}<div className="muted small">{p.type === "internal" ? "Elia cell" : p.category || "external"}</div></th>
                  {data.columns.map((c: any) => {
                    const cell = data.cells[`${p.key}|${c.key}`];
                    return cell ? (
                      <td key={c.key} className="cell" onClick={() => setSel({ ...cell, party_label: p.label, col: c.label })} title={cell.label}>
                        <Badge kind={cell.status}>{SHORT[cell.status] ?? cell.status}</Badge>
                        <div className="small">{cell.value_seen} <span className="muted">{hhmm(cell.at)}</span></div>
                      </td>) : <td key={c.key} className="muted small">no evidence</td>;
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {sel && (
        <div className="card" style={{ marginTop: 12 }}>
          <h3>{sel.party_label} · {sel.col} <Badge kind={sel.status}>{SHORT[sel.status]}</Badge><button className="btn small" onClick={() => setSel(null)}>close</button></h3>
          <div className="small">{sel.label}</div>
          <div className="small muted">Current reference: {sel.current}</div>
          <ul className="small">{sel.evidence.map((e: any, i: number) => <li key={i}>{hhmm(e.at)} — {SHORT[e.evidence] ?? e.evidence}: {e.value} <Cite c={{ event: e.via, at: e.at }} /></li>)}</ul>
        </div>
      )}
      <h2>Possibly outdated ({data.stale.length})</h2>
      {data.stale.length === 0 ? <Empty>None.</Empty> : (
        <ul className="small">{data.stale.map((s: any, i: number) => <li key={i}><b>{data.parties.find((p: any) => p.key === s.party)?.label ?? s.party}</b>: {s.label} <Cite c={{ event: s.via, at: s.at }} /></li>)}</ul>)}
      <h2>Rules</h2>
      <ul className="small muted">{data.rules.map((r: string, i: number) => <li key={i}>{r}</li>)}</ul>
    </div>
  );
}
