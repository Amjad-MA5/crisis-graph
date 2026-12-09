import { createContext, useContext, type ReactNode } from "react";
import type { Cite as CiteT, Confidence } from "../api";

export type Ctx = { sid: string; asof: number; openEvidence: (c: CiteT) => void; openAsset: (subject: string) => void; lang: string };
export const AppCtx = createContext<Ctx>({ sid: "", asof: 0, openEvidence: () => {}, openAsset: () => {}, lang: "en" });
export const useCtx = () => useContext(AppCtx);

const ICON: Record<string, string> = {
  critical: "▲", high: "▲", medium: "◆", low: "●", open: "⚠", resolved: "✔", conflicted: "⚠", corroborated: "✔",
  outdated: "⏱", ack: "✔", receipt: "☎", source: "✎", addressed: "✉", broadcast: "📣", public: "🌐", out: "✖",
  in_service: "✔", fire: "🔥", security: "🛡", mentioned: "•", reported: "•", uncertain: "?", closed: "✔",
};

export function Badge({ kind, children }: { kind: string; children?: ReactNode }) {
  const cls = ["critical", "high", "medium", "low"].includes(kind) ? `lv-${kind}` : `st-${kind.replace(/\s.*/, "")}`;
  return <span className={`badge ${cls}`}><span aria-hidden>{ICON[kind] ?? "•"}</span>{children ?? kind}</span>;
}

export function Cite({ c, n }: { c?: CiteT | null; n?: number | string }) {
  const { openEvidence } = useCtx();
  if (!c || !c.event) return null;
  return (
    <button className="cite" title={`${c.source ?? ""} ${c.event}`} onClick={() => openEvidence(c)} aria-label={`Open source ${c.event}`}>
      {n !== undefined ? `[${n}]` : "source"}
    </button>
  );
}

export function ConfidenceView({ c }: { c?: Confidence | null }) {
  if (!c) return <span className="muted small">no score</span>;
  return (
    <div>
      <div className="row small"><b>{c.score}/100</b><span className="muted">heuristic, not a probability</span></div>
      {Object.entries(c.components).map(([k, v]) => (
        <div className="conf" key={k}>
          <span className="muted">{k} ({v.weight}%)</span>
          <div className="bar" aria-label={`${k} ${Math.round(v.value * 100)}%`}><div style={{ width: `${v.value * 100}%` }} /></div>
          <span>{v.points.toFixed(1)}</span>
        </div>
      ))}
      <div className="small muted">{c.independent_sources} independent source(s); last update {c.age_min} min ago</div>
      {c.missing.length > 0 && <div className="small">Missing: {c.missing.join("; ")}</div>}
    </div>
  );
}

export function Loading({ what = "Loading" }: { what?: string }) { return <div className="loading">{what}…</div>; }
export function ErrorBox({ e }: { e: string | null }) { return e ? <div className="err">Error: {e}</div> : null; }
export function Empty({ children }: { children: ReactNode }) { return <div className="muted">{children}</div>; }
