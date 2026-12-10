import { useState, type ReactNode } from "react";
import { q, useApi, type Cite as CiteT } from "../api";
import { Cite, ErrorBox, Loading, useCtx } from "../components/Common";

/** Minimal markdown: headings, bullets, bold, [n] citations. */
export function Markdown({ text, cites }: { text: string; cites: CiteT[] }) {
  const inline = (s: string): ReactNode[] =>
    s.split(/(\*\*[^*]+\*\*|\[\d+\])/g).map((p, i) => {
      if (p.startsWith("**")) return <b key={i}>{p.slice(2, -2)}</b>;
      const m = p.match(/^\[(\d+)\]$/);
      if (m) return <Cite key={i} c={cites[+m[1] - 1]} n={m[1]} />;
      return <span key={i}>{p}</span>;
    });
  return (
    <div className="md">
      {text.split("\n").map((l, i) => {
        if (l.startsWith("# ")) return <h1 key={i}>{inline(l.slice(2))}</h1>;
        if (l.startsWith("## ")) return <h2 key={i}>{inline(l.slice(3))}</h2>;
        if (l.startsWith("  - ")) return <div key={i} style={{ marginLeft: 28 }} className="small">– {inline(l.slice(4))}</div>;
        if (l.startsWith("- ")) return <div key={i} style={{ marginLeft: 12 }}>• {inline(l.slice(2))}</div>;
        if (!l.trim()) return <div key={i} style={{ height: 6 }} />;
        return <p key={i} style={{ margin: "4px 0" }}>{inline(l)}</p>;
      })}
    </div>
  );
}

function download(name: string, text: string, type: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
}

export default function Handover() {
  const { sid, asof, lang } = useCtx();
  const [since, setSince] = useState(60);
  // a fresh mount per language and option: the previous version never stays on screen while the new one loads
  return <HandoverBody key={`${sid}|${lang}|${since}`} {...{ sid, asof, lang, since, setSince }} />;
}

function HandoverBody({ sid, asof, lang, since, setSince }: { sid: string; asof: number; lang: string; since: number; setSince: (n: number) => void }) {
  const { data, error } = useApi<any>(q(sid, "handover", asof, `&lang=${lang}&since=${asof - since * 60000}`));
  if (error) return <ErrorBox e={error} />;
  if (!data) return <Loading what={`Preparing the brief in ${lang === "nl" ? "Dutch" : lang === "fr" ? "French" : "English"}`} />;
  const stamp = data.as_of.slice(0, 16).replace(/[:T]/g, "");
  return (
    <div>
      <div className="row" style={{ marginBottom: 10 }}>
        <label className="small">Changes since <select value={since} onChange={(e) => setSince(+e.target.value)}>
          <option value={30}>30 min</option><option value={60}>1 h</option><option value={120}>2 h</option><option value={240}>4 h</option></select></label>
        <button className="btn" onClick={() => download(`handover-${sid}-${stamp}.md`, data.markdown, "text/markdown")}>⬇ Markdown</button>
        <button className="btn" onClick={() => download(`handover-${sid}-${stamp}.json`, JSON.stringify(data, null, 2), "application/json")}>⬇ JSON</button>
        <button className="btn" onClick={() => window.print()}>⎙ Print / PDF</button>
        <span className="small muted">Generated locally at the replay time. Language follows the selector at the top. Nothing is sent.</span>
      </div>
      <div className="card"><Markdown text={data.markdown} cites={data.citations} /></div>
    </div>
  );
}
