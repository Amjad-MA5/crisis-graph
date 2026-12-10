import { useState } from "react";
import { postJSON, type Cite as CiteT } from "../api";
import { Cite, ErrorBox, useCtx } from "../components/Common";
import { Markdown } from "./Handover";

type Answer = { answer: string; citations: CiteT[]; lang: string; mode: string; as_of: string; caveat?: string };
const EXAMPLES: Record<string, string[]> = {
  "SYN-2027-S1": ["How much offshore wind was lost?", "Is load shedding activated?", "Wie weet dat het offshore-verlies 1,9 GW is?", "Combien de clients sont touchés en Kempen ?"],
  "SYN-2027-S2": ["How many customers are affected?", "Hoeveel branden zijn er?", "Is Courcelles 380 kV back in service?", "Qui sait que 525.000 clients sont touchés ?"],
  "SYN-2027-S3": ["How much PV was lost?", "Is the cyberattack confirmed?", "Wat is de status van Zwijndrecht-Noord?", "Quelles notifications ont été faites ?"],
};

export default function Ask() {
  const { sid, asof } = useCtx();
  const [question, setQuestion] = useState("");
  const [history, setHistory] = useState<{ q: string; a: Answer }[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const send = async (text: string) => {
    if (!text.trim()) return;
    setBusy(true); setErr(null);
    try {
      const a = await postJSON<Answer>(`/api/scenarios/${sid}/ask`, { question: text, as_of: String(asof) });
      setHistory((h) => [{ q: text, a }, ...h]);
      setQuestion("");
    } catch (e: any) { setErr(String(e.message || e)); } finally { setBusy(false); }
  };
  return (
    <div>
      <h1>Ask Crisis Graph</h1>
      <div className="small muted">Answers come only from the evidence graph up to the replay time, with sources. If the data does not support an answer, it says so. The answer comes in the language of the question (English, Dutch or French).</div>
      <form className="row" style={{ margin: "10px 0" }} onSubmit={(e) => { e.preventDefault(); send(question); }}>
        <input type="text" style={{ flex: 1, minWidth: 260 }} value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="e.g. How many customers are affected?" aria-label="Question" maxLength={500} />
        <button className="btn primary" disabled={busy}>{busy ? "…" : "Ask"}</button>
      </form>
      <div className="row small">{(EXAMPLES[sid] ?? []).map((e) => <button key={e} className="chip" onClick={() => send(e)}>{e}</button>)}</div>
      <ErrorBox e={err} />
      {history.map((h, i) => (
        <div className="card" key={i} style={{ marginTop: 10 }}>
          <div className="small muted">Q ({h.a.lang}, as of {h.a.as_of?.slice(11, 16)}, {h.a.mode})</div>
          <div style={{ fontWeight: 700, marginBottom: 6 }}>{h.q}</div>
          <Markdown text={h.a.answer} cites={h.a.citations} />
          {h.a.citations.length > 0 && <div className="small" style={{ marginTop: 6 }}>Sources: {h.a.citations.map((c, k) => <Cite key={k} c={c} n={k + 1} />)}</div>}
          {h.a.caveat && <div className="small muted" style={{ marginTop: 4 }}>{h.a.caveat}</div>}
        </div>
      ))}
    </div>
  );
}
