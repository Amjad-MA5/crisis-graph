import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import "@fontsource/space-grotesk/500.css";
import "@fontsource/space-grotesk/600.css";
import "@fontsource/space-grotesk/700.css";
import "@fontsource/inter/400.css";
import "@fontsource/inter/600.css";
import "./simple.css";
import { postJSON, q, useApi, type Cite, type Scenario } from "../api";
import HeroMap from "./HeroMap";
import { Icon, Logo } from "./icons";
import { AnswerCard, HandoverModal, SourceModal, WhyPanel } from "./Panels";
import { STORIES, type Step } from "./stories";

type Tile = { key: string; label: string; value: string; status: string; status_text: string; icon: string; changed: boolean; previous: string | null };
type Att = { kind: string; key: string; title: string; text: string; at: string; party: string };
type Feed = { t: number; at: string; kind: string; key: string; text: string; cite: Cite };
type Sit = { name: string; clock: string; tiles: Tile[]; attention: Att[]; n_attention: number; feed: Feed[]; messages: number; sources: number; statements: number };
type Replay = { start_t: number; end_t: number; marks: { t: number; type: string }[] };
type Answer = { q: string; answer: string; citations: Cite[]; mode: string };

const SHORT: Record<string, string> = { "SYN-2027-S1": "Winter storm", "SYN-2027-S2": "Substation fire", "SYN-2027-S3": "Cyber & sabotage" };
const DAY = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Brussels", weekday: "short", day: "2-digit", month: "short", year: "numeric" });
const HM = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Brussels", hour: "2-digit", minute: "2-digit", hour12: false });

function clockToMs(start: number, hhmm: string) {
  const [h, m] = hhmm.split(":").map(Number);
  const [sh, sm] = HM.format(new Date(start)).split(":").map(Number);
  return start + ((h - sh) * 60 + (m - sm)) * 60000;
}

