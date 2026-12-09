import { useState } from "react";
import { hhmm, q, useApi } from "../api";
import { Badge, Cite, ErrorBox, Loading, useCtx } from "../components/Common";

export default function Actions() {
  const { sid, asof } = useCtx();
  const { data, error } = useApi<any[]>(q(sid, "actions", asof));
  const [status, setStatus] = useState("all");
  const [owner, setOwner] = useState("all");
  const [src, setSrc] = useState("ACTIES");
  if (error) return <ErrorBox e={error} />;
  if (!data) return <Loading />;
  const owners = [...new Set(data.map((a) => a.owner))].sort();
  const statuses = [...new Set(data.map((a) => a.status))].sort();
  const rows = data.filter((a) => (status === "all" || a.status === status) && (owner === "all" || a.owner === owner) && (src === "all" || (src === "ACTIES" ? a.kind === "ACTIES" : a.kind !== "ACTIES")));
  return (
    <div>
      <h1>Accountability — actions as reported</h1>
      <div className="small muted">Owner and status come from the logging workbook. When the source does not name an owner it says "Unknown". This board assigns nothing.
        A status without its own time (e.g. "closed") is only shown from the workbook export time, so the replay never shows a future status.</div>
      <div className="row small" style={{ margin: "10px 0" }}>
        <label>Source <select value={src} onChange={(e) => setSrc(e.target.value)}><option value="ACTIES">ACTIES list</option><option value="tabs">incident tabs</option><option value="all">all</option></select></label>
        <label>Status <select value={status} onChange={(e) => setStatus(e.target.value)}><option>all</option>{statuses.map((s) => <option key={s}>{s}</option>)}</select></label>
        <label>Owner <select value={owner} onChange={(e) => setOwner(e.target.value)}><option>all</option>{owners.map((s) => <option key={s}>{s}</option>)}</select></label>
        <span className="muted">{rows.length} of {data.length}</span>
      </div>
      <table>
        <thead><tr><th>Logged</th><th>Action</th><th>Owner (source-reported)</th><th>Status</th><th>Evidence</th></tr></thead>
        <tbody>
          {rows.map((a) => (
            <tr key={a.id}>
              <td>{hhmm(a.at)}</td>
              <td>{a.text}<div className="muted small">{a.kind}</div></td>
              <td>{a.owner_known ? <>{a.owner}{a.owner_role && <div className="muted small">{a.owner_role}</div>}</> : <Badge kind="uncertain">{a.owner}</Badge>}</td>
              <td><Badge kind={a.status.split(" ")[0]}>{a.status}</Badge><div className="muted small">{a.status_note}</div></td>
              <td><Cite c={{ event: a.event, at: a.at, source: "logging" }} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
