import { useEffect, useRef, useState } from "react";
import maplibregl, { type GeoJSONSource, type Map as MLMap } from "maplibre-gl";
import { getJSON, hhmm, q, useApi } from "../api";
import { Badge, useCtx } from "../components/Common";

// Offline style: no tiles, no fonts, no network. Only the synthetic grid served by our backend.
const STYLE: maplibregl.StyleSpecification = {
  version: 8,
  sources: {},
  layers: [{ id: "bg", type: "background", paint: { "background-color": "#0a1222" } }],
};
const COLORS: Record<string, string> = { out: "#ff6b6b", in_service: "#4fd18b", fire: "#ff9f43", security: "#b794f6", mentioned: "#69a7ff" };
const LABELS: Record<string, string> = { out: "reported out / de-energised", in_service: "reported back / in service", fire: "fire reported", security: "security event", mentioned: "mentioned, no status" };

export default function MapPage() {
  const { sid, asof, openAsset } = useCtx();
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<MLMap | null>(null);
  const [ready, setReady] = useState(false);
  const [onlyEvents, setOnlyEvents] = useState(false);
  const [search, setSearch] = useState("");
  const overlay = useApi<GeoJSON.FeatureCollection>(q(sid, "map", asof));

  useEffect(() => {
    if (!box.current || map.current) return;
    const m = new maplibregl.Map({ container: box.current, style: STYLE, center: [4.45, 50.6], zoom: 7.1, attributionControl: false,
      canvasContextAttributes: { preserveDrawingBuffer: true } });
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }));
    m.on("error", (e) => { if (box.current) box.current.dataset.error = String((e as any).error?.message ?? e); });
    m.on("idle", () => { if (box.current) box.current.dataset.idle = "1"; });
    map.current = m;
    m.on("load", async () => {
      const net = await getJSON<GeoJSON.FeatureCollection>("/api/grid/network.geojson");
      m.addSource("net", { type: "geojson", data: net });
      m.addLayer({ id: "net-lines", type: "line", source: "net", filter: ["!=", ["geometry-type"], "Point"],
        paint: { "line-color": ["match", ["get", "kv"], 380, "#3b4f78", 220, "#34466a", "#2a3857"], "line-width": ["match", ["get", "kv"], 380, 1.4, 220, 1.1, 0.7] } });
      m.addLayer({ id: "net-pts", type: "circle", source: "net", filter: ["==", ["geometry-type"], "Point"],
        paint: { "circle-radius": 2, "circle-color": "#4a5d86" } });
      m.addSource("ov", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      m.addLayer({ id: "ov-lines", type: "line", source: "ov", filter: ["!=", ["geometry-type"], "Point"],
        paint: { "line-color": ["match", ["get", "status"], "out", COLORS.out, "in_service", COLORS.in_service, "fire", COLORS.fire, "security", COLORS.security, COLORS.mentioned], "line-width": 4 } });
      m.addLayer({ id: "ov-conf", type: "circle", source: "ov", filter: ["all", ["==", ["geometry-type"], "Point"], ["==", ["get", "conflict"], true]],
        paint: { "circle-radius": 13, "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#ffd166", "circle-stroke-width": 2 } });
      m.addLayer({ id: "ov-pts", type: "circle", source: "ov", filter: ["==", ["geometry-type"], "Point"],
        paint: { "circle-radius": 8, "circle-color": ["match", ["get", "status"], "out", COLORS.out, "in_service", COLORS.in_service, "fire", COLORS.fire, "security", COLORS.security, COLORS.mentioned], "circle-stroke-color": "#0a1222", "circle-stroke-width": 2 } });
      const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false });
      for (const id of ["ov-pts", "ov-lines"]) {
        m.on("click", id, (e) => { const f = e.features?.[0]; if (f) openAsset(String(f.properties?.subject)); });
        m.on("mouseenter", id, (e) => { m.getCanvas().style.cursor = "pointer"; const f = e.features?.[0]; if (f) popup.setLngLat(e.lngLat).setHTML(`<b>${f.properties?.label}</b><br/>${f.properties?.detail}<br/><i>${(f.properties?.at || "").slice(11, 16)}</i>`).addTo(m); });
        m.on("mouseleave", id, () => { m.getCanvas().style.cursor = ""; popup.remove(); });
      }
      if (box.current) box.current.dataset.network = String(net.features.length);
      m.on("click", "net-pts", (e) => { const f = e.features?.[0]; if (f?.properties?.site_id) openAsset(`site:${f.properties.site_id}`); });
      setReady(true);
    });
    return () => { m.remove(); map.current = null; };
  }, []);

  useEffect(() => {
    if (!ready || !overlay.data || !map.current) return;
    (map.current.getSource("ov") as GeoJSONSource).setData(overlay.data);
    if (box.current) box.current.dataset.overlay = String(overlay.data.features.length);
  }, [ready, overlay.data]);
  useEffect(() => {
    if (!ready || !map.current) return;
    for (const id of ["net-lines", "net-pts"]) map.current.setLayoutProperty(id, "visibility", onlyEvents ? "none" : "visible");
  }, [ready, onlyEvents]);

  const feats = (overlay.data?.features ?? []).filter((f) => !search || String(f.properties?.label).toLowerCase().includes(search.toLowerCase()));
  return (
    <div>
      <h1>Map — synthetic grid with reported statuses</h1>
      <div className="row small" style={{ marginBottom: 8 }}>
        <input type="text" placeholder="Search asset…" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search asset" />
        <label><input type="checkbox" checked={onlyEvents} onChange={(e) => setOnlyEvents(e.target.checked)} /> only assets with evidence</label>
        <span className="muted">Colours show what sources reported up to the replay time, not live state. Topology is never used to infer energisation.</span>
      </div>
      <div className="grid2">
        <div className="map" ref={box} role="application" aria-label="Map of the synthetic grid">
          <div className="legend">
            {Object.entries(LABELS).map(([k, v]) => <div key={k}><span className="dot" style={{ background: COLORS[k] }} />{v}</div>)}
            <div><span className="dot" style={{ background: "transparent", borderColor: "#ffd166" }} />unresolved conflict</div>
            <div><span className="dot" style={{ background: "#4a5d86" }} />synthetic grid (no evidence)</div>
          </div>
        </div>
        <section aria-label="Assets list">
          <h2>Assets with evidence ({feats.length})</h2>
          <table className="small">
            <thead><tr><th>Asset</th><th>Reported</th><th>Last</th></tr></thead>
            <tbody>
              {feats.map((f, i) => (
                <tr key={i} onClick={() => openAsset(String(f.properties?.subject))} style={{ cursor: "pointer" }}>
                  <td><b>{f.properties?.label}</b>{f.properties?.conflict && <> <Badge kind="open">conflict</Badge></>}</td>
                  <td><Badge kind={String(f.properties?.status)}>{LABELS[String(f.properties?.status)]}</Badge><div className="muted">{f.properties?.detail}</div></td>
                  <td>{hhmm(f.properties?.at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </div>
  );
}
