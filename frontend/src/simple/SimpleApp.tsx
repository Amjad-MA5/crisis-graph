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
import { AnswerCard, ExpertLogin, HelpModal, ReportsModal, SourceModal, WhyPanel, annotate, useExpert } from "./Panels";
import { ContextCard, ContextPanel } from "./ContextCard";
import { EnergyModal } from "./EnergyPanel";
import { STORIES, type Step } from "./stories";

type Tile = { key: string; label: string; value: string; status: string; status_text: string; sub?: string; sub_ok?: boolean; icon: string; changed: boolean; previous: string | null;
  system_value?: string; expert?: { kind: string; label: string; note?: string } | null };
type Att = { kind: string; key: string; title: string; text: string; at: string; party: string; meaning?: string; next?: string; urgency?: string; source?: boolean; cite?: Cite };
type Health = { ai?: { provider: string; model: string | null; cloud: boolean; ai: boolean } };
type Feed = { t: number; at: string; kind: string; key: string; text: string; cite: Cite };
type Sit = { bottom_line?: { level: string; text: string }; name: string; clock: string; tiles: Tile[]; attention: Att[]; attention_all?: Att[]; n_attention: number; n_handled?: number; feed: Feed[]; messages: number; sources: number; statements: number };
type Replay = { start_t: number; end_t: number; marks: { t: number; type: string }[] };
type Answer = { q: string; answer: string; citations: Cite[]; mode: string };

const SHORT: Record<string, string> = { "SYN-2027-S1": "Winter storm", "SYN-2027-S2": "Substation fire", "SYN-2027-S3": "Cyber & sabotage", "LIVE-DEMO": "Live feed" };
const QUICK_ANY = ["What's going on?", "What needs attention?", "What changed?"];
const QUICK: Record<string, string[]> = {
  "SYN-2027-S1": ["What's going on?", "Is load shedding activated?", "How much offshore wind was lost?", "Who has old information?"],
  "SYN-2027-S2": ["What's going on?", "How many customers are affected?", "Who has old information?", "Hoeveel branden zijn er?"],
  "SYN-2027-S3": ["What's going on?", "Is the cyberattack confirmed?", "How much solar power was lost?", "Who has old information?"],
};
const DAY = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Brussels", weekday: "short", day: "2-digit", month: "short", year: "numeric" });
const HM = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Brussels", hour: "2-digit", minute: "2-digit", hour12: false });

function clockToMs(start: number, hhmm: string) {
  const [h, m] = hhmm.split(":").map(Number);
  const [sh, sm] = HM.format(new Date(start)).split(":").map(Number);
  return start + ((h - sh) * 60 + (m - sm)) * 60000;
}

/** The moment each scenario opens on: something has happened and there is something to look at. */
const OPEN_AT: Record<string, string> = { "SYN-2027-S1": "18:31", "SYN-2027-S2": "08:40", "SYN-2027-S3": "13:40" };

