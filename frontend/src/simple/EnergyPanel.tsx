import { useMemo, useState } from "react";
import { useApi } from "../api";
import borders from "./borders.json";

type P = { t: string; need: number; wind: number; sun: number };
type Risk = { kind: string; level: string; text: string };
type Day = { day: string; min: number; max: number; gust: number; wind_sun: number | null; risks: Risk[] };
type Neigh = { code: string; name: string; best: number; now: number | null; risk: string; why: string };
type Preset = { key: string; label: string; off: string[]; without: string[]; note: string };
type Energy = {
  live: boolean; clock: string; bottom_line: { level: string; text: string }; series: P[]; days: Day[];
  tight: (P & { local: string; rest: number; needs_import: number }) | null; neighbours: Neigh[];
  outages: { name: string; mw: number; until: string }[]; presets: Preset[];
  reference: {
    peak_demand: { mw: number; at: string }; imports: { record: number; usual: number }; nuclear_zero_hours: number;
    calmest: { at: string; wind_sun: number }; longest_calm: { hours: number; ended: string };
  };
  updated: Record<string, string>; licence_url: string;
};
type Stress = {
  need: number; own: number; imported: number; missing: number; level: string; headline: string;
  sources: { key: string; label: string; mw: number; on: boolean }[];
  neighbours: { code: string; name: string; on: boolean; best: number; share: number }[];
  steps: { title: string; text: string }[];
};

