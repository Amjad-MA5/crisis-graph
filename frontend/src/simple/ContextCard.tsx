import { useEffect, useState } from "react";
import { getJSON, q, useApi, type Cite } from "../api";

type ExItem = { kind: string; label: string; value: string; previous?: string | null; at: string; party?: string; cite: Cite; note?: string; status?: string };
type Ex = { weather?: { value: string; at: string } | null; clock: string; summary: { text: string; at: string; freshness_min: number } | null; items: ExItem[];
  partners: { party: string; at: string; direction: string; text: string; cite: Cite }[]; note: string };
type Src = { id: string; title: string; state: string; retrieved?: string; retrieved_age?: string; detail?: string | null; page_url: string; licence_url: string; credit: string; source_url?: string | null };
type Flow = { code: string; country: string; publisher_label?: string; value_mw: number | null; direction: string; mw_abs: number | null; change_mw: number | null; status: string; reversed: boolean; last_known?: { value: number; interval_start: string } | null };
type Pub = {
  mode: string; synthetic: boolean; label: string | null; clock: string; sources: Record<string, Src>;
  explain: { term: string; text: string }[]; neighbour_prices: Record<string, string>;
  bids?: { label: string; coverage: string; complete?: boolean; groups: { product: string; availability: string; bids: number; offered_mw: number | null; price_min: number | null; price_max: number | null; change_mw?: number | null }[]; retrieved?: string };
  flows?: { label?: string; data_age?: string; rows: Flow[]; complete: boolean; net_export_mw: number | null; sign_convention?: string };
  imbalance_price?: { value: number; minute: string; quality: string; age: string; note: string } | null;
  system?: { system_imbalance_mw: number; ace_mw: number | null; time: string; quality: string; age: string } | null;
  frequency?: { value_hz: number; measured: string; age: string; note: string } | null;
  watch: { title: string; text: string; uncertainty: string }[];
  news: { state: string; items: { title: string; publisher: string; published: string; status: string; why: string; sources: number; link: string; synthetic?: boolean }[] };
};

const STATE_CLASS: Record<string, string> = { Fresh: "ok", Cached: "warn", Stale: "warn", Unavailable: "bad", "Not configured": "off" };
const nf = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });
const pf = new Intl.NumberFormat("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const DIR: Record<string, string> = { export: "Belgium exports", import: "Belgium imports", zero: "Reported zero", unknown: "Unknown" };

function usePublic(enabled: boolean) {
  const [data, setData] = useState<Pub | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!enabled) return;
    let stop = false;
    const load = () => getJSON<Pub>("/api/public/context").then((d) => !stop && setData(d)).catch((e) => !stop && setErr(String(e.message || e)));
    load();
    const id = setInterval(load, 60000);
    return () => { stop = true; clearInterval(id); };
  }, [enabled]);
  return { data, err };
}

/** Collapsed: one line for the exercise, one for public context (when opted in). */
export function ContextCard({ sid, asof, onOpen }: { sid: string; asof: number; onOpen: () => void }) {
  const ex = useApi<Ex>(q(sid, "context", asof));
  const [pubOn] = usePublicPref();
  const pub = usePublic(pubOn);
  const s = ex.data?.summary;
  const f = pub.data?.flows;
  const fr = f?.rows.find((r) => r.code === "FR");
  return (
    <button className="ctx-card" onClick={onOpen} aria-label="Open grid and market context">
      {ex.data?.weather && <div className="ctx-line"><span className="mode pub">Weather</span><span className="txt">{ex.data.weather.value} <span className="dim">· {ex.data.weather.at}</span></span></div>}
      <div className="ctx-line">
        <span className="mode">Grid &amp; market</span>
        {s ? <span className="txt">{s.text.replace(" (stated in exercise messages)", "")} <span className="dim">· {s.at} · {s.freshness_min} min ago</span></span>
           : <span className="txt dim">Nothing reported yet.</span>}
      </div>
      {pubOn && (
        <div className="ctx-line">
          <span className={`mode pub${pub.data?.synthetic ? " synth" : ""}`}>{pub.data?.synthetic ? "Synthetic example" : "Public"}</span>
          {pub.data?.mode === "off" ? <span className="txt dim">Not configured</span>
            : fr && fr.value_mw !== null ? <span className="txt">France: {DIR[fr.direction].toLowerCase()} {nf.format(fr.mw_abs!)} MW <span className="dim">· {f?.label?.split(" · ")[0]} · {pub.data?.sources.ods160.state}</span></span>
            : <span className="txt dim">{pub.err ? "Unavailable" : "Loading…"}</span>}
        </div>
      )}
    </button>
  );
}

export function usePublicPref(): [boolean, (v: boolean) => void] {
  const [v, setV] = useState(() => localStorage.getItem("cg-public") === "1");
  useEffect(() => {
    const on = () => setV(localStorage.getItem("cg-public") === "1");
    window.addEventListener("cg-public", on);
    return () => window.removeEventListener("cg-public", on);
  }, []);
  return [v, (x) => { localStorage.setItem("cg-public", x ? "1" : "0"); setV(x); window.dispatchEvent(new Event("cg-public")); }];
}

