import { useEffect, useState } from "react";

export type Cite = {
  event: string; source?: string; channel?: string; file?: string; locator?: unknown; at?: string;
  author?: string; party?: string; span?: string; span_start?: number; span_end?: number;
};
export type Confidence = {
  score: number; independent_sources: number; age_min: number; missing: string[]; note: string;
  components: Record<string, { value: number; weight: number; points: number }>;
};
export type Scenario = { id: string; name: string; folder: string; date: string; start: string; end: string; start_t: number; end_t: number; counts: Record<string, number> };

export async function getJSON<T>(path: string, signal?: AbortSignal): Promise<T> {
  const r = await fetch(path, { signal });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

export async function postJSON<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

/** Fetch a JSON resource; re-fetches when the path changes. */
export function useApi<T>(path: string | null): { data: T | null; error: string | null; loading: boolean } {
  const [state, setState] = useState<{ data: T | null; error: string | null; loading: boolean }>({ data: null, error: null, loading: !!path });
  useEffect(() => {
    if (!path) return;
    const ctl = new AbortController();
    setState((s) => ({ ...s, loading: true, error: null }));
    getJSON<T>(path, ctl.signal)
      .then((data) => setState({ data, error: null, loading: false }))
      .catch((e) => { if (e.name !== "AbortError") setState((s) => ({ ...s, error: String(e.message || e), loading: false })); });
    return () => ctl.abort();
  }, [path]);
  return state;
}

export const q = (sid: string, page: string, asof: number, extra = "") =>
  `/api/scenarios/${encodeURIComponent(sid)}/${page}?as_of=${asof}${extra}`;

/** Saves a report that is on screen as a PDF. */
export async function downloadPdf(id: string, filename: string) {
  const r = await fetch(`/api/reports/${id}/pdf`);
  if (!r.ok) throw new Error(r.status === 404 ? "Close this window, open the report again and retry." : "The PDF could not be made. Please try again.");
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

export const hhmm = (iso?: string | null) => (iso ? iso.slice(11, 16) : "--:--");

export function fmtClock(ms: number) {
  return new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Brussels", hour: "2-digit", minute: "2-digit", weekday: "short", day: "2-digit", month: "short" }).format(new Date(ms));
}
