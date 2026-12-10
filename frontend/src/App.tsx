import { useEffect, useMemo, useState } from "react";
import { fmtClock, useApi, type Cite, type Scenario } from "./api";
import { AppCtx, ErrorBox } from "./components/Common";
import { AssetDrawer, EvidenceDrawer } from "./components/Drawers";
import Overview from "./pages/Overview";
import MapPage from "./pages/MapPage";
import Conflicts from "./pages/Conflicts";
import Teams from "./pages/Teams";
import Actions from "./pages/Actions";
import Reporting from "./pages/Reporting";
import Handover from "./pages/Handover";
import Ask from "./pages/Ask";
import Quality from "./pages/Quality";

const PAGES = [
  { id: "overview", label: "Overview", ico: "◉", C: Overview },
  { id: "map", label: "Map", ico: "⌖", C: MapPage },
  { id: "conflicts", label: "Conflicts", ico: "⚠", C: Conflicts },
  { id: "teams", label: "Team awareness", ico: "👥", C: Teams },
  { id: "actions", label: "Actions", ico: "☑", C: Actions },
  { id: "reporting", label: "Reporting", ico: "⚑", C: Reporting },
  { id: "handover", label: "Handover", ico: "⇄", C: Handover },
  { id: "ask", label: "Ask Crisis Graph", ico: "?", C: Ask },
  { id: "quality", label: "Data quality", ico: "✓", C: Quality },
];
const SPEEDS = [1, 2, 5, 10, 30];

type Replay = { start_t: number; end_t: number; histogram: { t: number; n: number }[]; marks: { t: number; type: string }[] };

