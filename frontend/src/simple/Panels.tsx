import { useState, type ReactNode } from "react";
import { postJSON, q, useApi, type Cite } from "../api";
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
  expert?: { id: string; kind: string; label: string; note?: string; value?: string; at: string; withdrawn: boolean }[];
  expert_now?: { kind: string; label: string; value?: string; note?: string } | null;
};

export type Expert = { author: string; role: string };
export function useExpert(): [Expert | null, (e: Expert | null) => void] {
  const [e, setE] = useState<Expert | null>(() => { try { return JSON.parse(localStorage.getItem("cg-expert") || "null"); } catch { return null; } });
  return [e, (x) => { setE(x); x ? localStorage.setItem("cg-expert", JSON.stringify(x)) : localStorage.removeItem("cg-expert"); }];
}

/** Who is giving expert input on this device (kept locally; shown on every input). */
export function ExpertLogin({ expert, setExpert }: { expert: Expert | null; setExpert: (e: Expert | null) => void }) {
  const [name, setName] = useState(""); const [role, setRole] = useState("");
  if (expert) return <div className="exp-who">You: <b>{expert.author}</b>{expert.role && ` · ${expert.role}`} <button className="linkbtn" onClick={() => setExpert(null)}>change</button></div>;
  return (
    <form className="exp-login" onSubmit={(e) => { e.preventDefault(); if (name.trim()) setExpert({ author: name.trim(), role: role.trim() }); }}>
      <input placeholder="Your name" value={name} onChange={(e) => setName(e.target.value)} aria-label="Your name" maxLength={80} />
      <input placeholder="Role (e.g. CCP duty officer)" value={role} onChange={(e) => setRole(e.target.value)} aria-label="Your role" maxLength={80} />
      <button className="sx-btn" type="submit">Sign in to add input</button>
    </form>
  );
}

export async function annotate(sid: string, asof: number, body: Record<string, unknown>) {
  return postJSON(`/api/scenarios/${sid}/annotations`, { ...body, as_of: String(asof) });
}

function ExpertBox({ sid, asof, k, data, onChanged }: { sid: string; asof: number; k: string; data: Why; onChanged: () => void }) {
  const [expert, setExpert] = useExpert();
  const [mode, setMode] = useState<"" | "correct">("");
  const [value, setValue] = useState(""); const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const send = async (kind: string, extra: Record<string, unknown> = {}) => {
    if (!expert) return;
    setErr(null);
    try { await annotate(sid, asof, { key: k, kind, author: expert.author, role: expert.role, note: note || undefined, ...extra }); setMode(""); setNote(""); setValue(""); onChanged(); }
    catch (e: any) { setErr(String(e.message || e)); }
  };
  return (
    <div className="expbox">
      <h3>Expert input <span className="muted-s">— you stay in control; nothing is sent</span></h3>
      {data.expert_now && <div className={`expnow ${data.expert_now.kind}`}>👤 {data.expert_now.label}{data.expert_now.value && `: ${data.expert_now.value}`}{data.expert_now.note && ` — “${data.expert_now.note}”`}</div>}
      <ExpertLogin expert={expert} setExpert={setExpert} />
      {expert && (<>
        <div className="exp-actions">
          <button className="sx-btn ok" onClick={() => send("verify")}>✓ Verify</button>
          <button className="sx-btn warn" onClick={() => send("doubt")}>? Doubt</button>
          <button className="sx-btn" onClick={() => setMode(mode ? "" : "correct")}>✎ Correct</button>
        </div>
        {mode === "correct" && <input className="exp-in" placeholder="Correct value (e.g. 510,000 customers)" value={value} onChange={(e) => setValue(e.target.value)} maxLength={80} />}
        <input className="exp-in" placeholder="Note (optional): why, source, call…" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />
        {mode === "correct" && <button className="sx-cta" disabled={!value.trim()} onClick={() => send("correct", { value })}>Save correction</button>}
      </>)}
      {err && <div className="err-s">{err}</div>}
      {(data.expert ?? []).length > 0 && <div className="exp-log">{data.expert!.map((a) => (
        <div key={a.id} className={a.withdrawn ? "withdrawn" : ""}>{a.at} · {a.label}{a.value && `: ${a.value}`}{a.note && ` — “${a.note}”`}
          {!a.withdrawn && expert && <button className="linkbtn" onClick={() => send("withdraw", { target: a.id })}>withdraw</button>}</div>))}</div>}
    </div>
  );
}

