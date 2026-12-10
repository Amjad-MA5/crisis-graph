import { useEffect, useRef, useState } from "react";
import maplibregl, { type GeoJSONSource, type Map as MLMap, type Marker } from "maplibre-gl";
import { getJSON, q, useApi } from "../api";
import borders from "./borders.json";
import { CITIES, COUNTRIES } from "./places";

const STYLE: maplibregl.StyleSpecification = {
  version: 8, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": "#050b17" } }],
};
const LINE = { out: "#ff5470", in_service: "#3ddc97", fire: "#ffb547", security: "#8b7bff", mentioned: "#5c7aa8" };

type Props = { sid: string; asof: number; endT?: number; focusSubject?: string | null; fly?: string | null; onPick: (key: string) => void };

/** Offline map of the synthetic grid with glowing, pulsing markers for what sources report. */
export default function HeroMap({ sid, asof, endT, focusSubject, fly, onPick }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<MLMap | null>(null);
  const markers = useRef<Map<string, { m: Marker; el: HTMLDivElement }>>(new Map());
  const [ready, setReady] = useState(false);
  const overlay = useApi<GeoJSON.FeatureCollection>(q(sid, "map", asof));
  const full = useApi<GeoJSON.FeatureCollection>(endT ? q(sid, "map", endT) : null);
  const pickRef = useRef(onPick);
  pickRef.current = onPick;

  useEffect(() => {
    if (!box.current) return;
    const m = new maplibregl.Map({ container: box.current, style: STYLE, center: [4.45, 50.62], zoom: 7.2,
      attributionControl: false, canvasContextAttributes: { preserveDrawingBuffer: true } });
    map.current = m;
    m.on("load", async () => {
      // countries first, so the grid is drawn on top of a map people recognise
      m.addSource("geo", { type: "geojson", data: borders as unknown as GeoJSON.FeatureCollection });
      m.addLayer({ id: "geo-be", type: "fill", source: "geo", filter: ["==", ["geometry-type"], "Polygon"], paint: { "fill-color": "#16294a", "fill-opacity": 0.55 } });
      m.addLayer({ id: "geo-lines", type: "line", source: "geo", filter: ["!=", ["geometry-type"], "Polygon"],
        paint: { "line-color": "#5a7397", "line-width": 1, "line-opacity": 0.45 } });
      m.addLayer({ id: "geo-be-line", type: "line", source: "geo", filter: ["==", ["geometry-type"], "Polygon"],
        paint: { "line-color": "#9db4d6", "line-width": 1.6, "line-opacity": 0.75 } });
      const name = (text: string, lng: number, lat: number, cls: string) => {
        const el = document.createElement("div");
        el.className = `place ${cls}`;
        el.textContent = text;
        new maplibregl.Marker({ element: el, anchor: cls.startsWith("country") ? "center" : "left", offset: cls.startsWith("country") ? [0, 0] : [-3, 0] }).setLngLat([lng, lat]).addTo(m);
      };
      COUNTRIES.forEach(([t, x, y]) => name(t, x, y, `country${t === "Belgium" ? " be" : ""}`));
      CITIES.forEach(([t, x, y, tier]) => name(t, x, y, `city t${tier}`));
      const tier = () => { if (box.current) box.current.dataset.tier = m.getZoom() >= 8.3 ? "3" : m.getZoom() >= 7.25 ? "2" : "1"; };
      tier(); m.on("zoom", tier);
      const net = await getJSON<GeoJSON.FeatureCollection>("/api/grid/network.geojson");
      m.addSource("net", { type: "geojson", data: net });
      m.addLayer({ id: "net-glow", type: "line", source: "net", filter: ["all", ["!=", ["geometry-type"], "Point"], ["==", ["get", "kv"], 380]],
        paint: { "line-color": "#1d6fa5", "line-width": 4, "line-opacity": 0.18, "line-blur": 3 } });
      m.addLayer({ id: "net-lines", type: "line", source: "net", filter: ["!=", ["geometry-type"], "Point"],
        paint: { "line-color": ["match", ["get", "kv"], 380, "#2a6f9e", 220, "#24557d", "#1a3a5c"],
                 "line-width": ["match", ["get", "kv"], 380, 1.3, 220, 1, 0.6], "line-opacity": 0.9 } });
      m.addLayer({ id: "net-pts", type: "circle", source: "net", filter: ["==", ["geometry-type"], "Point"],
        paint: { "circle-radius": 1.6, "circle-color": "#3d6a9a", "circle-opacity": 0.8 } });
      m.addSource("ov", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      m.addLayer({ id: "ov-glow", type: "line", source: "ov", filter: ["!=", ["geometry-type"], "Point"],
        paint: { "line-color": ["match", ["get", "status"], "out", LINE.out, "in_service", LINE.in_service, "fire", LINE.fire, "security", LINE.security, LINE.mentioned],
                 "line-width": 10, "line-opacity": 0.25, "line-blur": 4 } });
      m.addLayer({ id: "ov-lines", type: "line", source: "ov", filter: ["!=", ["geometry-type"], "Point"],
        paint: { "line-color": ["match", ["get", "status"], "out", LINE.out, "in_service", LINE.in_service, "fire", LINE.fire, "security", LINE.security, LINE.mentioned],
                 "line-width": 3 } });
      m.on("click", "ov-lines", (e) => { const k = e.features?.[0]?.properties?.key; if (k) pickRef.current(String(k)); });
      m.on("mouseenter", "ov-lines", () => (m.getCanvas().style.cursor = "pointer"));
      m.on("mouseleave", "ov-lines", () => (m.getCanvas().style.cursor = ""));
      setReady(true);
    });
    return () => { markers.current.forEach(({ m: mk }) => mk.remove()); markers.current.clear(); m.remove(); map.current = null; setReady(false); };
  }, []);

  // overlay: lines as a layer, points as HTML markers (pulse when something needs attention)
  useEffect(() => {
    const m = map.current;
    if (!ready || !m || !overlay.data) return;
    (m.getSource("ov") as GeoJSONSource).setData(overlay.data);
    if (box.current) box.current.dataset.overlay = String(overlay.data.features.length);
    const keep = new Set<string>();
    for (const f of overlay.data.features) {
      if (f.geometry.type !== "Point") continue;
      const p = f.properties as any;
      keep.add(p.subject);
      let entry = markers.current.get(p.subject);
      if (!entry) {
        const el = document.createElement("div");
        el.addEventListener("click", () => pickRef.current(el.dataset.key || ""));
        const mk = new maplibregl.Marker({ element: el }).setLngLat((f.geometry as GeoJSON.Point).coordinates as [number, number]).addTo(m);
        entry = { m: mk, el };
        markers.current.set(p.subject, entry);
      }
      const pulse = p.conflict || p.status === "fire" || p.status === "security";
      entry.el.className = `mk ${p.status}${pulse ? " pulse" : ""}${focusSubject === p.subject ? " focus" : ""}`;
      entry.el.dataset.key = p.key;
      entry.el.title = `${p.label} — ${p.detail}`;
      // the place that matters most carries its name
      const named = p.status === "fire" || focusSubject === p.subject;
      let tag = entry.el.querySelector<HTMLSpanElement>(".mk-name");
      if (named && !tag) { tag = document.createElement("span"); tag.className = "mk-name"; entry.el.appendChild(tag); }
      if (tag) { if (named) tag.textContent = p.label; else tag.remove(); }
    }
    for (const [k, v] of markers.current) if (!keep.has(k)) { v.m.remove(); markers.current.delete(k); }
  }, [ready, overlay.data, focusSubject]);

  // the whole country, so people see at once where it happens; the guided demo zooms in and comes back
  useEffect(() => {
    const m = map.current;
    if (!ready || !m || fly) return;
    m.fitBounds([[2.52, 49.48], [6.42, 51.52]], { padding: { top: 44, bottom: 30, left: 24, right: 24 }, duration: 900 });
  }, [ready, sid, fly]);

  useEffect(() => {
    const m = map.current;
    if (!ready || !m || !fly) return;
    const f = (full.data?.features ?? []).find((x) => (x.properties as any).subject === fly);
    if (f && f.geometry.type === "Point") m.flyTo({ center: (f.geometry as GeoJSON.Point).coordinates as [number, number], zoom: 9.6, duration: 1600 });
  }, [ready, fly, full.data]);

  return <div className="sx-map" ref={box} role="application" aria-label="Map of the synthetic grid" />;
}