function SourceLine({ s }: { s?: Src }) {
  if (!s) return null;
  return (
    <details className="ctx-src">
      <summary><span className={`st ${STATE_CLASS[s.state] ?? "off"}`}>{s.state}</span> {s.id.toUpperCase()}{s.retrieved_age && ` · retrieved ${s.retrieved_age} ago`}</summary>
      <div>{s.title}</div>
      {s.detail && <div className="dim">{s.detail}</div>}
      {s.retrieved && <div className="dim">Retrieved {s.retrieved}</div>}
      <div><a href={s.page_url} target="_blank" rel="noreferrer">Dataset page</a> · <a href={s.licence_url} target="_blank" rel="noreferrer">Elia Open Data Licence</a> · {s.credit}</div>
      {s.source_url && <div className="dim mono">{decodeURIComponent(s.source_url)}</div>}
    </details>
  );
}

export function ContextPanel({ sid, asof, onClose, onSource }: { sid: string; asof: number; onClose: () => void; onSource: (c: Cite) => void }) {
  const ex = useApi<Ex>(q(sid, "context", asof));
  const [pubOn, setPubOn] = usePublicPref();
  const [tab, setTab] = useState<"ex" | "pub">("ex");
  const pub = usePublic(pubOn && tab === "pub");
  const p = pub.data;
  return (
    <div className="sx-panel glass ctx-panel" role="dialog" aria-label="Grid and market context">
      <button className="xclose" onClick={onClose} aria-label="Close">✕</button>
      <h2>Grid &amp; market context</h2>
      <div className="seg" role="tablist">
        <button role="tab" aria-selected={tab === "ex"} className={tab === "ex" ? "on" : ""} onClick={() => setTab("ex")}>Exercise replay</button>
        <button role="tab" aria-selected={tab === "pub"} className={tab === "pub" ? "on" : ""} onClick={() => setTab("pub")}>Public market context</button>
      </div>
      <div className="clocks">
        <div><span className="dim">Exercise clock</span> {ex.data?.clock ?? "…"}</div>
        {pubOn && p && <div><span className="dim">Public clock</span> {p.clock}</div>}
      </div>

      {tab === "ex" && ex.data && (<>
        <p className="dim small">{ex.data.note}</p>
        {ex.data.items.length === 0 && <p className="dim">No grid or market statements in the exercise sources up to this time.</p>}
        <div className="rows">
          {ex.data.items.map((i, k) => (
            <button key={k} className="row" onClick={() => onSource(i.cite)}>
              <span className="lab">{i.label}</span>
              <span className="val">{i.value}{i.previous && <span className="dim"> · was {i.previous}</span>}</span>
              <span className="meta">{i.at}{i.party && ` · ${i.party}`}</span>
            </button>
          ))}
        </div>
        {ex.data.partners.length > 0 && (<>
          <h3>Neighbouring operators on record</h3>
          <p className="dim small">Shown only because a message in the exercise names them. Being a neighbour is not proof anyone was informed.</p>
          <div className="rows">{ex.data.partners.map((x) => (
            <button key={x.party} className="row" onClick={() => onSource(x.cite)}>
              <span className="lab">{x.party}</span><span className="val small">{x.text}</span><span className="meta">{x.at} · {x.direction}</span>
            </button>))}</div>
        </>)}
      </>)}

      {tab === "pub" && !pubOn && (
        <div className="optin">
          <p>Public market context shows Elia's published data for <b>now</b> (the real wall clock), next to the exercise but never mixed into it.
            It cannot change an exercise fact, status, priority, conflict or team record.</p>
          <button className="sx-cta" onClick={() => setPubOn(true)}>Show public market context</button>
        </div>
      )}
      {tab === "pub" && pubOn && (<>
        {pub.err && !p && <p className="bad">Unavailable: {pub.err}. The exercise view is unaffected.</p>}
        {!p && !pub.err && <p className="dim">Loading…</p>}
        {p && (<>
          {p.synthetic && <div className="synth-banner">Synthetic example — offline fixture, not real market data</div>}
          {p.mode === "off" && <p className="dim">Not configured (CRISISGRAPH_PUBLIC=off).</p>}

          {p.bids && (<section>
            <h3>Belgian downward balancing bids <span className="dim">· {p.bids.label}</span></h3>
            <div className="dim small">{p.bids.coverage}{p.bids.retrieved && ` · retrieved ${p.bids.retrieved}`}</div>
            <table className="ctx-t"><thead><tr><th>Product</th><th>Bids</th><th>Offered</th><th>Bid price range</th><th>vs previous ¼h</th></tr></thead>
              <tbody>{p.bids.groups.map((g) => (
                <tr key={g.product + g.availability}>
                  <td>{g.product}{g.availability !== "Available" && <span className="dim"> · {g.availability}</span>}</td>
                  <td>{g.bids}</td>
                  <td>{g.offered_mw === null ? <span className="dim">withheld (partial)</span> : `${nf.format(g.offered_mw)} MW`}</td>
                  <td>{g.price_min === null ? "–" : `${pf.format(g.price_min)} to ${pf.format(g.price_max!)} €/MWh`}</td>
                  <td>{g.change_mw === null || g.change_mw === undefined ? <span className="dim">–</span> : `${g.change_mw > 0 ? "+" : ""}${nf.format(g.change_mw)} MW`}</td>
                </tr>))}</tbody></table>
            <div className="dim small">Offered volume is not proof of activation. A bid price is not the imbalance settlement price. Providers are anonymous.</div>
            <SourceLine s={p.sources.ods164} />
          </section>)}

          {p.flows && (<section>
            <h3>Physical flows at Belgium's borders <span className="dim">· {p.flows.label}</span></h3>
            <div className="dim small">{p.flows.data_age && `Interval ${p.flows.data_age} old · `}{p.flows.sign_convention}</div>
            <table className="ctx-t"><thead><tr><th>Neighbour</th><th>Direction</th><th>MW</th><th>vs previous ¼h</th></tr></thead>
              <tbody>{p.flows.rows.map((r) => (
                <tr key={r.code} title={r.publisher_label ? `Publisher label: ${r.publisher_label}` : undefined}>
                  <td>{r.country} <span className="dim">({r.code})</span></td>
                  <td>{r.value_mw === null ? <span className="dim">{r.status}</span>
                    : <span className={`dir ${r.direction}`}>{r.direction === "export" ? "→ " : r.direction === "import" ? "← " : ""}{DIR[r.direction]}</span>}
                    {r.reversed && <span className="tag">reversed</span>}
                    {r.value_mw === null && r.last_known && <div className="dim small">last known {nf.format(r.last_known.value)} MW at {r.last_known.interval_start.slice(11, 16)} UTC</div>}</td>
                  <td>{r.mw_abs === null ? "–" : nf.format(r.mw_abs)}</td>
                  <td>{r.change_mw === null ? <span className="dim">–</span> : `${r.change_mw > 0 ? "+" : ""}${nf.format(r.change_mw)}`}</td>
                </tr>))}</tbody></table>
            <div className="dim small">{p.flows.complete ? `Net: Belgium ${p.flows.net_export_mw! >= 0 ? "exports" : "imports"} ${nf.format(Math.abs(p.flows.net_export_mw!))} MW in total.` : "No regional total: not every border has an observation for this interval."} Physical flow alone does not show congestion, schedules, outages or whether an interconnector is in service.</div>
            <SourceLine s={p.sources.ods160} />
          </section>)}

          <section className="trio">
            <div><div className="dim small">Indicative imbalance price</div>
              {p.imbalance_price ? <><b>{pf.format(p.imbalance_price.value)} €/MWh</b><div className="dim small">{p.imbalance_price.minute} · {p.imbalance_price.quality} · {p.imbalance_price.age} old</div></> : <span className="dim">No value</span>}
              <SourceLine s={p.sources.ods161} /></div>
            <div><div className="dim small">System imbalance / ACE</div>
              {p.system ? <><b>{nf.format(p.system.system_imbalance_mw)} MW / {p.system.ace_mw === null ? "–" : nf.format(p.system.ace_mw)} MW</b><div className="dim small">{p.system.time} · {p.system.quality} · {p.system.age} old</div></> : <span className="dim">No value</span>}
              <SourceLine s={p.sources.ods169} /></div>
            <div><div className="dim small">Frequency (measured)</div>
              {p.frequency ? <><b>{p.frequency.value_hz.toFixed(3)} Hz</b><div className="dim small">measured {p.frequency.measured} · {p.frequency.age} old · 50 Hz nominal</div></> : <span className="dim">No value</span>}
              <SourceLine s={p.sources.ods057} /></div>
          </section>

          {p.watch.length > 0 && (<section><h3>Watch (informational)</h3>{p.watch.map((w, i) => (
            <div key={i} className="watch"><b>{w.title}</b><div>{w.text}</div><div className="dim small">{w.uncertainty}</div></div>))}</section>)}

          <section><h3>News check</h3>
            {p.news.state === "Not configured" ? <p className="dim small">Not configured — add feeds with CRISISGRAPH_NEWS_FEEDS.</p> :
              p.news.items.map((n, i) => (
                <div key={i} className="news"><span className={`verdict ${n.status.split(" ")[0].toLowerCase()}`}>{n.status}</span>
                  <div><b>{n.title}</b>{n.synthetic && <span className="tag">Synthetic example</span>}
                    <div className="dim small">{n.publisher} · {n.published?.slice(11, 16)} UTC · {n.sources} source{n.sources > 1 ? "s (copies counted once)" : ""} · {n.why}</div></div></div>))}
          </section>

          <section><h3>Not covered</h3><p className="dim small">Neighbouring-country prices, congestion, outages and asset states need their own sources: {Object.keys(p.neighbour_prices).join(", ")} prices are unknown here.</p></section>
          <details className="about"><summary>What these terms mean</summary>{p.explain.map((e) => <p key={e.term}><b>{e.term}</b> — {e.text}</p>)}</details>
          <button className="linkbtn" onClick={() => setPubOn(false)}>Hide public market context</button>
        </>)}
      </>)}
    </div>
  );
}