const gw = (mw: number) => `${(mw / 1000).toFixed(1)} GW`;
const day = (iso: string, o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Brussels", ...o }).format(new Date(iso));
const RISK: Record<string, string> = { ok: "Can probably help", watch: "May be tight", high: "May need its own power", unknown: "Not known" };
const COLOR = { own: "#3987e5", imported: "#c98500", missing: "#d03b3b" };
const DH = "https://www.dhnet.be/actu/belgique/2022/12/09/voici-les-communes-ou-lelectricite-serait-coupee-en-cas-de-penurie-carte-interactive-GKKZYICBKNAKVL5PP3ESWBNNNE/";

export function EnergyModal({ onClose }: { onClose: () => void }) {
  const { data, error } = useApi<Energy>("/api/energy");
  const [tab, setTab] = useState<"week" | "stress">("week");
  return (
    <div className="sx-modal-bg" onClick={onClose}>
      <div className="sx-modal energy glass" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Energy outlook">
        <button className="xclose" onClick={onClose} aria-label="Close">✕</button>
        <div className="en-head">
          <h1>Energy outlook</h1>
          <span className="en-real">Real data for Belgium today. Not part of the exercise.</span>
        </div>
        {error && <p>The energy outlook is not available right now. The exercise is not affected.</p>}
        {!data && !error && <div className="rep-spin"><span className="spinner" aria-hidden="true" />Loading…</div>}
        {data && (<>
          <div className={`bline ${data.bottom_line.level}`}><div className="bl-h">Bottom line<span>{data.clock.slice(11, 16)}</span></div>{data.bottom_line.text}</div>
          <div className="seg" role="tablist">
            <button role="tab" aria-selected={tab === "week"} className={tab === "week" ? "on" : ""} onClick={() => setTab("week")}>The next 7 days</button>
            <button role="tab" aria-selected={tab === "stress"} className={tab === "stress" ? "on" : ""} onClick={() => setTab("stress")}>What if sources run out?</button>
          </div>
          {tab === "week" ? <Week d={data} /> : <StressView d={data} />}
          <p className="en-src">Sources: <a href="https://opendata.elia.be" target="_blank" rel="noreferrer">Elia Open Data</a> (<a href={data.licence_url} target="_blank" rel="noreferrer">licence</a>),{" "}
            <a href="https://open-meteo.com" target="_blank" rel="noreferrer">weather data by Open-Meteo.com</a> (CC BY 4.0), power-cut blocks: <a href={DH} target="_blank" rel="noreferrer">La DH, 2022</a>.
            {data.updated.demand && ` Updated ${data.updated.demand}.`} A simple estimate for awareness, not an operational forecast.</p>
        </>)}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ the week ahead */
function Week({ d }: { d: Energy }) {
  return (<>
    {d.series.length > 8 ? <NeedChart d={d} /> : <p className="dim">No live forecast right now. “What if sources run out?” still works.</p>}
    {d.days.length > 0 && (<>
      <h2>Weather, and what it means for the grid</h2>
      <div className="en-days">{d.days.map((x) => (
        <div key={x.day} className={`en-day${x.risks.some((r) => r.level === "high") ? " high" : x.risks.length ? " watch" : ""}`}>
          <b>{day(x.day + "T12:00:00Z", { weekday: "short", day: "numeric" })}</b>
          <span>{x.min} to {x.max} °C</span><span>gusts {x.gust} km/h</span>
          {x.wind_sun !== null && <span>wind + sun {gw(x.wind_sun)}</span>}
          {x.risks.length ? x.risks.map((r) => <em key={r.kind}>⚠ {r.text}</em>) : <em className="calm">✓ No weather risk</em>}
        </div>))}
      </div></>)}
    <h2>Can the neighbours help{d.tight ? ` on ${day(d.tight.t, { weekday: "long" })}` : ""}?</h2>
    <p className="en-p">If Belgium runs short, the power has to come across the border. The risk: cold, still weather often hits every country at once.</p>
    <div className="en-neigh">{d.neighbours.map((n) => (
      <div key={n.code} className="en-n">
        <b>{n.name}</b>
        <span className={`en-chip ${n.risk}`}>{n.risk === "ok" ? "✓" : n.risk === "unknown" ? "?" : "⚠"} {RISK[n.risk]}</span>
        <span className="why">{n.why}</span>
        <span className="num">{n.now === null ? "" : n.now >= 0 ? `sends us ${gw(n.now)} now` : `takes ${gw(-n.now)} from us now`}<small>at most {gw(n.best)} in a year</small></span>
      </div>))}
    </div>
    {d.outages.length > 0 && <p className="en-p">Large plants out unexpectedly: {d.outages.map((o) => `${o.name} (${gw(o.mw)}, until ${day(o.until, { day: "numeric", month: "short" })})`).join(", ")}.</p>}
  </>);
}

function NeedChart({ d }: { d: Energy }) {
  const W = 1000, H = 250, L = 46, R = 12, T = 26, B = 28;
  const s = d.series;
  const [hi, setHi] = useState<number | null>(null);
  const t0 = +new Date(s[0].t), t1 = +new Date(s[s.length - 1].t);
  const top = Math.ceil(Math.max(...s.map((p) => p.need)) / 5000) * 5000;
  const x = (t: string) => L + ((+new Date(t) - t0) / (t1 - t0)) * (W - L - R);
  const y = (mw: number) => T + (1 - mw / top) * (H - T - B);
  const path = (f: (p: P) => number) => s.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${y(f(p)).toFixed(1)}`).join("");
  const ws = (p: P) => p.wind + p.sun;
  const days = s.filter((p, i) => i > 0 && day(p.t, { weekday: "short" }) !== day(s[i - 1].t, { weekday: "short" }));
  const p = hi === null ? null : s[hi];
  const tx = d.tight ? x(d.tight.t) : 0;
  const right = tx > W - 280;
  return (
    <div className="en-chart">
      <div className="en-legend"><span><i style={{ background: "#eaf2ff" }} />What Belgium needs</span><span><i style={{ background: COLOR.own }} />What wind and sun give</span></div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Electricity Belgium needs, and what wind and sun are expected to give, for the next seven days"
           onMouseLeave={() => setHi(null)}
           onMouseMove={(e) => { const r = e.currentTarget.getBoundingClientRect(); const px = ((e.clientX - r.left) / r.width) * W; setHi(Math.max(0, Math.min(s.length - 1, Math.round(((px - L) / (W - L - R)) * (s.length - 1))))); }}>
        {[0, 5000, 10000, 15000].filter((v) => v <= top).map((v) => (
          <g key={v}><line x1={L} x2={W - R} y1={y(v)} y2={y(v)} stroke="rgba(160,190,235,.16)" /><text x={L - 8} y={y(v) + 4} textAnchor="end">{v / 1000}</text></g>))}
        <text x={L - 8} y={T - 12} textAnchor="end">GW</text>
        {days.map((q) => (
          <g key={q.t}><line x1={x(q.t)} x2={x(q.t)} y1={T} y2={H - B} stroke="rgba(160,190,235,.10)" /><text x={x(q.t) + 6} y={H - 8}>{day(q.t, { weekday: "short", day: "numeric" })}</text></g>))}
        <path d={`${path(ws)}L${x(s[s.length - 1].t)},${y(0)}L${x(s[0].t)},${y(0)}Z`} fill={COLOR.own} opacity={0.16} />
        <path d={path(ws)} fill="none" stroke={COLOR.own} strokeWidth={2} strokeLinejoin="round" />
        <path d={path((q) => q.need)} fill="none" stroke="#eaf2ff" strokeWidth={2} strokeLinejoin="round" />
        {d.tight && (
          <g><line x1={tx} x2={tx} y1={y(d.tight.need)} y2={y(ws(d.tight))} stroke="#ffb547" strokeWidth={2} />
            <text x={tx + (right ? -10 : 10)} y={(y(d.tight.need) + y(ws(d.tight))) / 2} textAnchor={right ? "end" : "start"} className="call">{gw(d.tight.rest)} must come from elsewhere</text></g>)}
        {p && (
          <g><line x1={x(p.t)} x2={x(p.t)} y1={T} y2={H - B} stroke="rgba(234,242,255,.4)" />
            <circle cx={x(p.t)} cy={y(p.need)} r={4.5} fill="#eaf2ff" stroke="#0b1526" strokeWidth={2} />
            <circle cx={x(p.t)} cy={y(ws(p))} r={4.5} fill={COLOR.own} stroke="#0b1526" strokeWidth={2} /></g>)}
      </svg>
      <div className="en-tip">{p ? <>{day(p.t, { weekday: "long", hour: "2-digit", minute: "2-digit" })}: needs <b>{gw(p.need)}</b>, wind <b>{gw(p.wind)}</b>, sun <b>{gw(p.sun)}</b></>
        : <>The gap between the two lines must come from Belgian power plants, or from other countries.</>}</div>
    </div>
  );
}

/* ------------------------------------------------------------------ what if */
function StressView({ d }: { d: Energy }) {
  const start = d.presets.find((p) => p.key === "all") ?? d.presets[0];
  const [off, setOff] = useState<string[]>(start.off);
  const [without, setWithout] = useState<string[]>(start.without);
  const { data: s } = useApi<Stress>(`/api/energy/stress?off=${off.join(",")}&without=${without.join(",")}`);
  const same = (a: string[], b: string[]) => a.length === b.length && a.every((x) => b.includes(x));
  const preset = d.presets.find((p) => same(p.off, off) && same(p.without, without));
  const flip = (xs: string[], set: (v: string[]) => void, k: string) => set(xs.includes(k) ? xs.filter((x) => x !== k) : [...xs, k]);
  const scale = s ? Math.max(s.need, Math.min(s.own, s.need)) : 1;
  const r = d.reference;
  const own = s ? Math.min(s.own, s.need) : 0;
  return (
    <div className="en-stress">
      <p className="en-p">Pick a case, or switch things off yourself. Each case uses the most electricity Belgium needed at one moment in the past year: <b>{gw(r.peak_demand.mw)}</b>, on {day(r.peak_demand.at, { day: "numeric", month: "long", year: "numeric" })}.</p>
      <div className="en-presets">{d.presets.map((p) => (
        <button key={p.key} title={p.note} className={preset?.key === p.key ? "on" : ""} onClick={() => { setOff(p.off); setWithout(p.without); }}>{p.label}</button>))}</div>
      {s && (<>
        <div className={`en-verdict ${s.level}`} role="status">{s.headline}</div>
        <div className="en-bar" role="img" aria-label={`Made in Belgium ${gw(own)}, from neighbours ${gw(s.imported)}, missing ${gw(s.missing)}`}>
          {own > 0 && <i style={{ width: `${(own / scale) * 100}%`, background: COLOR.own }} />}
          {s.imported > 0 && <i style={{ width: `${(s.imported / scale) * 100}%`, background: COLOR.imported }} />}
          {s.missing > 0 && <i className="miss" style={{ width: `${(s.missing / scale) * 100}%` }} />}
        </div>
        <div className="en-legend">
          <span><i style={{ background: COLOR.own }} />Made in Belgium <b>{gw(own)}</b></span>
          <span><i style={{ background: COLOR.imported }} />From neighbours <b>{gw(s.imported)}</b></span>
          <span><i style={{ background: COLOR.missing }} />Missing <b>{gw(s.missing)}</b></span>
        </div>
        <div className="en-cols">
          <div>
            <h2>Belgium's own sources</h2>
            <div className="en-switches">{s.sources.map((x) => (
              <button key={x.key} role="switch" aria-checked={!off.includes(x.key)} className={off.includes(x.key) ? "off" : ""} onClick={() => flip(off, setOff, x.key)}>
                <span className="sw" /><span className="nm">{x.label}</span><span className="mw">{off.includes(x.key) ? "gone" : gw(x.mw)}</span></button>))}</div>
            <h2>Neighbours who can help</h2>
            <div className="en-switches">{s.neighbours.map((x) => (
              <button key={x.code} role="switch" aria-checked={!without.includes(x.code)} className={without.includes(x.code) ? "off" : ""} onClick={() => flip(without, setWithout, x.code)}>
                <span className="sw" /><span className="nm">{x.name}</span><span className="mw">{without.includes(x.code) ? "cannot help" : `up to ${gw(x.best)}`}</span></button>))}</div>
          </div>
          <div>
            <BorderMap s={s} without={without} />
            {s.steps.length > 0 && (<ol className="en-steps">{s.steps.map((x) => <li key={x.title}><b>{x.title}.</b> {x.text}</li>)}</ol>)}
          </div>
        </div>
      </>)}
      <div className="en-case"><b>Is this realistic?</b> Each part has really happened in the past year. At {day(r.calmest.at, { hour: "2-digit", minute: "2-digit" })} on {day(r.calmest.at, { day: "numeric", month: "long" })}, wind and sun together gave {r.calmest.wind_sun} MW, almost nothing.
        Nuclear stood at zero for {Math.round(r.nuclear_zero_hours / 24)} days. In {day(r.longest_calm.ended, { month: "long" })}, wind and sun stayed very low for {Math.floor(r.longest_calm.hours)} hours in a row.
        The neighbours never sent more than {gw(r.imports.record)} at once. All of it together has not happened.</div>
      <p className="en-src">How it adds up: power plants count at the most they reached in a year, wind and sun at their average, and the borders at the most they carried together ({gw(r.imports.record)}). Batteries and pumped storage last only hours.</p>
    </div>
  );
}

/** Where each neighbour's power enters (a: from, b: to, l: label), in longitude and latitude. */
const ARROWS: Record<string, { a: [number, number]; b: [number, number]; l: [number, number] }> = {
  FR: { a: [3.6, 49.45], b: [4.05, 50.18], l: [3.5, 49.25] },
  NL: { a: [5.15, 51.95], b: [4.8, 51.3], l: [5.35, 52.15] },
  DE: { a: [7.1, 50.85], b: [6.1, 50.6], l: [7.35, 51.1] },
  LU: { a: [6.45, 49.6], b: [5.75, 49.95], l: [6.95, 49.5] },
  GB: { a: [1.75, 51.75], b: [2.9, 51.25], l: [1.75, 52.02] },
};

function BorderMap({ s, without }: { s: Stress; without: string[] }) {
  const W = 520, H = 400, lon0 = 0.9, lon1 = 8.3;
  const k = Math.cos((50.6 * Math.PI) / 180);
  const px = W / ((lon1 - lon0) * k);
  const X = (lon: number) => (lon - lon0) * k * px;
  const Y = (lat: number) => H - 14 - (lat - 48.95) * px;
  const lines = useMemo(() => (borders as any).features.map((f: any) => {
    const be = f.geometry.type === "Polygon";
    const ring: [number, number][] = be ? f.geometry.coordinates[0] : f.geometry.coordinates;
    return { be, d: ring.map(([a, b], i) => `${i ? "L" : "M"}${X(a).toFixed(1)},${Y(b).toFixed(1)}`).join("") + (be ? "Z" : "") };
  }).sort((a: any, b: any) => Number(a.be) - Number(b.be)), []);
  return (
    <svg className="en-map" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Power coming into Belgium from each neighbour">
      <defs>{[["on", COLOR.imported], ["idle", "#56698c"]].map(([id, c]) => (
        <marker key={id} id={`ah-${id}`} viewBox="0 0 10 10" refX="5" refY="5" markerWidth="20" markerHeight="20" markerUnits="userSpaceOnUse" orient="auto"><path d="M0,0L10,5L0,10Z" fill={c} /></marker>))}</defs>
      {lines.map((l: any, i: number) => <path key={i} d={l.d} fill={l.be ? "#16294a" : "none"} stroke={l.be ? "#9db4d6" : "rgba(110,135,175,.45)"} strokeWidth={l.be ? 1.4 : 1} />)}
      <text x={X(4.75)} y={Y(50.62)} textAnchor="middle" className="be">{s.missing > 0 ? `${gw(s.missing)} missing` : "covered"}</text>
      {s.neighbours.map((n) => {
        const a = ARROWS[n.code], gone = without.includes(n.code), on = n.share > 0;
        return (
          <g key={n.code}>
            <line x1={X(a.a[0])} y1={Y(a.a[1])} x2={X(a.b[0])} y2={Y(a.b[1])} stroke={gone ? COLOR.missing : on ? COLOR.imported : "#56698c"}
                  strokeWidth={on ? 3 + (n.share / 7000) * 14 : 2} strokeDasharray={gone ? "3 6" : undefined} markerEnd={gone ? undefined : `url(#ah-${on ? "on" : "idle"})`} />
            <text x={X(a.l[0])} y={Y(a.l[1])} textAnchor="middle"><tspan className="nm">{n.name}</tspan><tspan x={X(a.l[0])} dy="15">{gone ? "✕ cannot help" : on ? gw(n.share) : "not needed"}</tspan></text>
          </g>);
      })}
    </svg>
  );
}