export default function SimpleApp({ onDetails }: { onDetails: (s: string, t: string) => void }) {
  const [tick, setTick] = useState(0);
  const scen = useApi<(Scenario & { mode?: string })[]>(`/api/scenarios?t=${Math.floor(tick / 6)}`);
  const health = useApi<Health>("/api/health");
  const params = useMemo(() => new URLSearchParams(location.search), []);
  const [sid, setSid] = useState(params.get("s") || "SYN-2027-S2");
  const list = useMemo(() => [...(scen.data ?? [])].sort((x, y) => Number(x.mode === "live") - Number(y.mode === "live")), [scen.data]);
  const isLive = scen.data?.find((x) => x.id === sid)?.mode === "live";
  const [follow, setFollow] = useState(true);
  useEffect(() => { if (!isLive) return; const id = setInterval(() => setTick((x) => x + 1), 5000); return () => clearInterval(id); }, [isLive]);
  const rp = useApi<Replay>(`/api/scenarios/${sid}/replay${isLive ? `?t=${tick}` : ""}`);
  const [expert, setExpert] = useExpert();
  const [signFor, setSignFor] = useState<Att | null>(null);
  const [rev, setRev] = useState(0);
  const [reports, setReports] = useState<null | "report" | "handover">(null);
  const [asof, setAsof] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(5);
  const [why, setWhy] = useState<string | null>(null);
  const [ctxOpen, setCtxOpen] = useState(false);
  const [source, setSource] = useState<Cite | null>(null);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const [askFocus, setAskFocus] = useState(false);
  const [help, setHelp] = useState(false);
  const [energy, setEnergy] = useState(false);
  const [allAtt, setAllAtt] = useState(false);
  // a warning opens the fact behind it, or the original message when the message itself is the evidence
  const openAtt = (a: Att) => { setAnswer(null); if (a.source && a.cite) setSource(a.cite); else setWhy(a.key); };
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
  const sit = useApi<Sit>(rp.data && qMin ? q(sid, "situation", qMin, `&rev=${rev}${isLive ? `&t=${tick}` : ""}`) : null);
  const story = STORIES[sid];

  // start of a scenario: clock at its start, or at ?t=HH:MM
  const startOf = rp.data?.start_t;
  useEffect(() => {
    if (!rp.data) return;
    const t = params.get("t");
    if (isLive) setAsof(rp.data.end_t);
    else {
      const open = t && params.get("s") === sid ? t : OPEN_AT[sid];
      setAsof(open ? Math.min(rp.data.end_t, clockToMs(rp.data.start_t, open)) : rp.data.start_t);
    }
    setPlaying(false); setWhy(null); setAnswer(null); setFocus(null); setFly(null); setFollow(true);
  }, [sid, startOf, isLive]);
  // live: follow the newest message unless the user scrolled back in time
  useEffect(() => { if (isLive && follow && rp.data) setAsof(rp.data.end_t); }, [isLive, follow, rp.data?.end_t]);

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
    setQuestion(text); setAnswer(null); setAsking(text); setAskFocus(false);
    try {
      const a = await postJSON<Answer>(`/api/scenarios/${sid}/ask`, { question: text, as_of: String(at ?? minute) });
      setAnswer({ ...a, q: text });
    } catch {
      setAnswer({ q: text, answer: "The question could not be answered right now. Please try again.", citations: [], mode: "none" });
    } finally { setAsking(null); }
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
    setPlaying(false); setStepReady(false); setWhy(null); setReports(null); setAnswer(null); setFocus(null);
    const target = clockToMs(rp.data!.start_t, s.t);
    animateTo(target, () => {
      setFocus(s.focus ?? null);
      setFly(s.fly ?? null);
      setStepReady(true);
      if (s.why) setTimeout(() => setWhy(s.why!), 900);
      if (s.ask) { setQuestion(s.ask); setTimeout(() => ask(s.ask!, Math.floor(target / 60000) * 60000), 700); }
      if (s.handover) setTimeout(() => setReports("handover"), 600);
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
  const endDemo = () => { setDemo(null); setFocus(null); setFly(null); setReports(null); };
  const markHandled = async (a: Att) => {
    if (!expert) { setSignFor(a); return; }       // ask for a name first, right on the card
    await handled(a, expert);
  };
  const handled = async (a: Att, who: { author: string; role: string }) => {
    setSignFor(null);
    await annotate(sid, qMin || minute, { key: a.key, kind: "handled", item: a.title, author: who.author, role: who.role });
    setRev((r) => r + 1);
  };
  // Escape closes whatever is on top
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (source) setSource(null); else if (help) setHelp(false); else if (energy) setEnergy(false); else if (reports) setReports(null);
      else if (why || ctxOpen) { setWhy(null); setCtxOpen(false); } else if (answer) setAnswer(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [source, help, energy, reports, why, ctxOpen, answer]);
  const ai = health.data?.ai;
  // "live" only while messages are really coming in now (a simulation keeps its own clock)
  const liveNow = isLive && !!rp.data && Math.abs(Date.now() - rp.data.end_t) < 15 * 60000;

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
        <nav className="sx-scen sx-scen-pills" aria-label="Scenario">
          {list.map((s) => (
            <button key={s.id} className={s.id === sid ? "on" : ""} onClick={() => { endDemo(); setSid(s.id); }}>
              {s.mode === "live" && <span className="livedot" />}{SHORT[s.id] ?? s.id}</button>
          ))}
        </nav>
        <select className="sx-scen-select" value={sid} onChange={(e) => { endDemo(); setSid(e.target.value); }} aria-label="Scenario">
          {list.map((s) => <option key={s.id} value={s.id}>{s.mode === "live" ? `● ${SHORT[s.id] ?? `LIVE · ${s.id}`}` : (SHORT[s.id] ?? s.id)}</option>)}
        </select>
        {ai && <span className={`aichip ${ai.ai ? "on" : ""}`} title={ai.ai ? `${ai.provider} ${ai.model}${ai.cloud ? " (cloud: exercise text is sent to the provider)" : " (on this machine)"}` : "AI off: rules only"}>
          {ai.ai ? "AI on" : "AI off"}</span>}
        <div className="sx-spacer" />
        <span style={{ position: "relative" }}>
          {story && <button className="sx-cta" onClick={startDemo}><span className="lbl">Guided demo</span><span className="ico-only">Tour</span></button>}
          {story && !seen && !demo && <span className="hint">New here? Take the 2-minute tour</span>}
        </span>
        <button className="sx-btn" onClick={() => setReports("report")}><span className="ico-only">≡</span><span className="lbl">Reports</span></button>
        <button className="sx-btn" onClick={() => setEnergy(true)} title="Real weather, the week ahead, and what happens if power runs short"><span className="ico-only">⚡</span><span className="lbl">Energy outlook</span></button>
        <button className="sx-btn hide-s" onClick={() => onDetails(sid, HM.format(new Date(minute)))} title="Every fact, source and team, for specialists">Full analysis</button>
        <button className="sx-btn" onClick={() => setHelp(true)} aria-label="How to read this screen" title="How to read this screen">?</button>
        <div className="sx-clock"><b>{asof ? HM.format(new Date(minute)) : "--:--"}</b>
          <small>{(playing || (isLive && follow)) && <span className="sx-live" />}{isLive && follow ? (liveNow ? "LIVE · " : "LAST MESSAGE · ") : ""}{asof ? DAY.format(new Date(minute)) : ""}</small></div>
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
          <div className="sx-scroll">
          <div>
            {d?.bottom_line && <div className={`bline ${d.bottom_line.level}`} role="status">
              <div className="bl-h">Bottom line<span>{d.clock}</span></div>{d.bottom_line.text}</div>}
            <div className="sx-tiles">
              {(d?.tiles ?? []).map((t) => (
                <button key={t.key} className={`tile${flash.has(t.key) ? " flash" : ""}${fx(t.key)}`} onClick={() => { setWhy(t.key); setAnswer(null); }}>
                  <div className="lab"><Icon name={t.icon} size={16} />{t.label}</div>
                  <div className="val">{t.value}</div>
                  {t.sub && <div className={`tsub${t.sub_ok ? " ok" : ""}`}>{t.sub}</div>}
                  {t.system_value && <div className="sysval">sources say: {t.system_value}</div>}
                  <div className="tile-foot"><span className={`chip ${t.status}`}>{t.status_text}</span>
                    {t.previous && t.previous !== t.value && t.changed && !t.system_value && <span className="was">was {t.previous.replace(" customers", "").replace(/^[A-Z](?=[a-z])/, (c) => c.toLowerCase())}</span>}</div>
                </button>
              ))}
              {d && d.tiles.length === 0 && <div className="allgood" style={{ gridColumn: "1 / 3", background: "rgba(255,255,255,.03)", color: "var(--dim)" }}>Waiting for the first reports…</div>}
            </div>
          </div>
          <ContextCard sid={sid} asof={qMin || minute} onOpen={() => { setWhy(null); setCtxOpen(true); }} />
          <div className="sx-sec" style={{ marginBottom: -4 }}><span>Needs attention</span><span>{d?.n_attention ? (d.n_attention > d.attention.length
            ? <button className="linkbtn" onClick={() => setAllAtt(!allAtt)}>{allAtt ? "Show the top 3" : `Show all ${d.n_attention}`}</button> : `${d.n_attention}`) : ""}{d?.n_handled ? `, ${d.n_handled} handled` : ""}</span></div>
          <div className="sx-att glass">
            {d && d.statements === 0 && <div className="allgood" style={{ background: "rgba(255,255,255,.03)", color: "var(--dim)" }}>Nothing reported yet. Press ▶ to start the clock.</div>}
            {d && d.statements > 0 && d.attention.length === 0 && (
              <div className="allgood calm"><span className="ic"><Icon name="check" size={26} /></span>
                <div><b>No wrong or outdated information found</b><br /><span style={{ fontSize: 13 }}>Crisis Graph keeps checking every new message.</span></div></div>
            )}
            {(allAtt ? d?.attention_all ?? d?.attention : d?.attention)?.map((a, i) => (
              <div key={i} className={`att ${a.kind}${a.urgency === "high" ? " urgentbox" : ""}${fx(a.key)}`} role="button" tabIndex={0}
                   onClick={() => openAtt(a)} onKeyDown={(e) => e.key === "Enter" && openAtt(a)}>
                <span className="ic"><Icon name={a.urgency === "high" || a.kind === "conflict" ? "warn" : a.kind === "review" || a.kind === "untold" ? "people" : "hourglass"} /></span>
                <span className="att-b"><b>{a.title}{a.urgency === "high" && <i className="urgent">Urgent</i>}</b><span>{a.text}</span>
                  {a.meaning && <span className="att-why">{a.meaning}</span>}
                  {a.next && <span className="att-next"><em>Suggested check</em>{a.next}</span>}
                  <small>Since {a.at}. Tap to see the messages.</small>
                  <button className="handled" onClick={(e) => { e.stopPropagation(); markHandled(a); }} title={expert ? `Mark as handled by ${expert.author}` : "Say who you are, then mark it as handled"}>✓ Handled</button>
                  {signFor?.key === a.key && signFor.title === a.title && !expert && (
                    <div className="signbox" ref={(el) => el?.scrollIntoView({ block: "nearest", behavior: "smooth" })} onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
                      <span>Who handled this? Your name is kept with the note.</span>
                      <ExpertLogin expert={null} setExpert={(x) => { if (x) { setExpert(x); handled(a, x); } }} cta="Mark as handled" />
                    </div>)}</span>
              </div>
            ))}
          </div>
          </div>
          <div className="sx-askwrap">
            {askFocus && !question && !answer && !asking && <div className="sx-sugg glass">{(QUICK[sid] ?? QUICK_ANY).map((x) =>
              <button key={x} type="button" onMouseDown={(e) => { e.preventDefault(); ask(x); }}>{x}</button>)}</div>}
            <AnswerCard a={answer} busy={asking} onClose={() => setAnswer(null)} onSource={setSource} />
            <form className="sx-ask glass" onSubmit={(e) => { e.preventDefault(); ask(question); }}>
              <input value={question} onChange={(e) => { setQuestion(e.target.value); setAnswer(null); }} aria-label="Ask a question"
                     onFocus={() => setAskFocus(true)} onBlur={() => setAskFocus(false)}
                     placeholder="Ask a question in English, Dutch or French" maxLength={300} spellCheck={false} autoComplete="off" />
              <button className="sx-cta" type="submit" disabled={!!asking}>Ask</button>
            </form>
          </div>
          {ctxOpen && !why && <ContextPanel sid={sid} asof={qMin || minute} onClose={() => setCtxOpen(false)} onSource={setSource} />}
          {why && <WhyPanel sid={sid} asof={qMin || minute} k={why} rev={rev} onClose={() => setWhy(null)} onSource={setSource} onPick={setWhy} onChanged={() => setRev((r) => r + 1)} />}
        </aside>
      </div>

      {/* ---------------------------------------------------------- timeline */}
      <footer className="sx-foot glass">
        {isLive
          ? <button className={`sx-play ${follow ? "livebtn" : ""}`} onClick={() => setFollow(true)} aria-label="Follow live" title="Follow live">●</button>
          : <button className="sx-play" onClick={() => { endDemo(); setPlaying((p) => !p); }} aria-label={playing ? "Pause" : "Play"} title={playing ? "Pause" : "Replay the crisis"}>{playing ? "❚❚" : "▶"}</button>}
        <div>
          <div className="sx-track">
            <div className="rail" />
            <div className="prog" style={{ width: `${pct}%` }} />
            {r?.marks.filter((m) => m.t <= asof).map((m, i) => <div key={i} className={`mark ${m.type === "CONFLICTS_WITH" ? "c" : "k"}`}
              style={{ left: `${((m.t - r.start_t) / (r.end_t - r.start_t)) * 100}%` }} title={m.type === "CONFLICTS_WITH" ? "conflict" : "correction"} />)}
            <div className="knob" style={{ left: `${pct}%` }} />
            <input type="range" min={r?.start_t ?? 0} max={r?.end_t ?? 1} step={60000} value={asof}
                   onChange={(e) => { endDemo(); setPlaying(false); setFollow(false); setAsof(+e.target.value); }} aria-label="Time" />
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
      {reports && <ReportsModal sid={sid} asof={qMin || minute} initial={reports} onClose={() => setReports(null)} onSource={setSource} />}
      {energy && <EnergyModal onClose={() => setEnergy(false)} />}
      {help && <HelpModal onClose={() => setHelp(false)} />}
      {source && <SourceModal sid={sid} asof={minute} cite={source} onClose={() => setSource(null)} />}
      <style>{"@keyframes grow { to { width: 100% } }"}</style>
    </div>
  );
}
