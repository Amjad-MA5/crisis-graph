import type { ReactNode } from "react";
import { q, useApi, type Cite } from "../api";
import { Icon } from "./icons";

const hm = (s?: string | null) => (s ? s.slice(11, 16) : "");

/** Text with [n] citation markers turned into small source buttons; **bold** kept. */
export function Rich({ text, cites, onSource }: { text: string; cites: Cite[]; onSource: (c: Cite) => void }) {
  const parts: ReactNode[] = text.split(/(\*\*[^*]+\*\*|\[\d+\])/g).map((p, i) => {
    if (p.startsWith("**")) return <b key={i}>{p.slice(2, -2)}</b>;
    const m = p.match(/^\[(\d+)\]$/);
    if (m && cites[+m[1] - 1]) return <button key={i} className="srcbtn" onClick={() => onSource(cites[+m[1] - 1])}>source {m[1]}</button>;
    return <span key={i}>{p}</span>;
  });
  return <>{parts}</>;
}

type Why = {
  key: string; label: string; value: string | null; status: string; status_text?: string; explanation: string;
  confidence?: { score: number; independent_sources: number };
  sources: (Cite & { role: string })[]; history: { at: string; value: string; party: string }[];
  up_to_date: string[]; outdated: string[]; confirmed_receipt?: string[];
  list?: { label: string; value: string; at: string; party: string; cite: Cite; key: string }[];
};

export function WhyPanel({ sid, asof, k, onClose, onSource, onPick }: { sid: string; asof: number; k: string; onClose: () => void; onSource: (c: Cite) => void; onPick: (k: string) => void }) {
  const { data, error } = useApi<Why>(q(sid, "why", asof, `&key=${encodeURIComponent(k)}`));
  return (
    <div className="sx-panel glass" role="dialog" aria-label="Explanation">
      <button className="xclose" onClick={onClose} aria-label="Close">✕</button>
      {error && <p>Not known at this time.</p>}
      {data && (
        <>
          <h2>{data.label}</h2>
          {data.value && <div className="big">{data.value}</div>}
          {data.status_text && <span className={`chip ${data.status}`}>{data.status_text}</span>}
          <p>{data.explanation}</p>
          {data.list && (
            <div>{data.list.map((a) => (
              <div key={a.key} className="quote" onClick={() => onPick(a.key)}>
                <div className="who">{a.at} · {a.party}</div>
                <div className="txt"><b>{a.label}</b> — {a.value}</div>
              </div>))}
            </div>
          )}
          {data.history.length > 1 && (<>
            <h3>How it changed</h3>
            <div className="hist">{data.history.map((h, i) => (
              <span key={i} style={{ display: "contents" }}>
                {i > 0 && <span style={{ color: "var(--dim)" }}>→</span>}
                <span className={`v${i === data.history.length - 1 ? " last" : ""}`} title={`${h.party}`}>{h.value} <small style={{ color: "var(--dim)" }}>{h.at}</small></span>
              </span>))}
            </div></>)}
          {(data.up_to_date.length > 0 || data.outdated.length > 0) && (<>
            <h3>Who has it</h3>
            {data.outdated.length > 0 && <div style={{ fontSize: 12, color: "#ffc2cc", marginBottom: 6 }}>May still have an old value:</div>}
            <div>{data.outdated.map((p) => <span key={p} className="pchip old">⚠ {p}</span>)}</div>
            {data.up_to_date.length > 0 && <div style={{ marginTop: 6 }}>
              <span className="pchip ok">✓ {data.up_to_date.length} teams have the current value</span>
              <div style={{ fontSize: 11, color: "var(--dim)" }}>{data.up_to_date.join(" · ")}</div></div>}</>)}
          {data.sources.length > 0 && (<>
            <h3>Sources</h3>
            {data.sources.map((s, i) => (
              <div key={i} className={`quote ${s.role}`} onClick={() => onSource(s)}>
                <div className="who">{hm(s.at)} · {s.author || s.party} · {s.channel || s.source} {s.role === "conflicts" && "· says otherwise"}</div>
                <div className="txt">“{s.span}”</div>
              </div>))}</>)}
          {data.confidence && <div style={{ fontSize: 12, color: "var(--dim)", marginTop: 10 }}>
            Trust score {data.confidence.score}/100 — who said it, how directly, how recently and how many independent sources agree.</div>}
        </>
      )}
    </div>
  );
}

type Ev = { message: Record<string, any>; at: string; delivered_to: { party: string; evidence: string }[] };

