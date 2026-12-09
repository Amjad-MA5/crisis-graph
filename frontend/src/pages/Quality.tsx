import { q, useApi } from "../api";
import { Badge, Cite, Empty, ErrorBox, Loading, useCtx } from "../components/Common";

export default function Quality() {
  const { sid, asof } = useCtx();
  const qa = useApi<any>(q(sid, "quality", asof));
  const cov = useApi<any>("/api/coverage");
  const ver = useApi<any>("/api/verification");
  const sc = cov.data?.scenarios?.[sid];
  return (
    <div>
      <h1>Data quality & import coverage</h1>
      <ErrorBox e={qa.error} />
      {!qa.data && <Loading />}
      <div className="grid2">
        <section>
          <h2>Import coverage ({sid})</h2>
          {sc ? (<>
            <div className="row small">{Object.entries(sc.coverage.totals).map(([k, v]) => <span key={k} className="chip">{k}: {String(v)}</span>)}</div>
            <table className="small" style={{ marginTop: 6 }}>
              <thead><tr><th>Channel</th><th>Files</th><th>Records</th></tr></thead>
              <tbody>{Object.entries(sc.coverage.by_channel).map(([k, v]: any) => <tr key={k}><td>{k}</td><td>{v.files}</td><td>{v.records}</td></tr>)}</tbody>
            </table>
            <details className="small"><summary>Every file ({sc.coverage.files.length})</summary>
              <table><tbody>{sc.coverage.files.map((f: any) => <tr key={f.file}><td><code>{f.file}</code></td><td><Badge kind={f.status === "parsed" ? "resolved" : "uncertain"}>{f.status}</Badge></td><td>{f.records}</td><td className="muted">{f.reason}</td></tr>)}</tbody></table>
            </details>
            <div className="small muted">Graph: {Object.entries(sc.graph).map(([k, v]) => `${k} ${v}`).join(" · ")} · imported {cov.data.generated_at}</div>
            {cov.data.zip && <div className="small">Original ZIP: {cov.data.zip.ok ? <Badge kind="resolved">verified</Badge> : <Badge kind="open">mismatch</Badge>} {cov.data.zip.entries} entries</div>}
          </>) : <Empty>Run the import to see coverage.</Empty>}
          {qa.data && (<>
            <h2>Time quality</h2>
            <div>{qa.data.time_quality.map((t: any) => <span key={t.q} className="chip">{t.q}: {t.n}</span>)}</div>
            <div className="small muted">inherited = row had no time, took the previous row's; export = known only at the export time.</div>
            <h2>Statements not counted as facts</h2>
            <div>{Object.entries(qa.data.excluded_statements).map(([k, v]) => <span key={k} className="chip">{k}: {String(v)}</span>)}</div>
          </>)}
        </section>
        <section>
          {qa.data && (<>
            <h2>Ambiguous asset references ({qa.data.unresolved_assets.length})</h2>
            {qa.data.unresolved_assets.length === 0 ? <Empty>None.</Empty> : <ul className="small">{qa.data.unresolved_assets.map((u: any, i: number) => <li key={i}>{u.text} — candidates: {(u.candidates || []).join(", ")} <Cite c={u.cite} /></li>)}</ul>}
            <h2>Time anomalies</h2>
            {qa.data.anachronisms.length === 0 ? <Empty>None.</Empty> : <ul className="small">{qa.data.anachronisms.map((a: any, i: number) => <li key={i}>{a.what} <Cite c={a.cite} /></li>)}</ul>}
            <h2>Similar asset names in use</h2>
            {qa.data.similar_names.length === 0 ? <Empty>None.</Empty> : <ul className="small">{qa.data.similar_names.map((s: any, i: number) => <li key={i}>{s.note}</li>)}</ul>}
            <h2>Unresolved senders</h2>
            {qa.data.unresolved_senders.length === 0 ? <Empty>All senders resolved via the roster.</Empty> : <ul className="small">{qa.data.unresolved_senders.map((s: any) => <li key={s.sender}>{s.sender} ×{s.n}</li>)}</ul>}
          </>)}
          <h2>Verification report</h2>
          {ver.data ? (<>
            <div className="small">{ver.data.summary.passed} passed · {ver.data.summary.failed} failed · {ver.data.generated_at}</div>
            <table className="small"><tbody>{ver.data.checks.map((c: any) => <tr key={c.name}><td>{c.ok ? <Badge kind="resolved">pass</Badge> : <Badge kind="open">fail</Badge>}</td><td>{c.name}</td><td className="muted">{c.detail}</td></tr>)}</tbody></table>
            {ver.data.limitations && <><h2>Known limitations</h2><ul className="small muted">{ver.data.limitations.map((l: string, i: number) => <li key={i}>{l}</li>)}</ul></>}
          </>) : <Empty>Run <code>python -m crisisgraph.verify</code> to produce it.</Empty>}
        </section>
      </div>
    </div>
  );
}
