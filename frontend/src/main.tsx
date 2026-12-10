import { useState } from "react";
import { createRoot } from "react-dom/client";
import "maplibre-gl/dist/maplibre-gl.css";
import "./styles.css";
import App from "./App";
import SimpleApp from "./simple/SimpleApp";

/** Simple one-screen view by default; the detailed analyst view is one click away (?view=analyst). */
function Root() {
  const [view, setView] = useState(new URLSearchParams(location.search).get("view") === "analyst" ? "analyst" : "simple");
  // the other view opens on the same scenario and the same moment
  const go = (v: string, s?: string, t?: string) => {
    const u = new URL(location.href);
    if (s) u.searchParams.set("s", s);
    if (t) u.searchParams.set("t", t);
    if (v === "analyst") u.searchParams.set("view", "analyst"); else { u.searchParams.delete("view"); u.hash = ""; }
    history.replaceState(null, "", u.toString());
    setView(v);
  };
  return view === "analyst" ? <App onSimple={(s, t) => go("simple", s, t)} /> : <SimpleApp onDetails={(s, t) => go("analyst", s, t)} />;
}

createRoot(document.getElementById("root")!).render(<Root />);
