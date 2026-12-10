import { useEffect, useState, type ReactNode } from "react";
import { downloadPdf, postJSON, q, useApi, type Cite } from "../api";
import { Icon } from "./icons";

const hm = (s?: string | null) => (s ? s.slice(11, 16) : "");

/** Text with [n] citation markers turned into small source buttons; **bold** kept. */
export function Rich({ text, cites, onSource }: { text: string; cites: Cite[]; onSource: (c: Cite) => void }) {
  const parts: ReactNode[] = text.replace(/\[(\d+(?:,\s*\d+)+)\]/g, (_, ns: string) => ns.split(",").map((n) => `[${n.trim()}]`).join("")).split(/(\*\*[^*]+\*\*|\[\d+\])/g).map((p, i) => {
    if (p.startsWith("**")) return <b key={i}>{p.slice(2, -2)}</b>;
    const m = p.match(/^\[(\d+)\]$/);
    if (m && cites[+m[1] - 1]) return <button key={i} className="srcbtn" onClick={() => onSource(cites[+m[1] - 1])}>source {m[1]}</button>;
    return <span key={i}>{p}</span>;
  });
  return <>{parts}</>;
}

type Why = {
  key: string; label: string; value: string | null; status: string; status_text?: string; explanation: string; meaning?: string; weather?: { value: string; at: string; cite: Cite } | null;
  power?: { text: string; rows: { label: string; text: string; at: string; left: number; cite: Cite }[] } | null;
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
export function ExpertLogin({ expert, setExpert, cta = "Sign in to add input" }: { expert: Expert | null; setExpert: (e: Expert | null) => void; cta?: string }) {
  const [name, setName] = useState(""); const [role, setRole] = useState("");
  if (expert) return <div className="exp-who">You: <b>{expert.author}</b>{expert.role && ` · ${expert.role}`} <button className="linkbtn" onClick={() => setExpert(null)}>change</button></div>;
  return (
    <form className="exp-login" onSubmit={(e) => { e.preventDefault(); if (name.trim()) setExpert({ author: name.trim(), role: role.trim() }); }}>
      <input placeholder="Your name" value={name} onChange={(e) => setName(e.target.value)} aria-label="Your name" maxLength={80} />
      <input placeholder="Role (e.g. CCP duty officer)" value={role} onChange={(e) => setRole(e.target.value)} aria-label="Your role" maxLength={80} />
      <button className="sx-btn" type="submit">{cta}</button>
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
      {data.expert_now && <div className={`expnow ${data.expert_now.kind}`}>{data.expert_now.label}{data.expert_now.value && `: ${data.expert_now.value}`}{data.expert_now.note && ` — “${data.expert_now.note}”`}</div>}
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
          {data.meaning && <p className="meaning"><b>Why it matters</b> {data.meaning}</p>}
          {data.weather && (<><h3>Weather at the time</h3>
            <div className="quote" onClick={() => onSource(data.weather!.cite)}><div className="who">{data.weather.at} · Weather service</div><div className="txt">{data.weather.value}</div></div></>)}
          {data.power && data.power.rows.length > 0 && (<>
            <h3>Power coming back</h3>
            <p style={{ margin: "0 0 8px" }}><b>{data.power.text}</b>, added up from the grid companies' own reports.</p>
            {data.power.rows.map((r) => (
              <div key={r.label} className={`quote ${r.left === 0 ? "back" : ""}`} onClick={() => onSource(r.cite)}>
                <div className="who">{r.at}</div><div className="txt"><b>{r.label}</b>: {r.text}</div></div>))}</>)}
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

type Doc = { id: string; filename: string; markdown: string; citations: Cite[]; as_of: string; summary_by_ai?: boolean; translated_by_ai?: boolean };
const LANGS: Record<string, string> = { en: "English", nl: "Dutch", fr: "French" };
const LANG_CODES: Record<string, string> = { en: "EN", nl: "NL", fr: "FR" };

/** One version of a document. Mounted fresh for every tab / language / option, so an old version never stays on screen. */
function ReportBody({ path, tab, lang, onSource, onReady }: { path: string; tab: "report" | "handover"; lang: string; onSource: (c: Cite) => void; onReady: (d: Doc | null) => void }) {
  const { data, error } = useApi<Doc>(path);
  useEffect(() => { onReady(data); }, [data]);
  if (error) return <div className="rep-load" role="alert"><p>This version could not be loaded. Close this window and try again.</p></div>;
  if (!data) return (
    <div className="rep-load" role="status" aria-live="polite">
      <div className="rep-spin"><span className="spinner" aria-hidden="true" />Preparing the {tab === "report" ? "report" : "handover"} in {LANGS[lang]}…</div>
      {[62, 94, 88, 40, 91, 85, 70].map((w, i) => <div key={i} className="skel" style={{ width: `${w}%` }} />)}
    </div>
  );
  return (
    <div className="rep-doc">
      <div className="rep-tags">
        {tab === "report" && data.summary_by_ai !== undefined && <span className={`aichip ${data.summary_by_ai ? "on" : ""}`}>{data.summary_by_ai ? "Summary drafted by AI. Check before use." : "Summary assembled from the facts (AI off)"}</span>}
        {data.translated_by_ai && <span className="aichip on">Translated by AI. Numbers checked.</span>}
      </div>
      {data.markdown.split("\n").map((l, i) => {
        if (l.startsWith("# ")) return <h1 key={i}>{l.slice(2)}</h1>;
        if (l.startsWith("## ")) return <h2 key={i}>{l.slice(3)}</h2>;
        if (l.startsWith("- ")) return <li key={i} style={{ marginLeft: 16 }}><Rich text={l.slice(2)} cites={data.citations} onSource={onSource} /></li>;
        if (l.startsWith("  - ")) return <div key={i} className="rep-sub"><Rich text={l.slice(4)} cites={data.citations} onSource={onSource} /></div>;
        if (/^\[\d+\]/.test(l) || !l.trim()) return null;
        if (l.startsWith("*") && !l.startsWith("**") && l.endsWith("*")) return <p key={i} style={{ color: "var(--dim)", fontSize: 12 }}>{l.slice(1, -1)}</p>;
        return <p key={i}><Rich text={l} cites={data.citations} onSource={onSource} /></p>;
      })}
    </div>
  );
}

export function ReportsModal({ sid, asof, onClose, onSource, initial = "report" }: { sid: string; asof: number; onClose: () => void; onSource: (c: Cite) => void; initial?: "report" | "handover" }) {
  const [tab, setTab] = useState<"report" | "handover">(initial);
  const [lang, setLang] = useState("en");
  const [withPublic, setWithPublic] = useState(false);
  const [doc, setDoc] = useState<{ path: string; data: Doc } | null>(null);
  const path = q(sid, tab, asof, `&lang=${lang}${withPublic ? "&public=true" : ""}`);
  const ready = doc?.path === path ? doc.data : null;      // only the version on screen can be downloaded or printed
  const [pdf, setPdf] = useState("");               // "", "busy" or what went wrong
  useEffect(() => setPdf(""), [path]);
  const download = async () => {
    if (!ready) return;
    setPdf("busy");
    try { await downloadPdf(ready.id, ready.filename); setPdf(""); }
    catch (e) { setPdf(e instanceof Error ? e.message : "The PDF could not be made. Please try again."); }
  };
  return (
    <div className="sx-modal-bg" onClick={onClose}>
      <div className="sx-modal rep glass" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Reports" aria-busy={!ready}>
        <button className="xclose" onClick={onClose} aria-label="Close">✕</button>
        <div className="rep-bar">
          <div className="sx-scen">
            <button className={tab === "report" ? "on" : ""} onClick={() => setTab("report")}>Management report</button>
            <button className={tab === "handover" ? "on" : ""} onClick={() => setTab("handover")}>Shift handover</button>
          </div>
          <div className="sx-scen" aria-label="Language">{Object.keys(LANGS).map((l) =>
            <button key={l} className={lang === l ? "on" : ""} aria-pressed={lang === l} title={LANGS[l]} onClick={() => setLang(l)}>{LANG_CODES[l]}</button>)}</div>
          <button className="sx-btn" onClick={download} disabled={!ready || pdf === "busy"}>{pdf === "busy" ? "Making the PDF…" : "⬇ Download PDF"}</button>
          <button className="sx-btn" onClick={() => ready && window.open(`/api/reports/${ready.id}/pdf?view=true`, "_blank")} disabled={!ready} title="Opens the PDF, ready to print">⎙ Print</button>
          <label className="chk"><input type="checkbox" checked={withPublic} onChange={(e) => setWithPublic(e.target.checked)} /> Add public market data</label>
        </div>
        {pdf && pdf !== "busy" && <p role="alert" className="rep-err">{pdf}</p>}
        <ReportBody key={path} path={path} tab={tab} lang={lang} onSource={onSource} onReady={(d) => setDoc(d ? { path, data: d } : null)} />
      </div>
    </div>
  );
}

export function AnswerCard({ a, busy, onClose, onSource }: { a: { q: string; answer: string; citations: Cite[]; mode: string } | null; busy?: string | null; onClose: () => void; onSource: (c: Cite) => void }) {
  if (busy) return (
    <div className="sx-answer glass" role="status" aria-live="polite">
      <div className="q"><Icon name="spark" size={14} /> {busy}</div>
      <div className="rep-spin"><span className="spinner" aria-hidden="true" />Looking through the messages…</div>
    </div>
  );
  if (!a) return null;
  const all = a.answer.split("\n");
  // a list of warnings is shown whole; for a fact question, the first fact is the answer
  const whole = all.some((l) => l.includes("Suggested check")) || a.mode.includes("ai") || a.mode === "search" || a.mode === "none";
  const second = whole ? -1 : all.findIndex((l, i) => i > 0 && !l.startsWith("  "));
  const lines = second > 0 ? all.slice(0, second) : all;
  return (
    <div className="sx-answer glass">
      <button className="xclose" onClick={onClose} aria-label="Close" style={{ top: 10, right: 10 }}>✕</button>
      <div className="q"><Icon name="spark" size={14} /> {a.q} {a.mode.includes("ai") && <span className="aichip on" style={{ marginLeft: 6 }}>AI</span>}</div>
      <div className="a">{lines.map((l, i) => <div key={i} className={l.startsWith("  -") ? "sub" : ""}>
        <Rich text={l.replace(/^\s*-\s*/, "")} cites={a.citations} onSource={onSource} /></div>)}</div>
      <div style={{ fontSize: 11, color: "var(--dim)", marginTop: 6 }}>Only from the messages received so far.</div>
    </div>
  );
}

const READ: [string, string][] = [
  ["Bottom line", "The whole situation in one or two sentences, with what to look at first."],
  ["Key numbers", "Tap one to see who said it, when, and the original message."],
  ["Needs attention", "Someone has wrong or old information. You see why it matters and what to check."],
  ["Map", "Belgium's electricity grid. Red is out of service, green is back, amber is a fire, purple is a security incident."],
  ["Timeline", "Drag it to see exactly what was known at any moment."],
];
const WHO: [string, string][] = [
  ["NCCN", "National Crisis Centre, coordinates the national response"],
  ["CCP", "Elia's control room"],
  ["NCC", "Elia's national dispatching"],
  ["CCNO, CC-Sud", "Elia's regional teams, north and south"],
  ["CCC", "Elia's communications team"],
  ["CCI", "Elia's infrastructure team"],
  ["SOC", "Elia's security centre"],
  ["CCB", "National cyber security centre"],
  ["Fluvius, ORES, Sibelga, RESA", "The companies that bring electricity to homes"],
];
const WORDS: [string, string][] = [
  ["Load lost", "Electricity that people and companies suddenly could not use"],
  ["Load shedding", "Planned, short power cuts that protect the rest of the grid"],
  ["MW, GW", "Amounts of power. 1 GW (1,000 MW) is about one nuclear reactor"],
  ["Estimate", "A calculated number. Nobody has counted yet"],
  ["Sources disagree", "Two sources say different things. Tap to see both"],
];

export function HelpModal({ onClose }: { onClose: () => void }) {
  const rows = (xs: [string, string][]) => <dl className="help">{xs.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>;
  return (
    <div className="sx-modal-bg" onClick={onClose}>
      <div className="sx-modal glass" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="How to read this screen">
        <button className="xclose" onClick={onClose} aria-label="Close">✕</button>
        <h1>How to read this screen</h1>
        <p>Crisis Graph reads every message in a crisis and shows one picture that everyone can trust. It informs people. It never sends anything and never controls the grid.</p>
        {rows(READ)}
        <h2>Who is who</h2>
        {rows(WHO)}
        <h2>Words you may see</h2>
        {rows(WORDS)}
      </div>
    </div>
  );
}