export default function App({ onSimple }: { onSimple?: (s: string, t: string) => void }) {
  const scen = useApi<Scenario[]>("/api/scenarios");
  const [sid, setSid] = useState<string>("");
  const [page, setPage] = useState(() => location.hash.slice(1) || "overview");
  const [asof, setAsof] = useState<number>(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(5);
  const [lang, setLang] = useState("en");
  const [evidence, setEvidence] = useState<Cite | null>(null);
  const [asset, setAsset] = useState<string | null>(null);
  const rp = useApi<Replay>(sid ? `/api/scenarios/${sid}/replay` : null);

  // Deep links: ?s=SYN-2027-S2&t=10:40#conflicts. Default: S1 at its start.
  const params = useMemo(() => new URLSearchParams(location.search), []);
  useEffect(() => {
    if (!sid && scen.data?.length) setSid(scen.data.find((s) => s.id === params.get("s"))?.id ?? scen.data[0].id);
  }, [scen.data, sid, params]);
  useEffect(() => {
    if (!rp.data) return;
    setPlaying(false);
    const t = params.get("t");
    const start = rp.data.start_t;
    if (t && /^\d{1,2}:\d{2}$/.test(t) && sid === (params.get("s") ?? sid)) {
      const [h, m] = t.split(":").map(Number);
      const local = new Date(start);
      const hh = +new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Brussels", hour: "2-digit", hour12: false }).format(local);
      const mm = local.getUTCMinutes();
      const target = start + ((h - hh) * 60 + (m - mm)) * 60000;
      setAsof(Math.min(rp.data.end_t, Math.max(start, target)));
    } else setAsof(start);
  }, [rp.data]);
  useEffect(() => { if (location.hash.slice(1) !== page) location.hash = page; }, [page]);
  useEffect(() => {
    const onHash = () => setPage(location.hash.slice(1) || "overview");
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  useEffect(() => {
    if (!playing || !rp.data) return;
    const id = setInterval(() => setAsof((t) => {
      const n = t + speed * 60000;
      if (n >= rp.data!.end_t) { setPlaying(false); return rp.data!.end_t; }
      return n;
    }), 1000);
    return () => clearInterval(id);
  }, [playing, speed, rp.data]);

  const minute = Math.floor(asof / 60000) * 60000;   // queries per replay minute (cached server-side)
  const ctx = useMemo(() => ({ sid, asof: minute, lang, openEvidence: (c: Cite) => { setAsset(null); setEvidence(c); }, openAsset: (s: string) => { setEvidence(null); setAsset(s); } }), [sid, minute, lang]);
  const P = PAGES.find((p) => p.id === page) ?? PAGES[0];
  const maxN = Math.max(1, ...(rp.data?.histogram.map((h) => h.n) ?? [1]));
  const span = rp.data ? rp.data.end_t - rp.data.start_t : 1;

  return (
    <AppCtx.Provider value={ctx}>
      <div className="app">
        <div className="top" style={{ padding: 0, display: "block" }}>
          <div className="exercise" role="note">EXERCISE — SYNTHETIC DATA — OEFENING — EXERCICE · read-only · informational only · nothing is sent</div>
          <div className="top" style={{ border: 0 }}>
            <div className="brand">Crisis Graph<small>One crisis, one consistent picture, every team informed</small></div>
            <label className="row small">Scenario
              <select value={sid} onChange={(e) => setSid(e.target.value)} aria-label="Scenario">
                {scen.data?.map((s) => <option key={s.id} value={s.id}>{s.id} — {s.name.replace(/^SYN-\d+-S\d —\s*/, "").slice(0, 60)}</option>)}
              </select>
            </label>
            <label className="row small">Language
              <select value={lang} onChange={(e) => setLang(e.target.value)} aria-label="Answer language">
                <option value="en">EN</option><option value="nl">NL</option><option value="fr">FR</option>
              </select>
            </label>
            <ErrorBox e={scen.error} />
            {onSimple && <button className="btn primary" style={{ marginLeft: "auto" }} onClick={() => onSimple(sid, new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Brussels", hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(asof)))}>← Simple view</button>}
          </div>
        </div>
        <div className="replay" aria-label="Replay controls">
          <button className="btn primary" onClick={() => setPlaying((p) => !p)} disabled={!rp.data} aria-label={playing ? "Pause" : "Play"}>{playing ? "❚❚ Pause" : "▶ Play"}</button>
          <label className="row small">Speed
            <select value={speed} onChange={(e) => setSpeed(+e.target.value)}>{SPEEDS.map((s) => <option key={s} value={s}>{s} min/s</option>)}</select>
          </label>
          <button className="btn" onClick={() => { setPlaying(false); rp.data && setAsof(rp.data.start_t); }}>⟲ Reset</button>
          <button className="btn" onClick={() => { setPlaying(false); rp.data && setAsof(rp.data.end_t); }}>⇥ End</button>
          <span className="clock" aria-live="polite">{asof ? fmtClock(minute) : "--:--"}</span>
          <div className="scrub">
            {rp.data && (
              <svg viewBox="0 0 1000 34" preserveAspectRatio="none" aria-hidden>
                {rp.data.histogram.map((h, i) => {
                  const x = ((h.t - rp.data!.start_t) / span) * 1000;
                  const hgt = (h.n / maxN) * 26;
                  return <rect key={i} x={x} y={30 - hgt} width={Math.max(2, (300000 / span) * 1000 - 1)} height={hgt} fill="#2c3d63" />;
                })}
                {rp.data.marks.map((m, i) => {
                  const x = ((m.t - rp.data!.start_t) / span) * 1000;
                  return <rect key={`m${i}`} x={x} y={0} width={2} height={34} fill={m.type === "CONFLICTS_WITH" ? "#ff6b6b" : "#ffd166"} />;
                })}
              </svg>
            )}
            <input type="range" min={rp.data?.start_t ?? 0} max={rp.data?.end_t ?? 1} step={60000} value={asof}
              onChange={(e) => { setPlaying(false); setAsof(+e.target.value); }} aria-label="Replay time" />
          </div>
          <span className="small muted">bars: messages per 5 min · <span style={{ color: "#ff6b6b" }}>red</span>: conflict · <span style={{ color: "#ffd166" }}>yellow</span>: correction</span>
        </div>
        <nav className="nav" aria-label="Sections">
          {PAGES.map((p) => (
            <button key={p.id} className={p.id === page ? "on" : ""} onClick={() => setPage(p.id)} aria-current={p.id === page}>
              <span className="ico" aria-hidden>{p.ico}</span>{p.label}
            </button>
          ))}
        </nav>
        <main className="main">{sid && asof ? <P.C /> : <div className="loading">Loading scenarios…</div>}</main>
      </div>
      {evidence && <EvidenceDrawer cite={evidence} onClose={() => setEvidence(null)} />}
      {asset && <AssetDrawer subject={asset} onClose={() => setAsset(null)} />}
    </AppCtx.Provider>
  );
}