export function SourceModal({ sid, asof, cite, onClose }: { sid: string; asof: number; cite: Cite; onClose: () => void }) {
  const { data } = useApi<Ev>(q(sid, `evidence/${encodeURIComponent(cite.event)}`, asof));
  const m = data?.message;
  const text: string = m?.text ?? "";
  const a = cite.span_start ?? -1, b = cite.span_end ?? -1;
  return (
    <div className="sx-modal-bg" onClick={onClose}>
      <div className="sx-modal glass" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Original message">
        <button className="xclose" onClick={onClose} aria-label="Close">✕</button>
        <h2 style={{ marginTop: 0 }}>Original message · exercise data</h2>
        {m && (<>
          <h1>{m.author_person || m.author_raw}{m.author_role && <span style={{ fontSize: 14, color: "var(--dim)", fontWeight: 400 }}> — {m.author_role}</span>}</h1>
          <p style={{ color: "var(--dim)", fontSize: 13, marginTop: 0 }}>{hm(data!.at)} · {m.channel} · {m.lang?.toUpperCase()}</p>
          <div className="quote" style={{ cursor: "default", whiteSpace: "pre-wrap" }}>
            <div className="txt">{a >= 0 && b > a ? <>{text.slice(0, a)}<mark style={{ background: "rgba(54,226,255,.25)", color: "#fff" }}>{text.slice(a, b)}</mark>{text.slice(b)}</> : text}</div>
          </div>
          {data!.delivered_to.length > 0 && <p style={{ fontSize: 12, color: "var(--dim)" }}>Reached: {data!.delivered_to.map((d) => `${d.party} (${d.evidence})`).join(", ")}</p>}
          <p style={{ fontSize: 11, color: "var(--dim)" }}>File {m.file}</p>
        </>)}
      </div>
    </div>
  );
}

export function HandoverModal({ sid, asof, onClose, onSource }: { sid: string; asof: number; onClose: () => void; onSource: (c: Cite) => void }) {
  const { data } = useApi<{ markdown: string; citations: Cite[]; as_of: string }>(q(sid, "handover", asof, "&lang=en"));
  const download = () => {
    if (!data) return;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([data.markdown], { type: "text/markdown" }));
    a.download = `handover-${sid}-${data.as_of.slice(11, 16).replace(":", "")}.md`;
    a.click();
  };
  return (
    <div className="sx-modal-bg" onClick={onClose}>
      <div className="sx-modal glass" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Handover brief">
        <button className="xclose" onClick={onClose} aria-label="Close">✕</button>
        {!data ? <p>Writing the brief…</p> : (<>
          <div style={{ display: "flex", gap: 8, marginBottom: 8 }}>
            <button className="sx-btn" onClick={download}>⬇ Download</button>
            <button className="sx-btn" onClick={() => window.print()}>⎙ Print</button>
          </div>
          {data.markdown.split("\n").map((l, i) => {
            if (l.startsWith("# ")) return <h1 key={i}>{l.slice(2)}</h1>;
            if (l.startsWith("## ")) return <h2 key={i}>{l.slice(3)}</h2>;
            if (l.startsWith("- ")) return <li key={i} style={{ marginLeft: 16 }}><Rich text={l.slice(2)} cites={data.citations} onSource={onSource} /></li>;
            if (/^\[\d+\]/.test(l) || !l.trim()) return null;
            return <p key={i}><Rich text={l} cites={data.citations} onSource={onSource} /></p>;
          })}
        </>)}
      </div>
    </div>
  );
}

export function AnswerCard({ a, onClose, onSource }: { a: { q: string; answer: string; citations: Cite[]; mode: string } | null; onClose: () => void; onSource: (c: Cite) => void }) {
  if (!a) return null;
  const all = a.answer.split("\n").filter((l) => !/^\s+- (Who has it|Wie heeft het|Qui l'a)/.test(l));
  const second = all.findIndex((l, i) => i > 0 && !l.startsWith("  "));
  const lines = second > 0 ? all.slice(0, second) : all;
  const more = all.filter((l, i) => i >= (second > 0 ? second : all.length) && !l.startsWith("  ")).length;
  return (
    <div className="sx-answer glass">
      <button className="xclose" onClick={onClose} aria-label="Close" style={{ top: 10, right: 10 }}>✕</button>
      <div className="q"><Icon name="spark" size={14} /> {a.q}</div>
      <div className="a">{lines.map((l, i) => <div key={i} style={{ marginBottom: 4, paddingLeft: l.startsWith("  -") ? 14 : 0, color: l.startsWith("  -") ? "var(--dim)" : undefined }}>
        <Rich text={l.replace(/^\s*-\s*/, "")} cites={a.citations} onSource={onSource} /></div>)}</div>
      <div style={{ fontSize: 11, color: "var(--dim)", marginTop: 6 }}>From the evidence up to now{more > 0 ? ` · ${more} related fact(s) in Details` : ""}</div>
    </div>
  );
}