export default function SimpleApp({ onDetails }: { onDetails: () => void }) {
  const scen = useApi<Scenario[]>("/api/scenarios");
  const params = useMemo(() => new URLSearchParams(location.search), []);
  const [sid, setSid] = useState(params.get("s") || "SYN-2027-S2");
  const rp = useApi<Replay>(`/api/scenarios/${sid}/replay`);
  const [asof, setAsof] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(5);
  const [why, setWhy] = useState<string | null>(null);
  const [source, setSource] = useState<Cite | null>(null);
  const [handover, setHandover] = useState(false);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [demo, setDemo] = useState<{ idx: number; auto: boolean } | null>(null);
  const [focus, setFocus] = useState<string | null>(null);
  const [fly, setFly] = useState<string | null>(null);
  const [stepReady, setStepReady] = useState(false);
  const anim = useRef<number | null>(null);
  const animating = useRef(false);

  // The clock can move every frame; data is fetched for the minute the clock settles on.
  const minute = Math.floor(asof / 60000) * 60000;
  const [qMin, setQMin] = useState(0);
  useEffect(() => { if (!animating.current) setQMin(minute); }, [minute]);
  const sit = useApi<Sit>(rp.data && qMin ? q(sid, "situation", qMin) : null);
  const story = STORIES[sid];

  // start of a scenario: clock at its start, or at ?t=HH:MM
  useEffect(() => {
    if (!rp.data) return;
    const t = params.get("t");
    setAsof(t && params.get("s") === sid ? clockToMs(rp.data.start_t, t) : rp.data.start_t);
    setPlaying(false); setWhy(null); setAnswer(null); setFocus(null); setFly(null);
  }, [rp.data]);

  useEffect(() => {
    if (!playing || !rp.data) return;
    const id = setInterval(() => setAsof((t) => {
      const n = t + speed * 60000;
      if (n >= rp.data!.end_t) { setPlaying(false); return rp.data!.end_t; }
      return n;
    }), 1000);
    return () => clearInterval(id);
  }, [playing, speed, rp.data]);

  // tiles flash when their value changes
  const prev = useRef<Record<string, string>>({});
  const [flash, setFlash] = useState<Set<string>>(new Set());
  useEffect(() => {
    if (!sit.data) return;
    const changed = new Set<string>();
    for (const t of sit.data.tiles) {
      if (prev.current[t.key] !== undefined && prev.current[t.key] !== t.value) changed.add(t.key);
      prev.current[t.key] = t.value;
    }
    if (changed.size) { setFlash(changed); setTimeout(() => setFlash(new Set()), 1700); }
  }, [sit.data]);

  const ask = useCallback(async (text: string, at?: number) => {
    if (!text.trim()) return;
    setQuestion(text);
    const a = await postJSON<Answer>(`/api/scenarios/${sid}/ask`, { question: text, as_of: String(at ?? minute) });
    setAnswer({ ...a, q: text });
  }, [sid, minute]);

  // ------------------------------------------------------------------ guided demo
  const animateTo = (target: number, done: () => void) => {
    if (anim.current) clearInterval(anim.current);
    const from = asof, frames = 14;
    let i = 0;
    const finish = () => { animating.current = false; setAsof(target); setQMin(Math.floor(target / 60000) * 60000); done(); };
    if (Math.abs(target - from) < 60000) { finish(); return; }
    animating.current = true;
    anim.current = window.setInterval(() => {
      i++;
      setAsof(from + ((target - from) * i) / frames);
      if (i >= frames) { clearInterval(anim.current!); anim.current = null; finish(); }
    }, 110);
  };

  // warm the server for the demo's moments, so each step appears instantly
  useEffect(() => {
    if (!rp.data || !story) return;
    let stop = false;
    (async () => {
      for (const s of story.steps) {
        if (stop) return;
        const t = Math.floor(clockToMs(rp.data!.start_t, s.t) / 60000) * 60000;
        await Promise.all([fetch(q(sid, "situation", t)), fetch(q(sid, "map", t))]).catch(() => {});
      }
    })();
    return () => { stop = true; };
  }, [rp.data, sid]);

  const runStep = (s: Step) => {
    setPlaying(false); setStepReady(false); setWhy(null); setHandover(false); setAnswer(null); setFocus(null);
    const target = clockToMs(rp.data!.start_t, s.t);
    animateTo(target, () => {
      setFocus(s.focus ?? null);
      setFly(s.fly ?? null);
      setStepReady(true);
      if (s.why) setTimeout(() => setWhy(s.why!), 900);
      if (s.ask) { setQuestion(s.ask); setTimeout(() => ask(s.ask!, Math.floor(target / 60000) * 60000), 700); }
      if (s.handover) setTimeout(() => setHandover(true), 600);
    });
  };
  useEffect(() => { if (demo && story && rp.data) runStep(story.steps[demo.idx]); }, [demo?.idx, rp.data]);
  const stepMs = (s?: Step) => (s?.ask || s?.handover || s?.why ? 13000 : 9500);
  useEffect(() => {
    if (!demo?.auto || !stepReady || !story) return;
    if (demo.idx >= story.steps.length - 1) return;
    const id = setTimeout(() => setDemo((d) => d && { ...d, idx: d.idx + 1 }), stepMs(story.steps[demo.idx]));
    return () => clearTimeout(id);
  }, [demo, stepReady]);
  const [seen, setSeen] = useState(() => localStorage.getItem("cg-demo-seen") === "1");
  const startDemo = () => { setDemo({ idx: 0, auto: true }); setSeen(true); localStorage.setItem("cg-demo-seen", "1"); };
  const endDemo = () => { setDemo(null); setFocus(null); setFly(null); setHandover(false); };

  const d = sit.data;
  const r = rp.data;
  const pct = r ? ((asof - r.start_t) / (r.end_t - r.start_t)) * 100 : 0;
  const fx = (k: string) => (focus && (focus === k) ? " focus-ring" : "");
  const step = demo && story ? story.steps[demo.idx] : null;

  return (
    <div className="sx">
      {/* ---------------------------------------------------------- header */}
      <header className="sx-head glass">
        <div className="sx-logo"><Logo />CRISIS GRAPH</div>
        <span className="sx-ex" title="All data is synthetic exercise data">EXERCISE</span>
        <nav className="sx-scen" aria-label="Scenario">
          {(scen.data ?? []).map((s) => (
            <button key={s.id} className={s.id === sid ? "on" : ""} onClick={() => { endDemo(); setSid(s.id); }}>{SHORT[s.id] ?? s.id}</button>
          ))}
        </nav>
        <div className="sx-spacer" />
        <span style={{ position: "relative" }}>
          <button className="sx-cta" onClick={startDemo} disabled={!story}>▶ Guided demo</button>
          {!seen && !demo && <span className="hint">New here? A 2-minute tour starts here</span>}
        </span>
        <button className="sx-btn" onClick={() => setHandover(true)}>Handover</button>
        <button className="sx-btn" onClick={onDetails} title="Full analyst view">Details</button>
        <div className="sx-clock"><b>{asof ? HM.format(new Date(minute)) : "--:--"}</b>
          <small>{playing && <span className="sx-live" />}{asof ? DAY.format(new Date(minute)) : ""}</small></div>
      </header>

      {/* ---------------------------------------------------------- body */}
      <div className="sx-body">
        <section className="sx-mapwrap glass" aria-label="Map">
          <HeroMap sid={sid} asof={qMin || minute} endT={r?.end_t} focusSubject={focus?.split("|")[0]} fly={fly}
                   onPick={(k) => { setWhy(k); setAnswer(null); }} />
          <div className="sx-mapnote">
            <div className="sx-funnel"><b>{d?.messages ?? 0}</b> message{d?.messages === 1 ? "" : "s"} <span className="arrow">→</span>
              <b>{d?.statements ?? 0}</b> fact{d?.statements === 1 ? "" : "s"} <span className="arrow">→</span> <b>1</b> picture</div>
            <div>{d?.name}</div>
          </div>
          <div className="sx-legend">
            <span><i style={{ background: "var(--red)" }} />out of service</span>
            <span><i style={{ background: "var(--green)" }} />back</span>
            <span><i style={{ background: "var(--amber)" }} />fire</span>
            <span><i style={{ background: "var(--violet)" }} />security</span>
          </div>
        </section>

        <aside className="sx-side" style={{ position: "relative" }}>
          <div>
            <div className="sx-sec"><span>The situation</span><span>{d ? `as of ${d.clock}` : ""}</span></div>
            <div className="sx-tiles">
              {(d?.tiles ?? []).map((t) => (
                <button key={t.key} className={`tile${flash.has(t.key) ? " flash" : ""}${fx(t.key)}`} onClick={() => { setWhy(t.key); setAnswer(null); }}>
                  <div className="lab"><Icon name={t.icon} size={16} />{t.label}</div>
                  <div className="val">{t.value}{t.previous && t.previous !== t.value && t.changed && <span className="was">{t.previous}</span>}</div>
                  <span className={`chip ${t.status}`}>{t.status_text}</span>
                </button>
              ))}
              {d && d.tiles.length === 0 && <div className="allgood" style={{ gridColumn: "1 / 3", background: "rgba(255,255,255,.03)", color: "var(--dim)" }}>Waiting for the first reports…</div>}
            </div>
          </div>
          <div className="sx-sec" style={{ marginBottom: -4 }}><span>Needs attention</span><span>{d?.n_attention ? `${d.n_attention}` : ""}</span></div>
          <div className="sx-att glass">
            {d && d.statements === 0 && <div className="allgood" style={{ background: "rgba(255,255,255,.03)", color: "var(--dim)" }}>Nothing reported yet. Press ▶ to start the clock.</div>}
            {d && d.statements > 0 && d.attention.length === 0 && (
              <div className="allgood"><span className="ic"><Icon name="check" size={26} /></span>
                <div><b>Everyone has the same picture.</b><br /><span style={{ color: "#9fdcbf", fontSize: 13 }}>No conflicting or outdated information right now.</span></div></div>
            )}
            {d?.attention.map((a, i) => (
              <button key={i} className={`att ${a.kind}${fx(a.key)}`} onClick={() => { setWhy(a.key); setAnswer(null); }}>
                <span className="ic"><Icon name={a.kind === "conflict" ? "warn" : "hourglass"} /></span>
                <span><b>{a.title}</b><span>{a.text}</span><br /><small>since {a.at} · tap for sources</small></span>
              </button>
            ))}
          </div>
          <div style={{ position: "relative" }}>
            <AnswerCard a={answer} onClose={() => setAnswer(null)} onSource={setSource} />
            <form className="sx-ask glass" onSubmit={(e) => { e.preventDefault(); ask(question); }}>
              <input value={question} onChange={(e) => setQuestion(e.target.value)} aria-label="Ask a question"
                     placeholder="Ask anything — e.g. How many customers are affected?" maxLength={300} />
              <button className="sx-cta" type="submit">Ask</button>
            </form>
          </div>
          {why && <WhyPanel sid={sid} asof={qMin || minute} k={why} onClose={() => setWhy(null)} onSource={setSource} onPick={setWhy} />}
        </aside>
      </div>

      {/* ---------------------------------------------------------- timeline */}
      <footer className="sx-foot glass">
        <button className="sx-play" onClick={() => { endDemo(); setPlaying((p) => !p); }} aria-label={playing ? "Pause" : "Play"}>{playing ? "❚❚" : "▶"}</button>
        <div>
          <div className="sx-track">
            <div className="rail" />
            <div className="prog" style={{ width: `${pct}%` }} />
            {r?.marks.map((m, i) => <div key={i} className={`mark ${m.type === "CONFLICTS_WITH" ? "c" : "k"}`}
              style={{ left: `${((m.t - r.start_t) / (r.end_t - r.start_t)) * 100}%` }} title={m.type === "CONFLICTS_WITH" ? "conflict" : "correction"} />)}
            <div className="knob" style={{ left: `${pct}%` }} />
            <input type="range" min={r?.start_t ?? 0} max={r?.end_t ?? 1} step={60000} value={asof}
                   onChange={(e) => { endDemo(); setPlaying(false); setAsof(+e.target.value); }} aria-label="Time" />
          </div>
          <div className="sx-ticks">
            <span>{r ? HM.format(new Date(r.start_t)) : ""}</span>
            <span style={{ display: "flex", gap: 10 }}>
              <span><i style={{ display: "inline-block", width: 8, height: 8, background: "var(--red)", borderRadius: 2 }} /> conflict</span>
              <span><i style={{ display: "inline-block", width: 8, height: 8, background: "var(--amber)", borderRadius: 2 }} /> correction</span>
              <span className="sx-speed">{[1, 5, 15].map((s) => <button key={s} className={speed === s ? "on" : ""} onClick={() => setSpeed(s)}>{s}×</button>)}</span>
            </span>
            <span>{r ? HM.format(new Date(r.end_t)) : ""}</span>
          </div>
          <div className="sx-feed" aria-live="polite">
            {(d?.feed ?? []).slice(0, 4).map((f) => (
              <span key={`${f.t}-${f.text}`} className={`feed ${f.kind}`} onClick={() => setWhy(f.key)}><i>{f.at}</i>{f.text}</span>
            ))}
          </div>
        </div>
      </footer>

      {/* ---------------------------------------------------------- overlays */}
      {step && story && (
        <div className="demo glass" role="dialog" aria-label="Guided demo">
          <div className="step"><span>Guided demo · {story.title}</span><span>{demo!.idx + 1} / {story.steps.length}</span></div>
          <h3>{step.title}</h3>
          <p>{step.text}</p>
          <div className="row">
            <div className="dots">{story.steps.map((_, i) => <i key={i} className={i <= demo!.idx ? "on" : ""} />)}</div>
            <button className="sx-btn" disabled={demo!.idx === 0} onClick={() => setDemo({ idx: demo!.idx - 1, auto: false })}>◀ Back</button>
            <button className="sx-btn" onClick={() => setDemo({ ...demo!, auto: !demo!.auto })}>{demo!.auto ? "❚❚ Pause" : "⏵ Auto"}</button>
            {demo!.idx < story.steps.length - 1
              ? <button className="sx-cta" onClick={() => setDemo({ idx: demo!.idx + 1, auto: demo!.auto })}>Next ▶</button>
              : <button className="sx-cta" onClick={endDemo}>Explore yourself</button>}
            <button className="sx-btn" onClick={endDemo} aria-label="Exit demo">✕</button>
          </div>
          {demo!.auto && stepReady && demo!.idx < story.steps.length - 1 &&
            <div className="timer"><div key={demo!.idx} style={{ animation: `grow ${stepMs(step)}ms linear forwards`, width: 0 }} /></div>}
        </div>
      )}
      {handover && <HandoverModal sid={sid} asof={minute} onClose={() => setHandover(false)} onSource={setSource} />}
      {source && <SourceModal sid={sid} asof={minute} cite={source} onClose={() => setSource(null)} />}
      <style>{"@keyframes grow { to { width: 100% } }"}</style>
    </div>
  );
}