export function WhyPanel({ sid, asof, k, rev, onClose, onSource, onPick, onChanged }: { sid: string; asof: number; k: string; rev: number; onClose: () => void; onSource: (c: Cite) => void; onPick: (k: string) => void; onChanged: () => void }) {
  const { data, error } = useApi<Why>(q(sid, "why", asof, `&key=${encodeURIComponent(k)}&rev=${rev}`));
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
          {data.key !== "assets" && <ExpertBox sid={sid} asof={asof} k={k} data={data} onChanged={onChanged} />}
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

export function ReportsModal({ sid, asof, onClose, onSource, initial = "report" }: { sid: string; asof: number; onClose: () => void; onSource: (c: Cite) => void; initial?: "report" | "handover" }) {
  const [tab, setTab] = useState<"report" | "handover">(initial);
  const [lang, setLang] = useState("en");
  const { data } = useApi<{ markdown: string; citations: Cite[]; as_of: string; summary_by_ai?: boolean }>(q(sid, tab, asof, `&lang=${lang}`));
  const download = () => {
    if (!data) return;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([data.markdown], { type: "text/markdown" }));
    a.download = `${tab === "report" ? "management-report" : "handover"}-${sid}-${data.as_of.slice(11, 16).replace(":", "")}-${lang}.md`;
    a.click();
  };
  return (
    <div className="sx-modal-bg" onClick={onClose}>
      <div className="sx-modal glass" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Reports">
        <button className="xclose" onClick={onClose} aria-label="Close">✕</button>
        <div className="rep-bar">
          <div className="sx-scen">
            <button className={tab === "report" ? "on" : ""} onClick={() => setTab("report")}>Management report</button>
            <button className={tab === "handover" ? "on" : ""} onClick={() => setTab("handover")}>Shift handover</button>
          </div>
          <div className="sx-scen">{["en", "nl", "fr"].map((l) => <button key={l} className={lang === l ? "on" : ""} onClick={() => setLang(l)}>{l.toUpperCase()}</button>)}</div>
          <button className="sx-btn" onClick={download} disabled={!data}>⬇ Download</button>
          <button className="sx-btn" onClick={() => window.print()}>⎙ Print</button>
        </div>
        {!data ? <p>Writing…</p> : (<>
          {tab === "report" && data.summary_by_ai !== undefined && <div className={`aichip ${data.summary_by_ai ? "on" : ""}`}>{data.summary_by_ai ? "✦ Summary drafted by AI — check before use" : "Summary assembled from the facts (AI off)"}</div>}
          {data.markdown.split("\n").map((l, i) => {
            if (l.startsWith("# ")) return <h1 key={i}>{l.slice(2)}</h1>;
            if (l.startsWith("## ")) return <h2 key={i}>{l.slice(3)}</h2>;
            if (l.startsWith("- ")) return <li key={i} style={{ marginLeft: 16 }}><Rich text={l.slice(2)} cites={data.citations} onSource={onSource} /></li>;
            if (/^\[\d+\]/.test(l) || !l.trim()) return null;
            if (l.startsWith("*") && l.endsWith("*")) return <p key={i} style={{ color: "var(--dim)", fontSize: 12 }}>{l.slice(1, -1)}</p>;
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
      <div className="q"><Icon name="spark" size={14} /> {a.q} {a.mode.includes("ai") && <span className="aichip on" style={{ marginLeft: 6 }}>✦ AI</span>}</div>
      <div className="a">{lines.map((l, i) => <div key={i} style={{ marginBottom: 4, paddingLeft: l.startsWith("  -") ? 14 : 0, color: l.startsWith("  -") ? "var(--dim)" : undefined }}>
        <Rich text={l.replace(/^\s*-\s*/, "")} cites={a.citations} onSource={onSource} /></div>)}</div>
      <div style={{ fontSize: 11, color: "var(--dim)", marginTop: 6 }}>From the evidence up to now{more > 0 ? ` · ${more} related fact(s) in Details` : ""}</div>
    </div>
  );
}
