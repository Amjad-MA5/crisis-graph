import { hhmm, q, useApi } from "../api";
import { Badge, Cite, Empty, ErrorBox, Loading, useCtx } from "../components/Common";

export default function Reporting() {
  const { sid, asof } = useCtx();
  const { data, error } = useApi<any>(q(sid, "reporting", asof));
  if (error) return <ErrorBox e={error} />;
  if (!data) return <Loading />;
  return (
    <div>
      <h1>Reporting awareness</h1>
      <div className="small muted" style={{ marginBottom: 10 }}>{data.caveat}</div>
      {data.rows.length === 0 ? <Empty>No reporting evidence up to this time.</Empty> : (
        <table>
          <thead><tr><th>Audience</th><th>Requirement (as stated)</th><th>Due (as stated)</th><th>Notification evidence</th><th>Acknowledgment</th><th>Evidence</th></tr></thead>
          <tbody>
            {data.rows.map((r: any) => (
              <tr key={r.audience}>
                <td><b>{r.audience}</b></td>
                <td className="small">{r.requirement}</td>
                <td className="small">{r.due}</td>
                <td><Badge kind={r.status.startsWith("notification") ? "resolved" : "uncertain"}>{r.status}</Badge>
                  {r.first_notified && <div className="small">first {hhmm(r.first_notified)}</div>}
                  {r.anomalies.map((a: string, i: number) => <div key={i} className="small" style={{ color: "var(--yellow)" }}>⚠ {a}</div>)}</td>
                <td className="small">{r.acknowledged.length ? r.acknowledged.map((a: any, i: number) => <div key={i}>{a.party} {hhmm(a.at)} “{a.span}” <Cite c={{ event: a.event, at: a.at }} /></div>) : <span className="muted">not evidenced</span>}</td>
                <td className="small">{r.evidence.map((e: any, i: number) => <div key={i}>{hhmm(e.at)} {e.kind} <Cite c={{ event: e.event, at: e.at }} /></div>)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
